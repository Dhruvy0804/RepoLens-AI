# AI DevOps features

The app and CI workflow remain configured through inputs, environment variables and secrets; no repository or bug answer is selected by application code.

The main form still accepts any public GitHub repository containing supported Python or JavaScript/TypeScript source. All six extensions use that selected repository.

## 1. Failure logs and stack traces

Paste failing test output, build logs, or a stack trace into the optional log field. The server bounds stored log size, matches file/line references against parsed functions, and includes bounded runtime evidence in every localization approach's input.

The result shows matched frames and whether stored logs were truncated. Logs and code go to the configured model; remove secrets before submitting. Prompt context is budgeted separately from the stored log.

For controlled research, dataset entries can include failure_logs. Run the same dataset/settings with and without runtime evidence. The Evaluation page has an inclusion switch; the CLI has --without-failure-logs. Both runs save the chosen setting.

## 2. Commit and pull-request analysis

Enter a full commit SHA, optional comparison SHA, a PR number, or a complete GitHub PR URL. PR metadata resolves exact head/base revisions. A selected commit defaults to comparison with its first parent. The selected snapshot is shallow-cloned and checked out; the analyzer never modifies the remote repository.

Results include the head/base SHAs, changed files, a bounded diff, functions in those files, and potential callers. Caller impact is name-based and is evidence to inspect, not proof that every caller is broken. Whole-repository source remains available so a root cause outside the changed files can still be found.

GITHUB_API_URL and optional server-side GITHUB_TOKEN configure metadata reads. Unauthenticated requests can hit GitHub rate limits. A PR head that changes after selection is resolved to the snapshot used by the analysis. Only public repository cloning is currently supported.

## 3. Regression tests and sandbox verification

Enable Generate a regression test to obtain a proposed pytest test for Python, or a node:test test for JavaScript. Generation uses the issue and source before the proposed patch is supplied. Output accepts structured JSON or one explicit code block and validates syntax/structure where supported. Download and review the test.

Enable verification only after configuring a working Docker engine and a prepared DOCKER_IMAGE containing the repository's dependencies and test runner. A repository-specific noninteractive test_command can override runner detection. The form/API can also select a prepared docker_image for that repository. The local default image built during validation contains Python and pytest only; JS/TS or projects with other dependencies need an appropriate prepared image.

The sandbox uses a temporary copy and:
1. Runs the existing suite before patching.
2. Adds the generated test and runs it against the original code.
3. Applies the proposed fix to the copy.
4. Runs the generated test again.
5. Removes the generated test from the copy and runs the original suite again.

Results preserve commands, exit codes, bounded output, reproduction success, fix success and detected regressions. Verified requires the generated test to reproduce the failure, pass after the patch, and no detected suite regression. Missing suite evidence gives partial verification. Invalid patches, no tests, collection failures and unavailable Docker cannot produce full verification.

Repository code and generated tests never run on the host. Containers have no network, dropped capabilities, no-new-privileges, process/CPU/memory limits, a read-only root, and only a disposable repository copy mounted writable. A passing test remains evidence rather than proof of correctness.

## 4. GitHub Actions integration

The checked-in .github/workflows/ai-devops.yml runs on failed workflow completions, and can be manually dispatched with a repository URL and issue. It excludes its own failures to avoid loops. It uses pinned GitHub Actions and a trusted workflow revision; untrusted PR code is not executed by the diagnostic job.

To enable:
1. Expose only the authenticated /api/ci/analyze route at a runner-accessible HTTPS URL through a reverse proxy. Keep the UI, history, general analysis, dataset, and experiment endpoints private or separately authenticated. The local development server itself should remain on loopback.
2. Set backend CI_API_TOKEN to a long random secret.
3. Add matching repository Actions secret BUG_LOCALIZER_API_TOKEN.
4. Add repository Actions variable BUG_LOCALIZER_API_URL, the service origin without /api.
5. Install both the workflow and .github/scripts/diagnose.py in the monitored repository and commit them to its default branch.

The CI client reads the failed run's pinned commit and downloads bounded logs using the read-only Actions token. Signed log-download URLs receive no authorization header. Logs are read as data without extraction or execution. The client sends evidence to /api/ci/analyze, which requires the configured bearer token.

Outputs are a Markdown job summary and JSON/Markdown diagnostic artifacts. This workflow does not post PR comments, push fixes, merge changes, deploy code, or run arbitrary generated tests on the runner. It needs a reachable analysis service; a development server on someone's localhost is not reachable from a hosted runner.

## 5. Incremental embedding index

The content-addressed SQLite cache reuses vectors for unchanged file/function/code snippets. Changed snippets are embedded again, and deleted functions are absent from the next FAISS index. The in-memory FAISS index is rebuilt from the current snapshot, so stale functions are not retained.

Cache identity includes embedding model, endpoint, input format and optional model revision. Ollama model digests invalidate mutable tags. Sentence-transformers users should set EMBEDDING_REVISION when using mutable remote model names. Different embedding backends are never mixed within an index.

Configure ENABLE_INDEX_CACHE and INDEX_CACHE_DIR. Results show reused/new chunk counts and indexing duration. Source parsing and Git cloning still run on each analysis. Cache entries currently accumulate; remove an unused cache directory while the service is stopped, or add eviction if storage becomes a constraint.

## 6. Observability

The Observability page aggregates recent persisted analyses: success/failure counts, real token usage, cache reuse, total duration and average stage timings. Open a saved analysis for its detailed trace.

Each stage records start time, status, duration and sampled process CPU/RSS. Provider-reported token usage and call duration cover localization, explanation, test generation and fix generation. Structured stage logs include the analysis ID for correlation. No dollar cost is invented; token usage is shown without assumed pricing.

CPU/RSS cover the backend process, not Ollama or external GPUs. Old analyses without traces are excluded. The number of stored analyses limits aggregate coverage.

## Current validation evidence

Automated checks cover API wiring, evidence bounds, PR resolution, real Git diff handling, cache reuse/invalidation/deletion, generated-test validation, isolated before/after orchestration, prevention of false verified labels, CI authentication/payload redaction and trace persistence.

See results/devops-live-checks.json for actual service checks, results/regression-smoke.json for the captured model response, and results/regression-response-validation.json for its subsequent format/syntax validation. The real Docker check in results/docker-verification-smoke.json reproduced the generated test failure before the known fixture patch, passed it afterward, and ran the original suite before/after. The patch was the known fixture correction, not an AI repair success claim. Remote GitHub Actions execution remains unverified; live PR metadata reads hit an unauthenticated GitHub rate limit.
