# Initial project review (historical)\n\nThis review describes the original clone before the research-workflow fixes. See [RESEARCH.md](RESEARCH.md) and [SETUP.md](SETUP.md) for current behavior.

Reviewed on 2026-10-27 at commit `b9f37fc58aef577b95506e65bbab53de5c0dd780`.

## Purpose

This is a research prototype for locating buggy functions from a GitHub URL and a natural-language issue. It compares keyword search, structural analysis, LLM-only reasoning, and retrieval-augmented LLM reasoning. It also proposes an explanation and a single-function fix. It does not automatically commit or push fixes.

## Main request flow

```text
BugAnalysis.tsx
  -> api/client.ts: analyzeRepositoryStream()
  -> POST /api/repositories/analyze (ordinary JSON request)
  -> api/routes.py: analyze_repository()
  -> pipeline.py: BugLocalizerPipeline.analyze()
     -> shallow clone, record HEAD, detect one primary language
     -> scan files, parse functions, resolve calls by function name
     -> keyword search and structural search
     -> embed function chunks and build an in-memory FAISS index
     -> LLM-only localization
     -> RAG + LLM localization
     -> reciprocal-rank consensus across the four approaches
     -> explanation and proposed fix for the top candidate
     -> optional Docker verification
  -> save internal result JSON in SQLite
  -> convert internal models to API response
  -> Dashboard.tsx and its panels
```

The frontend function name suggests streaming, but it calls the synchronous endpoint. Progress messages are scheduled by timers; they do not report actual backend progress. Real results populate the UI when the response arrives. The form always sends `run_verification: false`.

## Where the code lives

| Area | Main files | Responsibility |
| --- | --- | --- |
| API startup | `backend/main.py` | FastAPI, CORS, database initialization |
| API contracts | `backend/api/schemas.py`, `frontend/src/types.ts` | Request and response shapes |
| Analysis orchestration | `backend/pipeline.py` | Four methods, consensus ranking, explanation, fix, verification |
| Alternative SSE path | `backend/api/streaming.py` | Separate pipeline with events and keepalive pings |
| Repository handling | `backend/core/ingestion.py` | HTTPS GitHub URL validation, shallow cloning, scanning, exclusions |
| Parsing | `backend/core/parser.py`, `js_parser.py` | Python stdlib AST; regex extraction for JS/TS |
| Shared models | `backend/core/models.py` | FunctionUnit, predictions, analysis, fixes, verification, metrics |
| Localization | `backend/localization/` | Four methods, embeddings, prediction validation, LLM clients, prompts |
| Explanation and fix | `backend/explanation/explainer.py`, `backend/fix/generator.py` | Structured LLM output, function replacement proposal, diff |
| Verification | `backend/verification/sandbox.py` | Temporary repository copy, tests before/after patch in Docker |
| Evaluation | `backend/evaluation/` | Dataset loading, experiment execution, measured metrics, illustrative preview |
| Storage | `backend/storage/database.py` | SQLAlchemy tables and SQLite persistence |
| Frontend routes | `frontend/src/App.tsx`, `pages/` | Analysis, evaluation, history, saved analysis details |
| Results UI | `frontend/src/components/Dashboard.tsx`, `components/panels/` | Stats, comparisons, retrieval evidence, rankings, root cause, fix, verification |
| Local example | `shopbug/` | Small intentional discount bug and eight tests |
| Research dataset | `backend/shopbug_dataset.json` | Twenty ground-truth entries targeting the separate ShopBug repository |

Older card components, CandidateList, and ApproachComparison coexist with the newer panel dashboard. Follow Dashboard's actual imports when changing the active results UI.

## The four methods

| Method | Actual implementation |
| --- | --- |
| Keyword | Extract non-stopword tokens; add 3 for a function-name match, 2 for a file-path match, and 1 for a source-code match per token. This is weighted substring matching, not TF-IDF. |
| Structural | Reuse keyword scores to select source-function seeds; traverse callers and callees up to three hops; rank using `(keyword_score + 1) / (distance + 1)`. |
| LLM only | Supply a static source-code sample of roughly 5,000 characters, with up to twenty verbatim function snippets. No semantic retrieval. |
| RAG + LLM | Embed the issue, retrieve at least fifteen candidates, prefer source chunks, normally send four chunks plus up to three dependency chunks, then validate LLM predictions against the parsed repository. |

Both LLM methods share JSON/prose extraction and prediction validation. Matching is permissive: normalized paths, basenames, stems, suffixes, and substring function matches. That can resolve malformed answers, but can also accept an incorrect location. Invalid predictions are tracked on successful results; the all-rejected result branches omit the rejection list.

The synchronous final ranking sums `1 / rank` per file/function across approaches and removes test predictions. It preserves a contributing prediction's explanation and evidence label rather than computing a calibrated confidence score.

## Models, configuration, and data

- `backend/config/settings.py` and `backend/.env.example` default to OpenAI, `gpt-4o`, and sentence-transformers `all-MiniLM-L6-v2`. Docker verification defaults to enabled in settings, although analysis requests default to disabled. The README's Ollama defaults differ from the code.
- The LLM client supports OpenAI, Anthropic, and Ollama. Ollama's URL is fixed at `http://localhost:11434/v1`.
- Recognized Ollama embedding names use local Ollama endpoints and fall back to sentence-transformers. A sentence-transformers model may require downloading weights; the package does not bundle those weights.
- FAISS uses normalized vectors and exact inner-product search. The main analysis rebuilds the index per request. Experiments cache repository parsing and RAG localizers per repository URL within a runner.
- SQLite defaults to `backend/buglocalizer.db` when started from backend. Clones accumulate under `backend/workspaces/`; successful runs do not clean them up.
- Analysis rows persist the complete internal result. Experiment and fix tables/helpers exist, but the experiment endpoint/runner does not call their save methods.
- LLM prompts contain issue text and source snippets. With a cloud provider, those are sent to that provider.

## Routes and evaluation

Frontend routes are `/`, `/evaluation`, `/history`, and `/repository/:analysisId`. History is available directly but absent from the navigation.

The API implements health, synchronous analysis, SSE analysis, saved analysis retrieval, history, illustrative evaluation preview, experiment execution, and placeholder experiment/summary reads.

Experiments load the JSON dataset, obtain parsed code for each repository, run selected approaches, and compare predictions with ground truth. Metrics include Top-1/3/5 accuracy, MRR, file-level accuracy, precision/recall/F1, retrieval recall, rejection rate, latency, tokens, and sampled process CPU/memory. Test pass rate stays unavailable because this runner only localizes; it does not generate or verify fixes. Resource sampling measures the backend process, not a separate Ollama server or GPU.

The evaluation page initially displays explicitly labeled illustrative values from `evaluation/demo_metrics.py`, persisted during database initialization. Real results replace them in React state after an experiment and can be exported to JSON. CSV export only includes experiment ID, status, and total bug count.

## Material limitations found

1. **The two pipelines differ.** SSE prefers RAG predictions, then LLM, structural, and keyword; it can fall back to test predictions. It does not persist the result or perform verification. The synchronous path uses consensus, persists analyses, and supports verification.
2. **Language support is narrower than scanning suggests.** Detection recognizes Python, JS/TS, Java, Go, and Rust, but parsers only implement Python and JS/TS. Only the detected primary language is scanned. Five of the twenty benchmark entries target JS/TS, so a single-language index cannot cover the entire mixed-language dataset.
3. **Research isolation is incomplete.** Metadata paths are excluded, but function comments/docstrings remain in prompts. The bundled discount example explicitly states the bug and correct fix inside the function docstring and comments. Its localization results are therefore not a blind benchmark.
4. **Experiment reproducibility/persistence is incomplete.** Dataset commit hashes are replaced by newly cloned HEAD hashes rather than checked out. `/api/evaluation/summary` always returns an empty list, and `/api/experiments/{id}` always returns `not_found`. Results are not restored after a frontend reload.
5. **The CLI cannot load the default dataset as shipped.** B006 onward omit repo_url; the web endpoint supplies a default repository, but the CLI does not expose or provide one. Confirmed by invoking the dataset loader without a default.
6. **Some displayed metrics and labels are misleading.** The same-query panel's preliminary MRR is `1 / top_prediction.rank` without ground truth, usually 1.0. The final-ranking source label prefers RAG whenever RAG has predictions, even though the synchronous ranking is consensus. Keyword/structural prediction-count fields remain their model defaults of zero despite returning predictions.
7. **Verification needs work before relying on it.** A stock `python:3.11-slim` container has no pytest or application dependencies; pip runs with networking disabled and a read-only root filesystem, and installation errors are ignored. The pytest detail parser expects status-first lines rather than ordinary verbose test lines. Function replacement also lacks syntax validation and robust indentation handling for methods.
8. **Some configuration is unused.** Clone timeout and maximum repository size are declared but not enforced. AnalyzeRequest.rag_top_k is accepted but not applied. Frontend analysis and experiment URLs are hardcoded to localhost:8000.
9. **Failure handling can bias experiments.** Raised approach failures can be skipped rather than counted as failed predictions; all-rejected LLM results lose rejection counts. The experiment route also converts its own intended 422 exception into a 500 through a broad catch.

## Checks performed

| Check | Result |
| --- | --- |
| `npm ci --no-audit --no-fund` | Installed locked frontend dependencies |
| `npm run build` | TypeScript and Vite production build passed |
| `python -m unittest discover -s tests -v` from backend | Four tests passed |
| FastAPI TestClient using a temporary SQLite database | Startup, health, history, preview, summary, placeholder experiment read, invalid URL rejection, and saved-analysis round trip passed |
| Parse local ShopBug and run keyword/structural localization | Eight Python files, thirteen functions; both methods rank calculate_discount first for the example issue |
| Load benchmark with default repository URL | Twenty entries loaded, including five JS/TS locations |
| `python -m pytest tests -q` from shopbug | Three passed, five failed as expected for the intentional bug |

No application source was changed. Full LLM inference, embedding downloads/retrieval, remote benchmark execution, Docker verification, and browser interaction were not exercised. Backend checks used the existing Python environment rather than a fresh installation of all pinned requirements.
