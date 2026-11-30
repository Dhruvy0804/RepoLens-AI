# Pull request review

Open `/pr-review` and paste `https://github.com/<owner>/<repository>/pull/<number>`.
The optional review focus can describe areas such as compatibility or error handling.
No issue description or known bug location is required.

The backend endpoint is `POST /api/pull-requests/review` with `pr_url` and optional `instructions`.
It reuses the configured LLM provider, model and timeout. Public GitHub repositories work without a token within GitHub's API rate limits. `GITHUB_TOKEN` authenticates PR metadata requests. Private Git clones also require working local Git credentials; the token is not inserted into clone URLs.

## Method

1. Resolve PR metadata to fixed base and head SHAs.
2. Clone the repository and check out the head snapshot.
3. Fetch the base and compute the Git merge base. A shallow clone may require fetching full ancestry, which can take time on large repositories.
4. Collect per-file diff hunks against the common ancestor, including non-Python/JS changes. The function parser is not required for this workflow.
5. Send bounded diff evidence to the configured model. PR titles, focus and repository text are treated as untrusted input. Request concrete bugs and regressions with failure scenarios, rather than style advice.
6. Validate the model's JSON schema and reject findings whose file/line is outside the visible head-side hunks.

The response records the exact commits, model, timestamp, changed files, files with visible text hunks, truncation, rejected finding count, and model-reported token usage. High-severity accepted findings produce `changes_requested`; other results require human review. No response automatically approves a merge.

## Coverage and limits

- `CHANGE_CONTEXT_MAX_CHARS` controls the diff budget (default 6000). Files are processed in Git diff order. A large first file may consume the budget. Partial coverage is explicitly labelled; increase the budget only within the model's supported context size.
- Binary changes, fully deleted files and removed lines cannot receive a head-side finding anchor. Files without visible text hunks are excluded from the reviewed-file count. A binary/deletion-only PR fails with an explanation rather than a clean review.
- The reviewer receives diffs, not the entire repository or runtime context. An anchored finding can still be incorrect, and no findings does not mean the PR is safe.
- No repository code is executed. Tests, regression verification, external scanners and GitHub CI status checks are not run by this endpoint. Use CI and human review before merging.
- This page does not post comments, create GitHub checks, merge PRs or automatically run on webhooks.
- Download the JSON report to retain it. PR reviews are not added to bug-analysis history or bug memory. Existing analysis workspaces remain managed by the repository ingestion workflow.

## Verification

Run `python -m unittest discover -s tests -p test_pr_review.py -v` from `backend`.
The tests use temporary Git repositories with diverging base/head histories and mocked model output; they require neither GitHub credentials nor a running LLM.
Frontend route and result rendering checks run with `npm test`; build with `npm run build`.

## Review-output reliability

The reviewer sends its Pydantic JSON schema to the model. Local Ollama calls also enforce that schema through the decoder's response format. Other providers retain prompt-based schema instructions and application validation. A malformed or schema-invalid response gets one correction attempt; transport failures do not. `model_attempts` records the number of calls and token usage includes both parsed responses when available. Two invalid responses return HTTP 502 with an actionable message. Location checks remain mandatory and no failed review becomes an approval.
