import { useEffect, useState } from 'react'
import { FlaskConical, Play, FileJson2 } from 'lucide-react'
import { getConfiguration, getLatestExperiment, inspectDataset, runExperiment, getMemoryEvaluation } from '../api/client'

const METHODS = [
  { key: 'keyword', name: 'Keyword Search', description: 'Weighted keyword matches in names, paths, and code; no LLM.' },
  { key: 'structural', name: 'Structural Analysis', description: 'Keyword-seeded traversal of callers and callees; no LLM.' },
  { key: 'llm_only', name: 'LLM Only', description: 'Static source sample without semantic retrieval.' },
  { key: 'rag_llm', name: 'RAG + LLM', description: 'Semantic retrieval and dependency context, followed by the same LLM.' },
]
const METRICS = [
  ['top1_accuracy', 'Bug found first (Top-1)', 'Correct function ranked first / all requested cases, including failures.'],
  ['top5_accuracy', 'Bug in top 5 suggestions', 'Correct function among the first 5 returned candidates. Limited by requested Top-K.'],
  ['failure_rate', 'Failed analysis rate', 'Timeouts, errors and empty responses / runs with a recorded status. Lower is better.'],
  ['avg_latency_ms', 'Average localization time (ms)', 'Mean measured localization duration. Index preparation is exported separately; failed setup calls may include preparation work. Fix testing is not included.'],
  ['p95_latency_ms', 'P95 localization latency (ms)', '95th percentile of measured durations: indicates slow runs. Unstable with few cases.'],
  ['avg_tokens', 'Average LLM tokens', 'Mean provider-reported tokens for localization. Missing counts are excluded, not replaced with zero.'],
]

const FRACTIONS = new Set(['top1_accuracy', 'top3_accuracy', 'top5_accuracy', 'file_level_top1',
  'precision', 'recall', 'f1_score', 'retrieval_recall_at_k', 'rejected_prediction_rate',
  'success_rate', 'failure_rate', 'prediction_coverage', 'empty_prediction_rate'])

export function metric(value: any, key: string): string {
  if (key === 'top1_ci95') return Array.isArray(value) && value.length === 2
    ? value.map(v => (v * 100).toFixed(1) + '%').join(' – ') : 'N/A'
  if (typeof value !== 'number' || !Number.isFinite(value)) return 'N/A'
  if (FRACTIONS.has(key)) return (value * 100).toFixed(1) + '%'
  return Number.isInteger(value) ? String(value) : value.toFixed(3)
}

export function EvaluationMetrics({ result }: { result: any }) {
  const paired = result.comparison?.paired ?? []
  return <>
    {!result.configuration?.metrics_version && <p className="text-xs text-amber-700">This is an older experiment. Run a new experiment to collect the additional metrics.</p>}
    {result.dataset_quality && <p className="text-xs text-slate-500">
      {result.dataset_quality.unique_inputs} distinct inputs · {result.dataset_quality.duplicate_input_cases} repeated inputs. {result.dataset_quality.note}
    </p>}
    <div className="overflow-auto"><table className="w-full text-sm">
      <caption className="text-left text-xs text-slate-500 pb-3">Six essentials: bug-finding accuracy, reliability, speed, and model usage. Hover over a metric for its definition. Detailed research metrics remain in the full JSON export.</caption>
      <thead><tr><th className="text-left">Metric</th>{result.summaries.map((s: any) => <th key={s.approach}>{s.approach}</th>)}</tr></thead>
      <tbody>{METRICS.map(([key, label, description]) => <tr key={key}>
        <th scope="row" className="!normal-case !tracking-normal !whitespace-normal text-left !bg-transparent" title={description}>{label}<span className="sr-only">: {description}</span></th>
        {result.summaries.map((summary: any) => <td className="text-center font-mono text-xs" key={summary.approach}>{metric(summary[key], key)}</td>)}
      </tr>)}</tbody>
    </table></div>
    <details className="evidence-disclosure"><summary>Execution status by method</summary>
      {result.summaries.map((summary: any) => <p className="text-xs text-slate-500 my-2" key={summary.approach}>
        {summary.approach}: {Object.entries(summary.status_counts ?? {}).map(([status, count]) => status + ' (' + count + ')').join(', ') || 'Not recorded in this older experiment'}
      </p>)}
    </details>
    {result.summaries.map((summary: any) => (summary.warnings ?? []).map((warning: string) =>
      <p key={summary.approach + warning} className="text-xs text-amber-700">{summary.approach}: {warning}</p>))}
    {paired.length > 0 && <details className="evidence-disclosure space-y-3">
      <summary>Baseline comparison against LLM Only</summary>
      <p className="text-xs text-slate-500">The same labelled bugs are paired by ID. Positive percentage-point differences favor the candidate. No statistical significance is claimed.</p>
      <div className="overflow-auto"><table className="w-full text-xs">
        <thead><tr><th>Candidate</th><th>Cases</th><th>Wins</th><th>Losses</th><th>Top-1 difference (pp)</th></tr></thead>
        <tbody>{paired.map((pair: any) => <tr key={pair.candidate}>
          <td>{pair.candidate}</td>{['paired_cases', 'wins', 'losses', 'top1_difference_pp'].map(key => <td className="text-center" key={key}>{metric(pair[key], key)}</td>)}
        </tr>)}</tbody>
      </table></div>
    </details>}
  </>
}

export function MemoryEvaluation({ data }: { data: any }) {
  if (!data) return <p className="text-sm text-slate-500">No memory measurements loaded.</p>
  const reduction = (value: any) => typeof value === 'number' ? value.toFixed(1) + '%' : 'N/A'
  return <div className="space-y-4">
    <p className="text-xs text-slate-500">{data.memory_enabled_runs} memory-enabled runs · {data.reused_runs} exact reuse runs · {data.matched_pairs} matched historical pairs. Scope: latest up to {data.history_limit} saved analyses.</p>
    <div className="grid sm:grid-cols-3 gap-3">
      <div className="repo-stat"><p className="text-xs text-slate-500">Exact reuse rate</p><p className="text-xl mt-2">{metric(data.reuse_rate, 'success_rate')}</p></div>
      <div className="repo-stat"><p className="text-xs text-slate-500">Observed localization-token reduction</p><p className="text-xl mt-2">{reduction(data.localization_tokens?.reduction_percent)}</p><p className="field-hint">{data.localization_tokens?.pairs ?? 0} pairs with token measurements</p></div>
      <div className="repo-stat"><p className="text-xs text-slate-500">Observed total-latency reduction</p><p className="text-xl mt-2">{reduction(data.end_to_end_latency?.reduction_percent)}</p><p className="field-hint">{data.end_to_end_latency?.pairs ?? 0} measured pairs; negative means slower</p></div>
    </div>
    <p className="text-xs text-slate-500">{data.note}</p>
    {data.unmatched_reused_runs > 0 && <p className="text-xs text-amber-700">{data.unmatched_reused_runs} reuse runs had no eligible baseline pair and were excluded from reductions.</p>}
  </div>
}

export default function EvaluationPage() {
  const [configuration, setConfiguration] = useState<any>(null)
  const [datasetPath, setDatasetPath] = useState('')
  const [repoUrl, setRepoUrl] = useState('')
  const [topK, setTopK] = useState<number | ''>('')
  const [methods, setMethods] = useState(METHODS.map(m => m.key))
  const [dataset, setDataset] = useState<any>(null)
  const [experiment, setExperiment] = useState<any>(null)
  const [running, setRunning] = useState(false)
  const [useLogs, setUseLogs] = useState(true)
  const [error, setError] = useState('')
  const [memoryData, setMemoryData] = useState<any>(null)
  const [memoryError, setMemoryError] = useState('')
  const [memoryLoading, setMemoryLoading] = useState(false)
  async function refreshMemory() {
    setMemoryLoading(true); setMemoryError('')
    try { setMemoryData(await getMemoryEvaluation()) }
    catch (e: any) { setMemoryError(e.message) }
    finally { setMemoryLoading(false) }
  }
  useEffect(() => { void refreshMemory() }, [])
  const result = experiment?.results

  useEffect(() => {
    let active = true
    getConfiguration().then(config => {
      if (!active) return
      setConfiguration(config)
      setDatasetPath(config.default_dataset_path || '')
      setRepoUrl(config.default_repo_url || '')
      setTopK(config.rag_top_k)
      setDataset(config.dataset || null)
      if (config.dataset_error) setError(config.dataset_error)
    }).catch(e => { if (active) setError(e.message) })
    getLatestExperiment().then(value => { if (active) setExperiment(value) })
      .catch(e => { if (active && e.response?.status !== 404) setError(e.message) })
    return () => { active = false }
  }, [])

  async function inspect() {
    setError('')
    try { setDataset(await inspectDataset(datasetPath, repoUrl)) }
    catch (e: any) { setDataset(null); setError(e.response?.data?.detail || e.message) }
  }

  async function run() {
    setRunning(true); setError('')
    try {
      if (!methods.length || topK === '') throw new Error('Select at least one method and a valid top-K.')
      const metadata = await inspectDataset(datasetPath, repoUrl)
      setDataset(metadata)
      setExperiment(await runExperiment({
        bug_dataset_path: datasetPath, repo_url: repoUrl, approaches: methods, top_k: topK, use_failure_logs: useLogs,
      }))
    } catch (e: any) { setError(e.response?.data?.detail || e.message) }
    finally { setRunning(false) }
  }

  function download(csv = false) {
    const rows = result.summaries.map((summary: any) => [
      summary.approach, ...METRICS.map(([key]) => summary[key] ?? ''),
    ])
    const body = csv
      ? [['approach', ...METRICS.map(([key]) => key)], ...rows]
        .map(row => row.map((v: unknown) => JSON.stringify(String(v))).join(',')).join('\n')
      : JSON.stringify(experiment, null, 2)
    const url = URL.createObjectURL(new Blob([body], { type: csv ? 'text/csv' : 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'experiment-' + experiment.experiment_id + (csv ? '.csv' : '.json')
    link.click(); URL.revokeObjectURL(url)
  }

  return (
    <div className="space-y-6">
      <section className="page-intro">
        <div className="page-eyebrow"><FlaskConical size={12} /> Research &amp; evaluation</div>
        <h1>Measure the <em>difference.</em></h1>
        <p>Does semantic repository retrieval improve function-level bug localization over the same LLM with static context and conventional search?</p>
        <p className="text-sm text-slate-500">Primary comparison: RAG + LLM versus LLM Only on identical bug reports and source snapshots. Keyword and structural search provide conventional baselines. Model settings are shared; context selection differs.</p>
      </section>

      <details className="card evidence-disclosure">
        <summary>How does evaluation work?</summary>
        <ol className="list-decimal ml-5 space-y-2 text-sm text-slate-600">
          <li>Supply a dataset of bug reports with independently confirmed files and functions, pinned to the code version where each bug exists.</li>
          <li>Run the selected methods on the same reports and code. The models receive the report and source, not the labelled answer.</li>
          <li>Compare their ranked predictions with the labels, then measure accuracy, execution failures, latency, and tokens.</li>
        </ol>
        <p className="text-xs text-slate-500 mt-4">A repository can be analyzed without labels, but its localization accuracy cannot be measured until the correct locations are independently known. Memory observations below come from saved runs and do not establish accuracy improvements.</p>
      </details>
      <section className="card space-y-4">
        <div className="section-heading"><div><h2>Configure an experiment</h2><p>Select the dataset, methods, and evidence for a reproducible comparison.</p></div><span className="section-heading-icon"><FlaskConical size={18} /></span></div>
        <label className="block text-sm">Labelled bug dataset JSON path
          <input className="field mt-2" value={datasetPath}
            onChange={e => { setDatasetPath(e.target.value); setDataset(null) }} disabled={running} aria-describedby="dataset-format-hint" />
        </label>
        <p id="dataset-format-hint" className="field-hint">Use a JSON array of bug reports with confirmed correct files and functions. An exported analysis JSON is not a dataset. For the bundled example, enter local_smoke_dataset.json.</p>
        <label className="block text-sm">Default repository URL (optional when entries specify a source)
          <input className="field mt-2" value={repoUrl}
            onChange={e => { setRepoUrl(e.target.value); setDataset(null) }} disabled={running} />
        </label>
        <label className="block text-sm">Top-K
          <input type="number" min="1" max="20" className="bg-slate-50 rounded p-2 ml-3 w-20"
            value={topK} onChange={e => setTopK(e.target.value === '' ? '' : Number(e.target.value))} disabled={running} />
        </label>
        <div className="grid md:grid-cols-2 gap-3">
          {METHODS.map(method => (
            <label key={method.key} className="method-select">
              <input type="checkbox" className="mr-2" checked={methods.includes(method.key)} disabled={running}
                onChange={e => setMethods(prev => e.target.checked ? [...prev, method.key] : prev.filter(k => k !== method.key))} />
              {method.name}<p className="mt-2 text-xs text-slate-500">{method.description}</p>
            </label>
          ))}
        </div>
        <label className="block text-sm"><input type="checkbox" checked={useLogs} onChange={e => setUseLogs(e.target.checked)} disabled={running} className="mr-2" />Include failure logs from dataset entries (disable for an issue-only comparison)</label>
        <div className="flex gap-3">
          <button className="btn-secondary" onClick={inspect} disabled={running || !datasetPath}><FileJson2 size={14} />Inspect dataset</button>
          <button className="btn-primary" onClick={run} disabled={running || !datasetPath || !methods.length || topK === ''}>
            <Play size={14} />{running ? 'Experiment running...' : 'Run experiment'}
          </button>
        </div>
        {dataset && <div className="dataset-summary">
          <p>{dataset.name}: {dataset.total} cases</p>
          <p className="break-all">{dataset.repositories.join(', ')}</p>
          {Object.entries(dataset.breakdowns).map(([key, counts]) =>
            <p key={key}>{key}: {Object.entries(counts as object).map(([label, n]) => label + ' (' + n + ')').join(', ')}</p>)}
        </div>}
        <p className="text-xs text-slate-500">Repository commits or source hashes pin inputs. Repository memory is disabled in accuracy experiments. All requested cases count in the denominator, including setup and model failures. No repository code is executed during localization.</p>
        {error && <p role="alert" className="text-rose-700 break-all">{error}</p>}
      </section>

      <section className="card space-y-4">
<div className="section-heading"><div><h2>Measured results</h2><p>Real observations from your saved experiment.</p></div><span className="label-chip">{result ? experiment.status : 'No experiment yet'}</span></div>
        {!result ? <p className="text-slate-500">No saved experiment. Run an experiment to collect results.</p> : <>
          <p className="text-sm">{experiment.status} · {result.total_bugs} cases · {result.successful_runs}/{result.total_runs} successful method runs</p>
          <p className="font-mono text-xs text-slate-500">{experiment.experiment_id} · {result.timestamp}</p>
          <EvaluationMetrics result={result} />
          <div className="text-sm text-slate-500 space-y-2">{result.interpretation.map((text: string) => <p key={text}>{text}</p>)}</div>
          <button className="btn-primary mr-3" onClick={() => download()}>Export full JSON</button>
          <button className="btn-primary" onClick={() => download(true)}>Export metrics CSV</button>
        </>}
      </section>

      <section className="card space-y-4" aria-label="Memory reuse evaluation">
        <div className="section-heading flex-wrap"><div><h2>Memory reuse observations</h2><p>Measured historical costs, separate from localization accuracy experiments.</p></div>
          <button className="btn-secondary" onClick={refreshMemory} disabled={memoryLoading}>{memoryLoading ? 'Loading...' : 'Refresh memory metrics'}</button></div>
        {memoryError && <p role="alert" className="text-sm text-rose-700">{memoryError}</p>}
        <MemoryEvaluation data={memoryData} />
      </section>

      {result && <section className="card space-y-3">
        <h2 className="font-semibold">Performance by bug characteristics</h2>
        {Object.entries(result.breakdowns).map(([dimension, groups]) => <details key={dimension}>
          <summary className="cursor-pointer">{dimension}</summary>
          {Object.entries(groups as object).map(([group, summaries]) => <div key={group} className="text-xs text-slate-500 p-2">
            <strong>{group}: </strong>{Object.entries(summaries as object).map(([method, s]: [string, any]) =>
              method + ' ' + metric(s.top1_accuracy, 'top1_accuracy') + ' (' + s.total_bugs + ')').join(' · ')}
          </div>)}
        </details>)}
      </section>}

      {result && <section className="card space-y-3">
        <h2 className="font-semibold">Observed failures</h2>
        {!result.failures.length && <p>No top-1 misses in this run.</p>}
        {result.failures.map((f: any, i: number) => <details key={i} className="border-b border-slate-200 pb-2">
          <summary className="cursor-pointer text-sm">{f.bug_id} · {f.approach} · {f.type}</summary>
          <div className="text-xs text-slate-500 space-y-2 mt-2">
            <p>{f.issue}</p><p>Expected: {f.expected_file} :: {f.expected_function}</p>
            <p>Predicted: {f.predictions.map((p: any) => p.file + ' :: ' + p.function).join(', ') || 'No valid predictions'}</p>
            <p>{f.error || 'The correct location did not rank first. Inspect retrieval evidence and the saved response before attributing a cause.'}</p>
            <p>Top-5 correct: {String(f.top5_correct)} · retrieval hit: {f.retrieval_hit == null ? 'N/A' : String(f.retrieval_hit)}</p>
          </div>
        </details>)}
      </section>}

      <section className="card space-y-3">
        <h2 className="font-semibold">Configuration and reproducibility</h2>
        <p className="text-xs text-slate-500">Saved run settings are shown when a result is loaded. Otherwise this shows the current server settings. The JSON export includes dataset content, source hashes, dependency versions, predictions, retrieval evidence, failures, and index build timings.</p>
<details className="evidence-disclosure"><summary>View configuration details</summary><pre className="text-xs overflow-auto max-h-96">{JSON.stringify(result?.configuration || configuration, null, 2)}</pre></details>
        {result && <pre className="text-xs overflow-auto">{JSON.stringify(result.repositories, null, 2)}</pre>}
        <p className="text-xs text-slate-500">Top-K measures candidate coverage; MRR measures the reciprocal rank of the correct function. Rejected predictions are a validation proxy, not a complete measure of hallucination. CPU and RSS cover this backend process only. Localization experiments do not measure generated-fix test pass rates. Synthetic cases, truncated context, name-based call graphs, approximate JS/TS parsing, model nondeterminism, and small sample sizes limit conclusions.</p>
      </section>
    </div>
  )
}
