"""GitHub Actions integration client. Uses only the standard library."""

import io

import json

import os

import re

import urllib.error

import urllib.parse

import urllib.request

import zipfile

from pathlib import Path





class NoRedirect(urllib.request.HTTPRedirectHandler):

    def redirect_request(self, req, fp, code, msg, headers, newurl):

        return None





def read_url(url, headers=None, max_bytes=2_000_000):

    with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=60) as response:

        data = response.read(max_bytes + 1)

    if len(data) > max_bytes:

        raise ValueError("CI log archive exceeds the configured size limit.")

    return data





def workflow_logs(event):

    run = event.get("workflow_run")

    if not run:

        return ""

    api = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")

    slug = os.environ["GITHUB_REPOSITORY"]

    run_id = int(run["id"])

    url = api + f"/repos/{slug}/actions/runs/{run_id}/logs"

    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],

                                                  "Accept": "application/vnd.github+json"})

    max_bytes = int(os.environ.get("CI_LOG_MAX_BYTES", "2000000"))

    try:

        with urllib.request.build_opener(NoRedirect).open(request, timeout=60) as response:

            data = response.read(max_bytes + 1)

    except urllib.error.HTTPError as exc:

        if exc.code != 302:

            raise

        location = exc.headers["Location"]

        if urllib.parse.urlparse(location).scheme != "https":

            raise ValueError("Refusing a non-HTTPS log download.")

        # Signed archive URLs receive no GitHub authorization header.

        data = read_url(location, max_bytes=max_bytes)

    if len(data) > max_bytes:

        raise ValueError("CI log archive exceeds the configured size limit.")

    with zipfile.ZipFile(io.BytesIO(data)) as archive:

        if sum(entry.file_size for entry in archive.infolist()) > max_bytes:

            raise ValueError("Expanded CI logs exceed the configured size limit.")

        logs = "\n\n".join(entry.filename + "\n" + archive.read(entry).decode("utf-8", errors="replace")

                           for entry in archive.infolist() if not entry.is_dir())

    return logs[-int(os.environ.get("CI_LOG_MAX_CHARS", "50000")):]





def build_payload(event, logs):

    run = event.get("workflow_run")

    repo = (os.environ.get("INPUT_REPO_URL") or (run or {}).get("repository", {}).get("html_url")
            or event.get("repository", {}).get("html_url", ""))

    sha = os.environ.get("INPUT_COMMIT_SHA") or (run or {}).get("head_sha")

    issue = os.environ.get("INPUT_ISSUE") or (

        "Investigate the failed CI workflow: " + str((run or {}).get("name", ""))

    )

    for key in ("GITHUB_TOKEN", "BUG_LOCALIZER_API_TOKEN"):

        secret = os.environ.get(key)

        if secret:

            logs = logs.replace(secret, "[REDACTED]")

    if not repo or (sha and not re.fullmatch(r"[0-9a-fA-F]{40}", sha)):

        raise ValueError("A repository URL and valid optional commit SHA are required.")

    return {"repo_url": repo, "issue_description": issue, "failure_logs": logs, "commit_sha": sha,

            "run_verification": False, "generate_regression_test": False}





def markdown_report(result):

    def safe(value):

        return str(value).replace(chr(96), "'").replace("\n", " ")

    lines = ["# AI DevOps diagnostic report", "", "Status: " + safe(result["status"]),

             "Repository: " + safe(result["repo_url"]), "Commit: " + safe(result["commit_hash"]), ""]

    if result.get("error"):

        lines += ["Error: " + safe(result["error"]), ""]

    for prediction in result.get("primary_predictions", [])[:5]:

        lines.append("- " + safe(prediction["file"]) + " :: " + safe(prediction["function"]) +

                     " — " + safe(prediction["reason"]))

    explanation = result.get("bug_explanation")

    if explanation:

        lines += ["", safe(explanation.get("why_is_it_wrong", ""))]

    telemetry = result.get("telemetry", {})

    lines += ["", "Measured duration (ms): " + str(telemetry.get("duration_ms", "N/A")),

              "LLM tokens: " + str(telemetry.get("total_llm_tokens", "N/A")),

              "", "AI predictions require review. This job does not modify source or merge changes."]

    return "\n".join(lines)





def main():

    event_path = os.environ.get("GITHUB_EVENT_PATH")

    event = json.loads(Path(event_path).read_text()) if event_path else {}

    payload = build_payload(event, workflow_logs(event))

    endpoint = os.environ["BUG_LOCALIZER_API_URL"].rstrip("/")

    parsed = urllib.parse.urlparse(endpoint)

    if parsed.scheme != "https" and parsed.hostname not in ("localhost", "127.0.0.1"):

        raise ValueError("Use HTTPS for a remote analysis API.")

    token = os.environ["BUG_LOCALIZER_API_TOKEN"]

    request = urllib.request.Request(endpoint + "/api/ci/analyze",

                                    data=json.dumps(payload).encode(), method="POST",

                                    headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})

    # Do not forward the API token through redirects.

    with urllib.request.build_opener(NoRedirect).open(

        request, timeout=int(os.environ.get("CI_ANALYSIS_TIMEOUT_SECONDS", "1500"))

    ) as response:

        result = json.loads(response.read())

    output = Path(os.environ.get("CI_REPORT_DIR", "ai-devops-report"))

    output.mkdir(parents=True, exist_ok=True)

    (output / "analysis.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    report = markdown_report(result)

    (output / "report.md").write_text(report, encoding="utf-8")

    if os.environ.get("GITHUB_STEP_SUMMARY"):

        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:

            summary.write(report)

    if result["status"] == "failed":

        raise SystemExit("Analysis failed; see the saved diagnostic artifact.")





def run():

    try:

        main()

        return 0

    except Exception as exc:

        message = str(exc)

        for key in ("GITHUB_TOKEN", "BUG_LOCALIZER_API_TOKEN"):

            secret = os.environ.get(key)

            if secret:

                message = message.replace(secret, "[REDACTED]")

        output = Path(os.environ.get("CI_REPORT_DIR", "ai-devops-report"))

        output.mkdir(parents=True, exist_ok=True)

        (output / "analysis.json").write_text(

            json.dumps({"status": "integration_error", "error": message}, indent=2), encoding="utf-8")

        (output / "report.md").write_text("# AI DevOps integration error\n\n" + message, encoding="utf-8")

        print("CI diagnostic integration failed; see the saved report.")

        return 1





if __name__ == "__main__":

    raise SystemExit(run())

