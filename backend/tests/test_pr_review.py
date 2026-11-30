import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from fastapi.testclient import TestClient
from git import Repo
from pydantic import ValidationError

from config.settings import settings
from core.pr_review import diff_lines, review_pull_request, generate_review, ReviewOutputError
from main import app


class PRReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = Repo.init(self.root)
        self.addCleanup(self.repo.close)
        self.repo.git.config('user.name', 'Review test')
        self.repo.git.config('user.email', 'review@example.test')
        (self.root / 'price.py').write_text('def total(price):\n    return price\n', encoding='utf-8')
        self.repo.git.add('.')
        self.repo.git.commit('-m', 'Common ancestor')
        self.ancestor = self.repo.head.commit.hexsha
        self.repo.git.checkout('-b', 'base')
        (self.root / 'base-only.txt').write_text('Unrelated base change', encoding='utf-8')
        self.repo.git.add('.')
        self.repo.git.commit('-m', 'Base moved')
        self.base = self.repo.head.commit.hexsha
        self.repo.git.checkout('-b', 'feature', self.ancestor)
        (self.root / 'price.py').write_text('def total(price):\n    return price / 0\n', encoding='utf-8')
        self.repo.git.add('.')
        self.repo.git.commit('-m', 'Introduce bug')
        self.head = self.repo.head.commit.hexsha
        self.revision = {'repo_url': 'https://github.com/example/repo', 'pr_number': 7,
                         'requested_commit': self.head, 'base_commit': self.base,
                         'pr_url': 'https://github.com/example/repo/pull/7', 'pr_title': 'Price change'}

    def review(self, raw, limit=None):
        from core.ingestion import run_git
        def local_git(*args, **kwargs):
            if args[0] == 'fetch':
                return ''
            return run_git(*args, **kwargs)
        client = Mock()
        client.complete_json.return_value = (raw, {'total_tokens': 120})
        with patch('core.pr_review.resolve_revision', return_value=self.revision), \
                patch('core.pr_review.clone_repository', return_value=(str(self.root), self.head)), \
                patch('core.pr_review.run_git', side_effect=local_git), \
                patch('core.pr_review.get_llm_client', return_value=client), \
                patch.object(settings, 'change_context_max_chars', limit or 6000):
            result = review_pull_request(self.revision['pr_url'])
        return result, client

    def finding(self, **changes):
        return dict(file='price.py', line=2, severity='high', title='Division by zero',
                    explanation='Any numeric price raises ZeroDivisionError.',
                    suggested_fix='Return the price without division.', **changes)

    def test_review_uses_merge_base_and_rejects_invented_locations(self):
        bad = {**self.finding(), 'file': 'invented.py'}
        outside = {**self.finding(), 'line': 999}
        result, client = self.review({'summary': 'Price calculation now fails.',
                                      'findings': [self.finding(), bad, outside]})
        self.assertEqual(result['merge_base'], self.ancestor)
        self.assertEqual(result['changed_files'], ['price.py'])
        self.assertEqual(result['reviewed_files'], ['price.py'])
        self.assertEqual(len(result['findings']), 1)
        self.assertEqual(result['rejected_findings'], 2)
        self.assertEqual(result['recommendation'], 'changes_requested')
        self.assertEqual(result['tests_status'], 'not_run')
        self.assertEqual(result['token_usage']['total_tokens'], 120)
        self.assertIn('return price / 0', client.complete_json.call_args.args[1])
        self.assertNotIn('Unrelated base change', client.complete_json.call_args.args[1])

    def test_no_findings_never_means_merge_approval(self):
        result, _ = self.review({'summary': 'No concrete bugs found.', 'findings': []})
        self.assertEqual(result['recommendation'], 'needs_human_review')

    def test_shallow_clone_fetches_ancestry_before_comparing(self):
        from core.ingestion import run_git
        with tempfile.TemporaryDirectory() as clone_dir:
            shallow = Repo.clone_from(self.root.as_uri(), clone_dir, branch='feature', depth=1)
            try:
                client = Mock()
                client.complete_json.return_value = ({'summary': 'Review complete.', 'findings': []}, {})
                with patch('core.pr_review.resolve_revision', return_value=self.revision), \
                        patch('core.pr_review.clone_repository', return_value=(clone_dir, self.head)), \
                        patch('core.pr_review.get_llm_client', return_value=client), \
                        patch('core.pr_review.run_git', wraps=run_git) as git:
                    result = review_pull_request(self.revision['pr_url'])
                self.assertEqual(result['merge_base'], self.ancestor)
                self.assertEqual(result['changed_files'], ['price.py'])
                self.assertTrue(any(call.args[:2] == ('fetch', '--unshallow') for call in git.call_args_list))
            finally:
                shallow.close()

    def test_large_diff_has_explicit_partial_coverage(self):
        (self.root / 'price.py').write_text('def total(price):\n' + '    price += 1\n' * 200, encoding='utf-8')
        self.repo.git.add('.')
        self.repo.git.commit('-m', 'Large change')
        self.head = self.repo.head.commit.hexsha
        self.revision['requested_commit'] = self.head
        result, _ = self.review({'summary': 'Partial review.', 'findings': []}, limit=500)
        self.assertTrue(result['diff_truncated'])
        self.assertEqual(result['recommendation'], 'needs_human_review')

    def test_model_schema_is_strict(self):
        with self.assertRaises(ReviewOutputError):
            self.review({'summary': 'Bad output', 'findings': [{**self.finding(), 'line': '2'}]})

    def test_invalid_schema_retries_once_and_counts_both_calls(self):
        client = Mock()
        client.complete_json.side_effect = [({'summary': 'Invalid'}, {'total_tokens': 9}),
                                            ({'summary': 'Valid', 'findings': []}, {'total_tokens': 11})]
        review, usage, attempts = generate_review(client, 'Review code.', 'diff evidence')
        self.assertEqual(review.summary, 'Valid')
        self.assertEqual(usage['total_tokens'], 20)
        self.assertEqual(attempts, 2)
        self.assertIn('Required JSON schema', client.complete_json.call_args.args[0])
        self.assertIn('failed validation', client.complete_json.call_args.args[1])

    def test_transport_failure_is_not_retried(self):
        client = Mock()
        client.complete_json.side_effect = RuntimeError('offline')
        with self.assertRaises(RuntimeError):
            generate_review(client, 'Review', 'diff')
        self.assertEqual(client.complete_json.call_count, 1)

    def test_diff_anchor_counts_skip_removed_lines_and_metadata(self):
        self.assertEqual(diff_lines('+++ b/a.py\n@@ -4,2 +4,2 @@\n-old\n+new\n context\n'), {4, 5})
        self.assertEqual(diff_lines('@@ -1 +0,0 @@\n-deleted\n'), set())

    def test_repository_url_is_rejected_before_cloning(self):
        with patch('core.pr_review.clone_repository') as clone:
            with self.assertRaisesRegex(ValueError, 'pull request URL'):
                review_pull_request('https://github.com/example/repo')
            clone.assert_not_called()

    def test_api_validation_and_safe_failure(self):
        client = TestClient(app)
        self.assertEqual(client.post('/api/pull-requests/review', json={}).status_code, 422)
        with patch('core.pr_review.review_pull_request', side_effect=RuntimeError('private secret')):
            response = client.post('/api/pull-requests/review', json={'pr_url': self.revision['pr_url']})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn('private secret', response.text)
        with patch('core.pr_review.review_pull_request', return_value={'head_commit': self.head}) as review:
            response = client.post('/api/pull-requests/review', json={'pr_url': self.revision['pr_url'], 'instructions': 'Check errors'})
        self.assertEqual(response.json()['head_commit'], self.head)
        review.assert_called_once_with(self.revision['pr_url'], 'Check errors')


if __name__ == '__main__':
    unittest.main()
