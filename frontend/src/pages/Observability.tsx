import { useEffect, useState } from 'react'
import { Activity, ArrowUpRight, Boxes, Clock, Coins, Database, Loader2, RefreshCw, TriangleAlert, Workflow } from 'lucide-react'
import { Link } from 'react-router-dom'
import { getObservability } from '../api/client'

export default function ObservabilityPage() {
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  async function refresh() {
    setError(''); setLoading(true)
    try { setData(await getObservability()) }
    catch (e: any) { setError(e.message) }
    finally { setLoading(false) }
  }
  useEffect(() => { void refresh() }, [])
  const metrics = data ? [
    { label: 'Saved analyses', value: data.analyses, caption: 'Runs with measured traces', icon: Workflow },
    { label: 'Failed analyses', value: data.failed_analyses, caption: 'Investigations needing attention', icon: TriangleAlert },
    { label: 'Average duration', value: data.average_duration_ms == null ? 'N/A' : (data.average_duration_ms / 1000).toFixed(2) + ' s', caption: 'Across the saved runs in this view', icon: Clock },
    { label: 'LLM tokens', value: data.total_tokens.toLocaleString(), caption: 'Usage reported by the provider', icon: Coins },
    { label: 'Reused embeddings', value: data.reused_chunks.toLocaleString(), caption: 'Unchanged chunks from the cache', icon: Database },
    { label: 'New embeddings', value: data.embedded_chunks.toLocaleString(), caption: 'Chunks embedded for these runs', icon: Boxes },
  ] : []
  const maximumStage = Math.max(1, ...(data?.stages ?? []).map((stage: any) => stage.average_duration_ms))
  return (
    <div className="space-y-6">
      <div className="page-intro page-heading-row">
        <div><div className="page-eyebrow"><Activity size={12} /> Operational visibility</div><h1>Every run. <em>In perspective.</em></h1>
          <p>Understand where time goes, how models are used, and what your cache saves.</p></div>
        <button className="btn-secondary" onClick={refresh} disabled={loading}><RefreshCw size={14} className={loading ? 'animate-spin' : ''} />Refresh data</button>
      </div>
      {error && <div role="alert" className="card border-rose-200 text-rose-700">{error}</div>}
      {!data && loading && <div className="card empty-state" role="status"><Loader2 className="animate-spin" size={28} /><p>Loading measured traces...</p></div>}
      {data && <>
        <div className="metric-grid">{metrics.map(({ label, value, caption, icon: Icon }) =>
          <div className="metric-card" key={label}><p className="metric-label"><Icon size={14} />{label}</p><p className="metric-value">{value}</p><p className="metric-caption">{caption}</p></div>)}</div>
        {!data.analyses && <section className="card empty-state"><Activity size={30} /><h2>Your next run tells a story.</h2><p>Start a repository analysis to collect stage timings, model usage, and embedding cache statistics.</p><Link className="btn-secondary" to="/">Start an analysis <ArrowUpRight size={14} /></Link></section>}
        {data.stages?.length > 0 && <section className="card !p-0 overflow-hidden">
          <div className="section-heading px-6 pt-6"><div><h2>Where the time goes</h2><p>Average duration for each recorded stage</p></div><span className="label-chip">Measured traces</span></div>
          <div className="overflow-x-auto"><table className="w-full text-xs">
            <thead><tr><th className="text-left">Stage</th><th className="text-left">Relative duration</th><th>Runs</th><th>Non-success</th><th className="text-right">Mean time</th></tr></thead>
            <tbody>{data.stages.map((stage: any) => <tr key={stage.stage}><td className="font-medium text-slate-600 capitalize">{stage.stage.replace(/_/g, ' ')}</td>
              <td className="min-w-[150px]"><div className="h-1.5 rounded-full bg-slate-100 my-1.5"><div className="h-full rounded-full bg-brand-400" style={{ width: (stage.average_duration_ms / maximumStage * 100) + '%' }} /></div></td>
              <td className="text-center text-slate-500">{stage.runs}</td><td className="text-center text-slate-500">{stage.errors}</td>
              <td className="text-right font-mono text-slate-600">{(stage.average_duration_ms / 1000).toFixed(3)} s</td></tr>)}</tbody>
          </table></div>
        </section>}
        {data.recent?.length > 0 && <section className="card !p-0 overflow-hidden">
          <div className="section-heading px-6 pt-6"><div><h2>Recent activity</h2><p>Open a run to inspect its complete trace and evidence</p></div></div>
          <div className="overflow-x-auto"><table className="w-full text-xs">
            <thead><tr><th className="text-left">Repository</th><th>Status</th><th>Duration</th><th>Tokens</th><th>Reused / new</th><th><span className="sr-only">Open run</span></th></tr></thead>
            <tbody>{data.recent.map((run: any) => <tr key={run.analysis_id}><td><Link className="history-repo-link" to={'/repository/' + run.analysis_id}>{run.repo_url.replace('https://github.com/', '')}</Link></td>
              <td className="text-center"><span className={'badge ' + (run.status === 'failed' ? 'badge-red' : run.status === 'partial' ? 'badge-yellow' : 'badge-green')}>{run.status}</span></td>
              <td className="text-center font-mono text-slate-500">{(run.duration_ms / 1000).toFixed(2)} s</td><td className="text-center text-slate-500">{run.tokens}</td><td className="text-center text-slate-500">{run.reused_chunks} / {run.embedded_chunks}</td>
              <td><Link className="icon-button" to={'/repository/' + run.analysis_id} aria-label={'Open trace for ' + run.repo_url}><ArrowUpRight size={14} /></Link></td></tr>)}</tbody>
          </table></div>
        </section>}
        <p className="text-[11px] text-slate-500">{data.scope}</p>
      </>}
    </div>
  )
}
