"""
Repository ingestion: clone, record commit, scan files.
Security: treats all repository content as untrusted.
Never executes repository code during ingestion.
"""
from __future__ import annotations
import hashlib
import logging
import os
import re
import shutil
import subprocess
import time
import threading
import uuid
from pathlib import Path
from typing import List, Optional

import git
from git import Repo, GitCommandError

from config.settings import settings

logger = logging.getLogger(__name__)

# shortcut: serializes cache access within one server process; add a process lock before deploying multiple workers.
_repository_cache_lock = threading.Lock()

# Directories to always exclude from scanning
IGNORED_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv",
    "dist", "build", "coverage", ".mypy_cache", ".pytest_cache",
    ".tox", "htmlcov", "*.egg-info",
}

# File extensions to scan per language
LANGUAGE_EXTENSIONS: dict[str, list[str]] = {
    "python": [".py"],
    "javascript": [".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx"],
    "typescript": [".ts", ".tsx"],
    "html": [".html", ".htm"],
    "java": [".java"],
    "go": [".go"],
    "rust": [".rs"],
}


def _validate_github_url(url: str) -> bool:
    """Basic GitHub URL validation. Accepts https:// only."""
    pattern = r'^https://github\.com/[\w\-\.]+/[\w\-\.]+(?:\.git)?$'
    return bool(re.match(pattern, url.strip()))


def run_git(*args: str, cwd: Optional[str] = None) -> str:
    """Bound Git operations with a timeout supported on Windows and Unix."""
    command = [git.Git.GIT_PYTHON_GIT_EXECUTABLE, *args]
    try:
        result = subprocess.run(
            command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=settings.clone_timeout_seconds, check=True,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        return result.stdout
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"Git operation timed out after {settings.clone_timeout_seconds} seconds. Check the connection or increase CLONE_TIMEOUT_SECONDS in backend/.env; repositories with large assets can take longer to download.") from exc
    except subprocess.CalledProcessError as exc:
        raise GitCommandError(command, exc.returncode, stderr=exc.stderr, stdout=exc.stdout) from exc


def _detect_language(repo_path: Path) -> str:
    """
    Detect primary programming language by counting source files.
    JS and TS are merged into 'javascript' since we use the same parser.
    Returns the language name or 'unknown'.
    """
    counts: dict[str, int] = {}
    # Check Python
    counts["python"] = len(list(repo_path.rglob("*.py")))
    # Check JS/TS combined
    js_count = sum(
        len(list(repo_path.rglob(f"*{ext}")))
        for ext in [".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx"]
    )
    counts["javascript"] = js_count
    counts["html"] = sum(len(list(repo_path.rglob(f"*{ext}"))) for ext in LANGUAGE_EXTENSIONS["html"])
    counts["java"] = len(list(repo_path.rglob("*.java")))
    counts["go"] = len(list(repo_path.rglob("*.go")))
    counts["rust"] = len(list(repo_path.rglob("*.rs")))

    # Filter zeros
    counts = {k: v for k, v in counts.items() if v > 0}
    if not counts:
        return "unknown"
    return max(counts, key=lambda k: counts[k])


def _is_ground_truth_path(path: Path, exclusions: List[str]) -> bool:
    """
    Return True if the path matches any ground-truth exclusion pattern.
    Ground-truth files must never be read during localization.
    """
    path_str = str(path)
    for exclusion in exclusions:
        if exclusion in path_str:
            return True
    return False


def clone_repository(url: str, commit: Optional[str] = None) -> tuple[str, str]:
    """
    Clone a GitHub repository into an isolated workspace directory.

    Returns:
        (local_path, commit_hash)

    Raises:
        ValueError: on invalid URL or clone failure
    """
    if not _validate_github_url(url):
        raise ValueError(f"Invalid or non-GitHub URL: {url!r}. Only https://github.com/... URLs are accepted.")
    if commit and not re.fullmatch(r"[0-9a-fA-F]{40}", commit):
        raise ValueError("commit_hash must be a full 40-character Git SHA.")

    # Create unique directory per clone
    repo_id = uuid.uuid4().hex[:12]
    target = settings.workspace_path / repo_id

    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)

    logger.info("Cloning %s → %s", url, target)
    try:
        if settings.enable_repository_cache:
            cache_root = settings.workspace_path / ".repo-cache"
            cache_root.mkdir(exist_ok=True)
            cache = cache_root / hashlib.sha256(url.lower().removesuffix(".git").encode()).hexdigest()
            with _repository_cache_lock:
                if not cache.exists():
                    try:
                        run_git("clone", "--bare", "--depth=1", "--", url, str(cache))
                    except Exception:
                        shutil.rmtree(cache, ignore_errors=True)
                        raise
                else:
                    run_git("fetch", "--depth=1", "origin", "+HEAD:refs/heads/repolens-snapshot", cwd=str(cache))
                    run_git("symbolic-ref", "HEAD", "refs/heads/repolens-snapshot", cwd=str(cache))
                # Independent object files prevent a later cache refresh from changing this checkout.
                run_git("clone", "--no-hardlinks", "--", str(cache), str(target))
                run_git("remote", "set-url", "origin", url, cwd=str(target))
        else:
            run_git("clone", "--depth=1", "--", url, str(target))
        with Repo(str(target)) as repo:
            if commit and repo.head.commit.hexsha != commit:
                run_git("fetch", "--depth=1", "origin", commit, cwd=str(target))
                run_git("checkout", "--detach", commit, cwd=str(target))
            commit_hash = repo.head.commit.hexsha
        size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
        if size > settings.max_repo_size_mb * 1024 * 1024:
            raise ValueError("Repository exceeds MAX_REPO_SIZE_MB.")
        logger.info("Cloned. Commit: %s", commit_hash)
        return str(target), commit_hash
    except (GitCommandError, ValueError) as exc:
        shutil.rmtree(target, ignore_errors=True)
        raise ValueError(f"Failed to clone repository: {exc}") from exc


def scan_source_files(
    repo_path: str,
    language: str,
    ground_truth_exclusions: Optional[List[str]] = None,
) -> List[Path]:
    """
    Scan the repository for source files of the detected language.
    Excludes ground-truth files, ignored directories, and test-evaluation files.

    Returns list of absolute Paths.
    """
    exclusions = ground_truth_exclusions or settings.ground_truth_exclusion_list
    root = Path(repo_path)

    # javascript covers both JS and TS files
    if language == "mixed":
        extensions = LANGUAGE_EXTENSIONS["python"] + LANGUAGE_EXTENSIONS["javascript"] + LANGUAGE_EXTENSIONS["html"]
    elif language == "javascript":
        extensions = [".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx"]
    else:
        extensions = LANGUAGE_EXTENSIONS.get(language, [])

    if not extensions:
        logger.warning("No known extensions for language: %s", language)
        return []

    results: List[Path] = []
    for ext in extensions:
        for path in root.rglob(f"*{ext}"):
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                continue
            # Skip ignored directories
            parts = set(path.relative_to(root).parts)
            if parts & IGNORED_DIRS:
                continue
            # Skip ground-truth paths
            if _is_ground_truth_path(path.relative_to(root), exclusions):
                logger.debug("Skipping ground-truth file: %s", path)
                continue
            results.append(path)

    logger.info("Found %d source files (%s)", len(results), language)
    return sorted(results)
