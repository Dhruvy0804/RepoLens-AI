import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from git import Actor, GitCommandError, Repo

from config.settings import settings
from core.ingestion import clone_repository, run_git
from core.revisions import inspect_changes


class GitCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(settings, 'enable_repository_cache', False))

    def test_cache_refreshes_head_and_keeps_workspaces_independent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'remote'
            actor = Actor('Test', 'test@example.com')
            with Repo.init(source) as repo:
                file = source / 'app.py'
                file.write_text('def value():\n    return 1\n')
                repo.index.add(['app.py'])
                first = repo.index.commit('one', author=actor, committer=actor).hexsha
                real_run = run_git
                calls = []
                def local(*args, **kwargs):
                    calls.append(args)
                    args = tuple(source.as_uri() if arg == 'https://github.com/example/cache' else arg for arg in args)
                    return real_run(*args, **kwargs)
                with patch.object(settings, 'workspace_dir', str(root/'workspaces')), patch.object(settings, 'enable_repository_cache', True), patch('core.ingestion.run_git', side_effect=local):
                    path1, sha1 = clone_repository('https://github.com/example/cache')
                    file.write_text('def value():\n    return 2\n')
                    repo.index.add(['app.py'])
                    second = repo.index.commit('two', author=actor, committer=actor).hexsha
                    path2, sha2 = clone_repository('https://github.com/example/cache')
                    old, old_sha = clone_repository('https://github.com/example/cache', first)
                self.assertEqual((sha1, sha2, old_sha), (first, second, first))
                self.assertNotEqual(path1, path2)
                self.assertIn('return 1', (Path(path1)/'app.py').read_text())
                self.assertIn('return 2', (Path(path2)/'app.py').read_text())
                self.assertEqual(sum(c[:2] == ('clone', '--bare') for c in calls), 1)

    def test_unchanged_parse_is_reused_without_stale_callers(self):
        from core.parser import MultiFileParser
        with tempfile.TemporaryDirectory() as temp, patch.object(settings, 'enable_repository_cache', True):
            root = Path(temp)
            a, b = root/'callee.py', root/'caller.py'
            a.write_text('def unique_callee():\n    return 1\n')
            b.write_text('def unique_caller():\n    return unique_callee()\n')
            with MultiFileParser._cache_lock:
                MultiFileParser._file_cache.clear()
            first = MultiFileParser()
            units = first.parse_repository([a,b],root)
            self.assertEqual(units[0].called_by,['unique_caller'])
            b.write_text('def unique_caller():\n    return 2\n')
            second = MultiFileParser()
            units = second.parse_repository([a,b],root)
            self.assertEqual(second.cache_stats,{'parsed_files':1,'reused_files':1})
            self.assertEqual(units[0].called_by,[])

    def test_timeout_and_git_errors_keep_clear_failure_messages(self):
        with patch("core.ingestion.subprocess.run", side_effect=subprocess.TimeoutExpired(["git"], 1)) as run:
            with self.assertRaisesRegex(ValueError, "timed out"):
                run_git("clone", "https://github.com/example/project")
            self.assertEqual(run.call_args.kwargs["timeout"], settings.clone_timeout_seconds)
            self.assertNotIn("kill_after_timeout", run.call_args.kwargs)
            self.assertEqual(run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        with patch("core.ingestion.subprocess.run", side_effect=subprocess.CalledProcessError(128, ["git"], stderr="not found")):
            with self.assertRaisesRegex(GitCommandError, "not found"):
                run_git("fetch", "origin")

    def test_real_shallow_clone_old_commit_and_parent_comparison(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            actor = Actor("Test", "test@example.com")
            commits = []
            with Repo.init(source) as repo:
                for value in range(3):
                    (source / "total.py").write_text(f"def total():\n    return {value}\n", encoding="utf-8")
                    repo.index.add(["total.py"])
                    commits.append(repo.index.commit(f"Version {value}", author=actor, committer=actor).hexsha)
            real_run = run_git

            def local_clone(*args, **kwargs):
                if args[0] == "clone":
                    args = (*args[:3], source.as_uri(), args[4])
                return real_run(*args, **kwargs)

            with patch.object(settings, "workspace_dir", str(root / "workspaces")), patch("core.ingestion.run_git", side_effect=local_clone):
                path, commit = clone_repository("https://github.com/example/project", commits[1])
            self.assertEqual(commit, commits[1])
            self.assertIn("return 1", (Path(path) / "total.py").read_text())
            changes = inspect_changes(path, {"requested_commit": commit}, [])
            self.assertEqual(changes["base_commit"], commits[0])
            self.assertEqual(changes["changed_files"], ["total.py"])
            self.assertIn("+    return 1", changes["diff"])
            changes = inspect_changes(path, {"base_commit": commits[2]}, [])
            self.assertEqual(changes["base_commit"], commits[2])
            self.assertIn("-    return 2", changes["diff"])

    def test_clone_failure_removes_partial_workspace(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(settings, "workspace_dir", temp):
            with patch("core.ingestion.run_git", side_effect=ValueError("Git operation timed out")):
                with self.assertRaisesRegex(ValueError, "Failed to clone repository.*timed out"):
                    clone_repository("https://github.com/example/project")
            self.assertEqual(list(Path(temp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
