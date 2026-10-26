"""
Docker-based fix verification sandbox.

Security guarantees:
  - Repository code is NEVER executed on the host.
  - A temporary copy of the repository is created.
  - The proposed patch is applied to the copy.
  - Tests run inside an isolated Docker container.
  - The original repository is never modified.
  - Network access is disabled in the container.
  - Container is always removed after use.
"""
from __future__ import annotations
import json
import ast
import textwrap
import shlex
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

from core.models import (
    ProposedFix,
    VerificationResult,
    VerificationStatus,
    TestResult,
)
from config.settings import settings

logger = logging.getLogger(__name__)


def _docker_available() -> bool:
    """Check if Docker is installed and running."""
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            timeout=10,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _apply_patch(
    repo_path: str,
    fix: ProposedFix,
) -> Tuple[bool, str]:
    """
    Apply the proposed fix to a copy of the repository.
    Replaces the current function source code with the proposed code.

    Returns (success, error_message).
    """
    root = Path(repo_path).resolve()
    target_file = (root / fix.file).resolve()
    if not target_file.is_relative_to(root):
        return False, "Patch target escapes the temporary repository."
    if not target_file.exists():
        return False, f"Target file not found: {fix.file}"

    try:
        original_content = target_file.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return False, f"Cannot read target file: {exc}"

    # Replace current function code with proposed code
    # Use exact string replacement on the function body
    current = fix.current_code.rstrip()
    indent = current[:len(current) - len(current.lstrip())]
    proposed = textwrap.indent(textwrap.dedent(fix.proposed_code).strip(), indent)

    if current not in original_content:
        # Try with normalized whitespace
        logger.warning("Exact match failed, trying normalized replacement.")
        # Attempt line-by-line replacement
        return False, "Could not locate the current function code in the file for patching."
    if original_content.count(current) != 1:
        return False, "Function source is ambiguous; refusing to patch a guessed occurrence."

    patched_content = original_content.replace(current, proposed, 1)
    if target_file.suffix == ".py":
        try:
            ast.parse(patched_content)
        except SyntaxError as exc:
            return False, f"Patch creates invalid Python syntax: {exc}"

    try:
        target_file.write_text(patched_content, encoding="utf-8")
        return True, ""
    except OSError as exc:
        return False, f"Cannot write patched file: {exc}"


def _parse_pytest_output(output: str) -> List[TestResult]:
    """Parse pytest stdout into TestResult objects."""
    results = []
    # Match pytest result lines like: "PASSED tests/test_foo.py::test_bar"
    for line in output.splitlines():
        line = line.strip()
        for status in ("PASSED", "FAILED", "ERROR", "SKIPPED"):
            match = re.match(r"^(.*?)\s+(PASSED|FAILED|ERROR|SKIPPED)(?:\s+\[.*\])?$", line)
            if match and match.group(2) == status:
                name = match.group(1)
                results.append(TestResult(name=name, status=status))
                break
    return results


def _extract_summary(output: str) -> Tuple[int, int]:
    """Extract (passed, failed) counts from pytest summary line."""
    # "3 passed, 1 failed" or "2 passed"
    passed = 0
    failed = 0
    match = re.search(r'(\d+) passed', output)
    if match:
        passed = int(match.group(1))
    match = re.search(r'(\d+) failed', output)
    if match:
        failed = int(match.group(1))
    return passed, failed


def _test_counts(output):
    passed, failed = _extract_summary(output)
    node_pass = re.search(r"^# pass (\d+)", output, re.MULTILINE)
    node_fail = re.search(r"^# fail (\d+)", output, re.MULTILINE)
    return (int(node_pass.group(1)), int(node_fail.group(1))) if node_pass and node_fail else (passed, failed)


def _test_results(output):
    results = _parse_pytest_output(output)
    if not results:
        for status, name in re.findall(r"^(not ok|ok) \d+ - (.+)$", output, re.MULTILINE):
            results.append(TestResult(name=name, status="PASSED" if status == "ok" else "FAILED"))
    return results


class VerificationSandbox:
    """
    Verifies a proposed fix using an isolated Docker container.

    The sandbox:
    1. Creates a temporary copy of the repo.
    2. Applies the patch to the copy.
    3. Runs tests before the patch (baseline).
    4. Applies the patch.
    5. Runs tests after the patch.
    6. Returns structured results.
    """

    def verify(self, repo_path: str, fix: ProposedFix, language: str = "python",
               regression_test: Optional[dict] = None, test_command: Optional[str] = None,
               docker_image: Optional[str] = None) -> VerificationResult:
        if not settings.enable_docker_verification:
            return VerificationResult(status=VerificationStatus.UNAVAILABLE,
                                      notes="Docker verification is disabled in configuration.")
        image = docker_image or settings.docker_image
        if not image or not _docker_available():
            return VerificationResult(status=VerificationStatus.UNAVAILABLE,
                                      notes="Configure DOCKER_IMAGE with dependencies and start Docker.")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:@-]{0,255}", image):
            return VerificationResult(status=VerificationStatus.UNAVAILABLE, notes="Invalid Docker image name.")
        test_cmd = test_command or self._detect_test_command(repo_path, language)
        generated = regression_test if regression_test and regression_test.get("status") == "SUCCESS" else None
        if not test_cmd and not generated:
            return VerificationResult(status=VerificationStatus.UNAVAILABLE,
                                      notes="No test command or generated regression test is available.")
        test_cmd = test_cmd or ("python -m pytest -v --tb=short" if language == "python"
                                else "node --test --test-reporter=tap")
        outputs, codes, commands = {}, {}, {"suite_before": test_cmd, "suite_after": test_cmd}

        def run(stage, path, command):
            commands[stage] = command
            output, code = self._run_tests_in_docker(str(path), command, docker_image=image)
            outputs[stage], codes[stage] = output[:settings.failure_log_max_chars], code
            return output, code

        temp_dir = tempfile.mkdtemp(prefix="buglocalizer_verify_")
        try:
            temp_repo = Path(temp_dir) / "repo"
            def ignore(directory, names):
                return [name for name in names if name in (".git", ".venv", "node_modules")
                        or (Path(directory) / name).is_symlink()]
            shutil.copytree(repo_path, temp_repo, ignore=ignore)
            before_output, before_rc = run("suite_before", temp_repo, test_cmd)
            passed_before, failed_before = _test_counts(before_output)
            tests_before = _test_results(before_output)
            regression_before = regression_after = None
            test_file = None
            if generated:
                filename = generated["file"]
                if Path(filename).name != filename or not filename.startswith("test_buglocalizer_"):
                    raise ValueError("Invalid generated test filename.")
                test_file = temp_repo / filename
                if test_file.exists():
                    raise ValueError("Generated test would overwrite an existing file.")
                test_file.write_text(generated["code"], encoding="utf-8")
                command = ("python -m pytest -v --tb=short " if generated["language"] == "python"
                           else "node --test --test-reporter=tap ") + shlex.quote(filename)
                output, code = run("regression_before", temp_repo, command)
                passed, failed = _test_counts(output)
                regression_before = code == 1 and failed > 0
            success, patch_error = _apply_patch(str(temp_repo), fix)
            if not success:
                raise ValueError(patch_error)
            if generated:
                output, code = run("regression_after", temp_repo, commands["regression_before"])
                passed, failed = _test_counts(output)
                regression_after = code == 0 and passed > 0 and failed == 0
                test_file.unlink()
            after_output, after_rc = run("suite_after", temp_repo, test_cmd)
            passed_after, failed_after = _test_counts(after_output)
            tests_after = _test_results(after_output)
            before_passes = {t.name for t in tests_before if t.status == "PASSED"}
            after_passes = {t.name for t in tests_after if t.status == "PASSED"}
            suites_valid = (before_rc in (0, 1) and after_rc in (0, 1) and passed_before + failed_before > 0
                            and len(before_passes) == passed_before and len(after_passes) == passed_after)
            new_regressions = (bool(before_passes - after_passes) or failed_after > failed_before) if suites_valid else None
            if generated:
                if regression_before and regression_after:
                    status = (VerificationStatus.VERIFIED if suites_valid and not new_regressions else
                              VerificationStatus.NOT_VERIFIED if new_regressions else VerificationStatus.PARTIALLY_VERIFIED)
                else:
                    status = VerificationStatus.NOT_VERIFIED
            else:
                status = self._determine_status(before_rc, after_rc, passed_before, failed_before,
                                                passed_after, failed_after)
            return VerificationResult(
                status=status, docker_used=True, notes=f"Tests ran on a temporary copy using {image}.",
                tests_before=tests_before, tests_after=tests_after, passed_before=passed_before,
                failed_before=failed_before, passed_after=passed_after, failed_after=failed_after,
                regression_reproduced=regression_before, regression_fixed=regression_after,
                regressions_detected=new_regressions,
                reproduction_test_before=("FAILED" if regression_before else "NOT_REPRODUCED") if generated else None,
                reproduction_test_after=("PASSED" if regression_after else "FAILED") if generated else None,
                commands=commands, exit_codes=codes, outputs=outputs,
            )
        except Exception as exc:
            return VerificationResult(status=VerificationStatus.UNAVAILABLE, docker_used=True, notes=str(exc),
                                      commands=commands, exit_codes=codes, outputs=outputs)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def _detect_test_command(self, repo_path: str, language: str) -> Optional[str]:
        """Detect the test runner command for the repository."""
        root = Path(repo_path)
        if language == "python":
            if (root / "pytest.ini").exists() or (root / "setup.cfg").exists() or (root / "pyproject.toml").exists():
                return "python -m pytest -v --tb=short"
            if any(root.rglob("test_*.py")) or any(root.rglob("*_test.py")):
                return "python -m pytest -v --tb=short"
        if language == "javascript":
            manifest = root / "package.json"
            if manifest.exists() and json.loads(manifest.read_text(encoding="utf-8")).get("scripts", {}).get("test"):
                return "npm test"
            if any(root.rglob("*.test.*")):
                return "node --test --test-reporter=tap"
        return None

    def _run_tests_in_docker(
        self,
        repo_path: str,
        test_cmd: str,
        docker_image: Optional[str] = None,
    ) -> Tuple[str, int]:
        """
        Run tests inside an isolated Docker container.

        Security:
        - No network access (--network none)
        - Read-only host filesystem (repo mounted read-write only for temp copy)
        - Resource limits applied
        - Container removed after run
        - Never mounts host filesystem secrets
        """
        container_name = f"buglocalizer_{uuid.uuid4().hex[:8]}"
        docker_cmd = [
            "docker", "run",
            "--rm",
            "--name", container_name,
            "--network", "none",                      # No network access
            "--memory", settings.docker_memory,                       # Memory limit
            "--cpus", str(settings.docker_cpus),                          # CPU limit
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--pids-limit", "128",
            "--read-only",                            # Read-only container FS
            "--tmpfs", "/tmp:size=100m",              # Writable tmp
            "--tmpfs", "/root/.cache:size=200m",      # pip cache
            "-v", f"{repo_path}:/repo:rw",            # Mount only the temp copy
            "-w", "/repo",
            docker_image or settings.docker_image,
            "/bin/bash", "-c",
            test_cmd,
        ]

        try:
            result = subprocess.run(
                docker_cmd,
                capture_output=True,
                text=True,
                timeout=settings.docker_timeout_seconds,
            )
            output = result.stdout + "\n" + result.stderr
            return output, result.returncode
        except subprocess.TimeoutExpired:
            # Kill the container if it's still running
            subprocess.run(
                ["docker", "kill", container_name],
                capture_output=True,
            )
            return "Verification timed out.", -1
        except Exception as exc:
            return f"Docker execution error: {exc}", -1

    @staticmethod
    def _determine_status(
        before_rc: int,
        after_rc: int,
        passed_before: int,
        failed_before: int,
        passed_after: int,
        failed_after: int,
    ) -> VerificationStatus:
        """Determine verification status from test results."""
        if passed_before + failed_before == 0 or passed_after + failed_after == 0:
            return VerificationStatus.UNAVAILABLE
        if before_rc not in (0, 1) or after_rc not in (0, 1):
            return VerificationStatus.UNAVAILABLE
        if after_rc == 0 and failed_after == 0:
            if failed_before > 0:
                return VerificationStatus.VERIFIED
            else:
                return VerificationStatus.PARTIALLY_VERIFIED  # No regression introduced
        elif failed_after < failed_before:
            return VerificationStatus.PARTIALLY_VERIFIED
        else:
            return VerificationStatus.NOT_VERIFIED
