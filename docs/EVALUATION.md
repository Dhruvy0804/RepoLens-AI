# Evaluation metrics and interpretation

## Compact AI DevOps view

Measured results and the summary CSV show six essentials: Top-1 accuracy, Top-5 accuracy, execution failure rate, mean localization latency, P95 latency, and mean localization tokens. Case counts remain above the table. Baseline and execution-status details are expandable; memory reuse observations remain separate. The full JSON export retains the complete research metrics described below.

## Run an accuracy experiment

Open Evaluation, enter a dataset JSON path accessible to the backend, inspect it, select methods, and run the experiment. Each case needs a unique bug_id, issue_description, repository URL or local repo_path, ground_truth_file, and ground_truth_function. Pin remote inputs with a full commit hash or local inputs with a source hash. Use Class.method for ambiguous method names.

The bundled backend/local_smoke_dataset.json contains one intentionally buggy local case. From the backend directory, its path is local_smoke_dataset.json. It is an integration check, not a representative research benchmark.

Each selected method receives the same report and supported source snapshot. Ground-truth labels are used for target coverage validation and scoring, never supplied to localizers as context. A missing or ambiguous target produces a preparation failure for every requested method. All requested cases remain in accuracy denominators. Repository memory is explicitly disabled in these experiments.

## Accuracy and ranking

- Top-1 = cases with the correct file/function first / all requested cases.
- Top-3 and Top-5 = cases where the correct location appears within that many returned candidates / all cases. A requested Top-K below 5 limits these metrics; a warning identifies this.
- MRR = mean reciprocal rank of the correct function. Rank 1 contributes 1, rank 2 contributes 0.5, and a miss contributes 0.
- File-level Top-1 checks the file only.
- Recall at requested K = cases with the labelled location anywhere in the candidate list / all cases.
- Candidate precision = correct unique candidate locations / all unique candidate locations.
- Candidate F1 combines micro candidate precision with per-case recall. These definitions assume one labelled root cause per case and should not be presented as multi-label classification scores.
- Retrieval hit rate = retrieval evidence containing the labelled function / cases with measured retrieval evidence. Its denominator is displayed; missing or failed retrieval measurements are excluded from this conditional metric, while end-to-end localization failures still count as misses.
- Rejected candidate rate = invalid rejected candidates / accepted plus rejected candidates. This is a validation proxy, not a full hallucination measurement. The old hallucination_rate JSON field remains as a compatibility alias.

Predictions are sorted by rank, test locations excluded, and duplicate locations removed before applying Top-K. Ranks are renumbered consecutively, so MRR, Top-K, precision and saved predictions use the same candidate list. Failed methods cannot score a correct location from a leftover partial prediction.

## Uncertainty and baseline comparisons

Top-1 includes a 95% Wilson score interval, following [NIST's proportion confidence interval formulation](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm). No trials means no interval. One successful case gives approximately 20.65%–100%, illustrating why a one-case score is weak evidence. Rounded displayed intervals are descriptive, not a guarantee about future repositories.

The interval assumes independent binomial cases. Bugs from one repository or repeated variants can be correlated. Duplicate input reports with distinct IDs are flagged, retained in denominators, and are not independent supporting evidence. The export records unique and repeated input counts.

Structured paired comparisons align candidates with LLM Only by bug ID, not row position. They show candidate-only wins, baseline-only wins, both correct, both wrong, Top-1 difference in percentage points, and MRR difference. Only shared cases are paired. Positive differences favor the candidate. No p-value or statistical significance is claimed; marginal confidence intervals do not test a paired difference.

## Reliability and resources

Execution success/failure rates use recorded method statuses; status counts are exported. Prediction coverage separately measures runs that supplied a valid production candidate. A method can execute successfully but still localize the wrong function.

Mean, median, and linearly interpolated P95 latency use available measurements, including failed-call durations where recorded. Localization excludes index preparation for successful calls; index builds are exported separately. Failed setup/index operations may include preparation work in their error duration. Percentiles are unstable with small samples.

Mean and total reported tokens use provider-reported counts only. Missing usage is unavailable, not zero; measurement counts accompany averages. Conventional methods may legitimately report zero tokens. CPU and RSS cover the backend process, excluding external model servers and GPUs. Test pass rate is not inferred from localization; these experiments do not generate or verify fixes.

## Memory reuse observations

The Evaluation page separately calls GET /api/evaluation/memory (default history window: 200 saved analyses; configurable limit up to 2000). It reports:

- Exact reuse rate among memory-enabled saved runs in the history window.
- Eligible historical pairs linked to their original source analysis.
- Localization-token reduction: 100 × (sum original tokens − sum reused tokens) / sum original tokens, using only pairs with both measurements.
- Observed end-to-end latency reduction using the same formula on recorded total durations. Negative values indicate slower runs.
- Measurement counts and excluded unmatched reuse runs. A zero baseline or missing measurements yields N/A.

Pairs require matching repository, commit, source hash, report/evidence hash, and settings hash. Both records must be completed; a reused copy cannot serve as the original baseline. Source analyses can be loaded outside the current history window by ID.

These are observational cache-reuse costs, not controlled performance or accuracy experiments. Optional tests, warm models, OS caches, hardware and repeated use of one baseline confound latency. Localization tokens exclude explanation/fix/regression usage. No artificial savings, estimated token counts, or accuracy gain is generated.

To study memory scientifically, use independently labelled later bugs, a chronological history split, and matched memory-on/off runs with the same inputs and verification options. Keep this separate from exact-repeat cache reuse and evaluate stale or misleading memory cases.

## Reproducibility and exports

Metrics version 2.0, source/dataset fingerprints, settings, dataset, statuses, candidate lists, failure details, dependencies, measurement counts and paired comparisons are included in saved experiments and full JSON exports. CSV contains the six displayed AI DevOps metrics. Older experiments remain readable; missing new fields show N/A. Rerun an experiment to collect the new fields rather than inventing historical measurements.
