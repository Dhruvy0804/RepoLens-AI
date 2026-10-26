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
