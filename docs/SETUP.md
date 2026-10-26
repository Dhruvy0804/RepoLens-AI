# Setup

## Backend

Use Python 3.11 or 3.12 and Git. In PowerShell, from the repository root:

    cd backend
    python -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    Copy-Item .env.example .env

Edit .env. It contains example local Ollama settings, all overridable. For a cloud provider, set LLM_PROVIDER, LLM_MODEL and LLM_API_KEY. LLM_BASE_URL optionally overrides its endpoint. OLLAMA_BASE_URL configures Ollama. Never put API keys in frontend variables.

For Ollama, start its service and pull the exact LLM_MODEL and EMBEDDING_MODEL selected in .env. Example model names are not mandatory choices.

    .venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8000

The host and port are deployment choices. Update frontend BACKEND_URL and backend CORS_ORIGINS if changed. SQLite and workspaces default to paths relative to the backend working directory.

## Frontend

In a second terminal:

    cd frontend
    npm ci
    Copy-Item .env.example .env
    npm run dev

Default development address: http://localhost:5173. API calls use same-origin /api through Vite's configurable proxy. BACKEND_URL sets the backend address; FRONTEND_PORT changes the dev port. Separately hosted APIs can use VITE_API_BASE_URL with matching CORS_ORIGINS. Restart Vite after environment changes.

## Evaluation

DEFAULT_DATASET_PATH selects a dataset; the Evaluation page also accepts any server-side dataset JSON path. DEFAULT_REPO_URL is used only when entries omit their repository.

A dataset is a nonempty array with unique bug IDs. Each entry requires:

- bug_id and issue_description.
- repo_url for public GitHub source, or repo_path for local source.
- ground_truth_file and ground_truth_function.
- Optional category, difficulty, issue_quality, scope and issue_type.
- A full forty-character commit_hash for remote revision pinning.
- Optional source_sha256 to pin scanned file content.

Local repo_path is relative to the dataset file. Source is parsed, never executed. An initial run records source_sha256; add that value to your dataset before research runs. Remote commits are checked out rather than overwritten with HEAD. Unpinned inputs are explicitly identified in exported repository metadata.

The bundled local_smoke_dataset.json already pins its source hash. Run all four methods from backend:

    .venv\Scripts\python scripts/run_experiment.py --dataset local_smoke_dataset.json --output ..\results\local-smoke.json

Other datasets can use --dataset, --repo-url, --top-k and --approaches. CLI and API both save full results to SQLite. Latest results: /api/experiments/latest. Saved result: /api/experiments/{id}. Latest summaries: /api/evaluation/summary.

The original twenty-case ShopBug dataset references an unavailable external repository. It is not interchangeable with the bundled one-bug source.

## Verification

Disabled by default. Build an image containing the target application's dependencies and pytest, set DOCKER_IMAGE, and enable ENABLE_DOCKER_VERIFICATION.

A simple target-repository Dockerfile can use:

    FROM python:3.11-slim
    COPY requirements.txt /tmp/requirements.txt
    RUN pip install --no-cache-dir -r /tmp/requirements.txt pytest

Build while dependency downloads are available. Verification itself runs without networking, with a read-only root, resource limits, and only a temporary repository copy mounted writable. It never installs packages at test time. Missing images, collection errors and zero executed tests cannot produce a verified result. Python pytest and JavaScript node:test verification are supported; other runners need an explicit noninteractive command and sufficient output evidence.

Analysis API requests can opt in using run_verification=true. Localization experiments do not generate fixes or measure fix-test pass rates.

## Validation

From backend:

    .venv\Scripts\python -m unittest discover -s tests -v

From frontend:

    npm run build

This machine uses a local environment with shared preinstalled scientific packages and locally pinned OpenAI, Anthropic and HTTPX packages. A clean reproduction should install the complete requirements file in an isolated environment. Actual package versions are stored with experiments.


## AI DevOps extensions

See [DEVOPS.md](DEVOPS.md) for log input, commit/PR selection, generated tests, CI setup, embedding cache configuration and observability. New configuration variables are documented in backend/.env.example.
