# Repository-aware bug localization

A research prototype comparing keyword search, call-graph search, LLM-only reasoning, and retrieval-augmented LLM reasoning on identical bug reports.

The app clones a public HTTPS GitHub repository, parses Python and JS/TS functions, masks comments/docstrings, ranks source locations, and proposes an explanation and function-level fix. JSON and SSE analysis share one pipeline. Optional verification runs only inside a configured Docker image.

## AI DevOps extensions

The app accepts failure logs and stack traces, analyzes commit/PR snapshots, generates regression tests, verifies patches in Docker, integrates with failed GitHub Actions runs, reuses unchanged embeddings, and records stage-level observability. See [the feature guide](docs/DEVOPS.md) for configuration and validation limits.

## Repository memory

Previous investigations are retrieved for the same repository and checked against current code. Exact repeats can reuse complete findings; related or changed bugs receive fresh analysis with historical context. Requested verification runs again. See [memory behavior and limits](docs/MEMORY.md).

## Pull request review

Open **PR review**, paste a GitHub pull request URL, and optionally describe a review focus. The app reviews the pinned head against its common ancestor with the base branch and returns a summary, severity-labelled findings, file/line locations, suggested fixes, and a downloadable JSON report. See [PR review setup and limits](docs/PR_REVIEW.md).

## Run and reproduce

See [setup](docs/SETUP.md) and [the research protocol](docs/RESEARCH.md), and [evaluation metrics](docs/EVALUATION.md). Backend settings come from environment variables or backend/.env; frontend routing comes from frontend/.env. Repositories, datasets, models, endpoints, context budgets, CORS, and Docker images are configurable.

Evaluation shows only measured, saved experiments. Dataset counts come from the selected JSON. Full JSON exports include inputs, settings, raw responses, predictions, failures, fingerprints, and index timings; CSV exports include summary metrics.

The bundled local_smoke_dataset.json is a pinned one-case integration fixture, not a general research benchmark. The original twenty-case shopbug_dataset.json references an unavailable external repository and does not match the bundled source.

## Checks

From backend: python -m unittest discover -s tests -v

From frontend: npm run build

The separate shopbug/tests intentionally contains failures for the example bug.

## Main files

- backend/pipeline.py: shared analysis and consensus ranking.
- backend/core/: ingestion, mixed-language parsing, context masking.
- backend/localization/: baselines, embeddings, FAISS, LLM clients and validation.
- backend/evaluation/: paired experiments, metrics and failures.
- backend/storage/database.py: SQLite persistence.
- frontend/src/pages/Evaluation.tsx: measured results and configuration.
- docs/PROJECT_GUIDE.md: historical review before these fixes.
