# Repository memory

Repository memory is enabled by default for JSON, streaming, and CI analyses. It uses completed analysis records in the existing SQLite database; no new database, model, or migration is required. Keep this database to retain memory between restarts.

## How it works

1. Resolve the repository and commit, clone, scan supported source files, and parse current production functions.
2. Search the latest completed investigations for the exact GitHub owner/repository, normalizing URL case and the .git suffix. Failed analyses and reused copies are excluded.
3. Rank related reports using token-count cosine similarity, with common words removed. This is lexical retrieval, not semantic matching; differently worded reports can be missed.
4. Compare stored function fingerprints with current functions. Report unchanged, changed, missing, or unavailable historical fingerprints.
5. For related reports, provide bounded, explicitly untrusted historical findings to the LLM. Current source remains authoritative. Keyword and structural searches still use the current report and runtime/revision evidence.
6. Reuse localization, explanation, and proposed fix only when the commit, scanned source content, full report, failure logs, revision evidence, Top-K, prompt version, and configured model/context settings match. All four previous approaches must have succeeded and both an explanation and fix must exist. Otherwise run fresh analysis.
7. Requested regression tests are generated again; requested Docker verification is run again. Historical verification is never presented as a new test result.
8. Save the new result and measured trace through the existing analysis persistence. Similarity never means correctness or a probability.

The UI has a **Use past bug memory** switch and a **Repository memory** result panel with dates, commits, previous findings, code-change indicators, historical test status, and links to the original investigations. Switch memory off for fresh analysis. History is still saved when recall is off.

## Clearing saved memory

History has a Clear history action with confirmation. It permanently removes all saved analysis records and their associated fixes, so those investigations are no longer available to memory, history or operational trace views. It does not delete evaluation experiments, embedding vectors, or repository workspace files. Clearing history does not cancel an analysis that is still running; a later completed run can create a new record.

## Configuration

- ENABLE_REPOSITORY_MEMORY=true: server-wide recall switch.
- MEMORY_SEARCH_LIMIT=200: latest completed records searched within the repository.
- MEMORY_MAX_MATCHES=3: maximum related investigations shown and considered for context.
- MEMORY_MIN_SIMILARITY=0.45: lexical similarity threshold (not confidence).
- MEMORY_CONTEXT_CHARS=1500: maximum historical context characters within the existing total context budget.

Send use_memory=false in an analysis request to bypass recall for that request. Older saved analyses without fingerprints can supply historical hints but cannot qualify for exact reuse. New eligible analyses automatically carry fingerprints. Pipeline-only calls without an explicit memory store do not access application history.

## Measurement and limits

Current-run telemetry records actual calls, tokens, and duration; it does not add historical token usage to new usage. Reused approach details have zero new tokens/latency and an explicit reuse stage. A reused run does not build a new semantic index. The original index/retrieval evidence is historical. Clone/parse checks still cost time. No fixed savings percentage is claimed.

The reproducible test suite uses controlled model responses and an isolated SQLite database to check a one-week repeat, zero new model calls on exact reuse, fresh analysis after code/report/log/model/commit changes, cross-owner isolation, missing functions, fresh-analysis override, JSON/SSE persistence, repeated verification, and database-read fallback. These checks establish workflow behavior, not real-world accuracy improvements.

Evaluation experiments call localizers directly and do not use application memory, preserving the existing baselines. A research study of memory should report a separate memory-enabled condition using chronological train/history and held-out later reports, including stale-memory errors, accuracy, tokens, and latency.

Memory is scoped to a repository in this single-user application, not to authenticated users or organizations. Do not deploy a shared multi-user service without tenant isolation and access controls. Unverified previous findings are labelled unconfirmed; even previously test-verified fixes may be unsuitable for a changed bug. Accepted/rejected feedback learning and semantic memory search are not implemented.

## Why a result was recalled but not reused

Related completed or partially completed investigations can supply hints. Each recalled match lists reuse blockers: changed code, issue/log context, commit, model/settings, unsuccessful methods, or a missing explanation/fix. Exact reuse still requires a fully completed investigation with all four methods successful. Partial results are never promoted into exact reuse.
