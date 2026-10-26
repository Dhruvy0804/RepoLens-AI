# Research protocol and defense guide

## Arbitrary-repository analysis versus evaluation

The main analysis accepts the repository URL and issue supplied in the form. It does not load a benchmark or use ground-truth answers. Any accessible public GitHub repository with supported Python/JS/TS source can be analyzed. Benchmark datasets are optional and only needed to measure accuracy against known answers; they do not restrict the analysis input.

## Question and objectives

Does semantic code retrieval improve function-level bug localization over the same LLM given a static source sample? Compare against weighted keyword search and keyword-seeded call-graph traversal. Measure ranking quality, retrieval coverage, failure behavior and cost; do not assume RAG wins.

## Experimental controls

Use identical source snapshots, issues, parsed source functions, top-K, provider/model, temperature and response budgets for paired methods. Python and JS/TS files are indexed together. Comments/docstrings are masked and tests/metadata excluded from primary inputs. Static context follows deterministic repository order; RAG selects code semantically and expands dependencies. Context selection is the treatment.

Use independent cases with manually checked targets, categories, difficulty and issue quality. Pin remote commits or local fingerprints. Coverage preflight checks whether targets exist in the index but never uses answers to select model context. Ground-truth fields go to scoring after predictions.

Separate development cases from held-out evaluation. Freeze settings before running the evaluation set. Keep failures and repeat runs to report variation. Current method order is fixed, so warm-up and caching can affect latency.

## Evidence and metrics

Every requested bug/approach pair is recorded, including clone, parse, coverage, timeout, malformed JSON and empty-response failures. Failures count as accuracy misses. Results store dataset content/hash, source hashes, remote commits, implementation hash, actual package versions, embedding backend, prompt hashes, raw LLM responses, accepted/rejected predictions, retrieval evidence and failure cases.

SUCCESS means valid predictions were returned, not that they were correct. Execution status and accuracy are reported separately.

- Top-1/3/5 accuracy: correct file/function in the first 1, 3 or 5 candidates.
- MRR: average reciprocal rank of the correct function, zero when absent.
- File-level Top-1: correct file at rank one, ignoring function.
- Precision: correct candidates divided by all returned source candidates.
- Recall@K: cases with the answer in the returned list divided by all cases.
- F1: harmonic mean of the above precision and recall.
- Retrieval Recall@K: answer in the first K semantic results for cases where retrieval completed.
- Rejected prediction rate: invalid/duplicate candidates divided by valid plus rejected candidates; N/A for conventional methods. It is a proxy, not a complete hallucination measure.
- Latency: measured per issue; index construction recorded separately.
- Token usage: provider-reported, never estimated.
- CPU and RSS: backend-process samples only, excluding external model servers and GPU.

Fix-test pass rate is not measured in localization experiments. MRR is unavailable outside ground-truth evaluation.

## Interpretation and limitations

Compare paired top-1 RAG-only wins, LLM-only wins and ties. Inspect category/difficulty/issue-quality/scope breakdowns without strong claims from tiny groups.

Failure records distinguish preparation/API/parsing errors from retrieval/ranking misses. A ranking miss does not itself prove a reasoning defect. Read the saved evidence and raw response before attributing a cause.

The bundled smoke fixture is one synthetic bug with explicit expected behavior. Its percentages are not estimates of real-world accuracy. The original twenty-case benchmark source is unavailable and differs from the bundled code; broader conclusions need an accessible, independently checked dataset.

Other limitations:

- Python uses stdlib AST; JS/TS extraction is approximate.
- Call edges match names without full import/type resolution.
- Identifier hints, synthetic case design and dataset selection can bias results even after annotation masking.
- Context truncation and file order affect the static baseline.
- Identical model settings do not guarantee byte-identical outputs on different hardware/server versions.
- No significance claims or confidence intervals are supported by a one-case run.
- Source fingerprints do not replace dependency/runtime version tracking.
- Docker requires a prepared image; passing existing tests does not prove a fix correct.
- This is a local research tool with server-local dataset paths, not an authenticated hosted multi-user service.

## Each student's defense

Explain the question, why the baselines are comparable, where retrieval changes the input, FAISS cosine search, function/call extraction, leakage controls, failure accounting and every metric.

Trace one issue from browser through the shared pipeline and SQLite to the dashboard. Explain one saved failure using retrieval evidence, raw output, rejected candidates and ground truth. Defend what the results support, what they cannot support, and how another person can reproduce the inputs and settings.


## Runtime-evidence ablation

Dataset entries may include failure_logs. Run with evidence enabled and with --without-failure-logs on identical source snapshots and model settings. Compare paired Top-1/3/5, MRR, rejection rates and resource measurements. Save both experiments; an improvement must come from measured results, not from extra knowledge of ground truth. Generated-test and fix verification are separately reported in analysis traces and are not silently added to localization benchmark scores.
