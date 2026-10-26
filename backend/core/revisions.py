"""Read-only revision resolution and bounded change evidence."""
import re
from pathlib import Path
from urllib.parse import urlparse

import httpx
from git import Repo
from git.exc import BadName, BadObject

from config.settings import settings
from core.ingestion import _validate_github_url, run_git


def resolve_revision(url, commit_sha=None, base_commit_sha=None, pr_number=None):
    match = re.fullmatch(r"(https://github\.com/[\w.-]+/[\w.-]+)/pull/([1-9]\d*)/?", url.strip())
    if match:
        url, number = match.groups()
        if pr_number and pr_number != int(number):
            raise ValueError("PR URL and PR number disagree.")
        pr_number = int(number)
    url = url.strip().removesuffix(".git")
    if not _validate_github_url(url):
        raise ValueError("Enter an HTTPS GitHub repository or pull-request URL.")
    for sha in (commit_sha, base_commit_sha):
        if sha and not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
            raise ValueError("Revisions must be full 40-character commit SHAs.")
    revision = {"repo_url": url, "requested_commit": commit_sha, "base_commit": base_commit_sha,
                "pr_number": pr_number}
    if pr_number:
        slug = urlparse(url).path.strip("/")
        headers = {"Accept": "application/vnd.github+json"}
        if settings.github_token:
            headers["Authorization"] = "Bearer " + settings.github_token
        try:
            response = httpx.get(settings.github_api_url.rstrip("/") + f"/repos/{slug}/pulls/{pr_number}",
                                 headers=headers, timeout=settings.clone_timeout_seconds)
            response.raise_for_status()
            data = response.json()
            head, base = data["head"]["sha"], data["base"]["sha"]
            if not all(re.fullmatch(r"[0-9a-fA-F]{40}", sha) for sha in (head, base)):
                raise ValueError("GitHub returned an invalid revision.")
            if commit_sha and commit_sha.lower() != head.lower():
                raise ValueError("Commit SHA does not match this PR's current head.")
            revision.update(requested_commit=head, base_commit=base_commit_sha or base,
                            pr_title=data.get("title", ""), pr_url=url + f"/pull/{pr_number}")
        except (httpx.HTTPError, KeyError) as exc:
            raise ValueError(f"Cannot resolve pull request: {exc}") from exc
    return revision


def inspect_changes(repo_path, revision, functions):
    result = dict(revision)
    head = revision.get("head_commit", "")
    result.update(head_commit=head, changed_files=[], changed_functions=[], affected_callers=[],
                  diff="", diff_truncated=False)
    if not (revision.get("requested_commit") or revision.get("base_commit") or revision.get("pr_number")):
        return result
    repo = Repo(repo_path)
    head = repo.head.commit.hexsha
    result["head_commit"] = head
    base = revision.get("base_commit")
    try:
        if not base:
            if repo.git.rev_parse("--is-shallow-repository") == "true":
                run_git("fetch", "--depth=2", "origin", head, cwd=str(repo_path))
            parents = repo.commit(head).parents
            if not parents:
                result["note"] = "This commit has no parent to compare."
                return result
            base = parents[0].hexsha
        else:
            try:
                repo.commit(base)
            except (BadName, BadObject, ValueError):
                run_git("fetch", "--depth=1", "origin", base, cwd=str(repo_path))
        changed = repo.git.diff("--no-ext-diff", "--no-textconv", "--name-only", base, head, "--").splitlines()
        diff = repo.git.diff("--no-ext-diff", "--no-textconv", "--unified=3", base, head, "--")
        changed_set = set(changed)
        changed_units = [u for u in functions if u.file_path.replace("\\", "/") in changed_set]
        changed_names = {u.function_name for u in changed_units}
        result.update(
            base_commit=base, changed_files=changed,
            changed_functions=[{"file": u.file_path.replace("\\", "/"), "function": u.qualified_name,
                                "line_start": u.start_line, "line_end": u.end_line} for u in changed_units],
            affected_callers=[{"file": u.file_path.replace("\\", "/"), "function": u.qualified_name}
                              for u in functions if set(u.calls) & changed_names],
            diff=diff[:settings.change_context_max_chars],
            diff_truncated=len(diff) > settings.change_context_max_chars,
        )
    except Exception as exc:
        raise ValueError(f"Cannot compare selected revisions: {exc}") from exc
    finally:
        repo.close()
    return result
