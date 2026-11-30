import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, ArrowUpRight, Clock, Github, History, Loader2, RefreshCw, AlertCircle, Trash2 } from 'lucide-react'
import { listHistory, clearHistory } from '../api/client'
import type { HistoryItem } from '../types'
import VerificationBadge from '../components/VerificationBadge'

export default function HistoryPage() {
  const [items, setItems] = useState<HistoryItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [clearing, setClearing] = useState(false)
  const [actionMessage, setActionMessage] = useState<{ error: boolean; text: string } | null>(null)
  async function handleClearHistory() {
    if (!window.confirm('Clear all saved analyses and their bug memory, including entries not shown in this view? This cannot be undone. Evaluation experiments will be kept.')) return
    setClearing(true); setActionMessage(null)
    try {
      const result = await clearHistory()
      setItems([])
      setActionMessage({ error: false, text: 'Cleared ' + result.deleted_analyses + ' saved analyses and their bug memory.' })
    } catch (e: any) {
      setActionMessage({ error: true, text: e.response?.data?.detail || e.message || 'History could not be cleared. Please try again.' })
    } finally { setClearing(false) }
  }
  async function loadHistory() {
    setLoading(true); setError(null); setActionMessage(null)
    try { setItems(await listHistory()) }
    catch (e: any) { setError(e.message) }
    finally { setLoading(false) }
  }
  useEffect(() => { void loadHistory() }, [])
  return (
    <div className="space-y-6">
      <div className="page-intro page-heading-row">
        <div><div className="page-eyebrow"><History size={12} /> Investigation archive</div>
          <h1>Pick up where <em>you left off.</em></h1>
          <p>Revisit repository analyses, inspect the evidence, and review proposed fixes.</p>
        </div>
        <Link to="/" className="btn-primary">New analysis <ArrowRight size={15} /></Link>
      </div>
      <section className="card !p-0 overflow-hidden" aria-label="Saved analyses">
        <div className="section-heading px-6 pt-6 flex-wrap">
          <div><h2>Analysis history</h2><p>{loading ? 'Loading saved investigations...' : items.length + ' saved investigations in this view'}</p></div>
          <div className="flex items-center gap-2">
            <button className="btn-secondary !text-rose-700" onClick={handleClearHistory}
              disabled={loading || clearing || !items.length}>
              {clearing ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
              {clearing ? 'Clearing...' : 'Clear history'}
            </button>
            <button className="icon-button" onClick={loadHistory} disabled={loading || clearing} aria-label="Refresh analysis history">
              <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
            </button>
          </div>
        </div>
        {actionMessage && <p role={actionMessage.error ? 'alert' : 'status'}
          className={'mx-6 mb-5 rounded-lg border p-3 text-sm ' + (actionMessage.error
            ? 'border-rose-200 bg-rose-50 text-rose-700' : 'border-emerald-200 bg-emerald-50 text-emerald-700')}>
          {actionMessage.text}
        </p>}
        {loading && <div className="empty-state" role="status"><Loader2 className="animate-spin" size={27} /><p>Loading your investigations...</p></div>}
        {error && <div className="empty-state" role="alert"><AlertCircle size={28} /><h2>Couldn't load your history</h2><p>{error}</p><button onClick={loadHistory} className="btn-secondary">Try again</button></div>}
        {!loading && !error && !items.length && <div className="empty-state"><Clock size={30} /><h2>Your first investigation starts here.</h2><p>Completed analyses will appear here with their evidence, proposed fixes, and verification results.</p><Link to="/" className="btn-secondary">Start an analysis <ArrowRight size={14} /></Link></div>}
        {!loading && !error && items.length > 0 && <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr><th className="text-left">Repository</th><th className="text-left">Bug report</th><th className="text-left">Top candidate</th><th className="text-left">Verification</th><th className="text-left">Created</th><th><span className="sr-only">Open analysis</span></th></tr></thead>
            <tbody>{items.map(item => <tr key={item.id} className="border-t border-slate-100">
              <td><Link className="history-repo-link" to={'/repository/' + item.id}><Github size={15} />{item.repo_url.replace('https://github.com/', '')}</Link>
                {item.status === 'partial' && <span className="badge badge-yellow mt-2">Partially completed</span>}
                <p className="font-mono text-[10px] text-slate-500 mt-2">{item.commit_hash?.slice(0, 8) || 'No commit recorded'}</p></td>
              <td className="min-w-[180px] max-w-xs"><p className="text-xs text-slate-500 line-clamp-2 leading-relaxed">{item.issue_description}</p></td>
              <td><p className="font-mono text-[11px] text-slate-600 max-w-xs break-words">{item.top_prediction || 'No candidate recorded'}</p></td>
              <td>{item.verification_status && item.verification_status !== 'N/A'
                ? <VerificationBadge status={item.verification_status} /> : <span className="label-chip">Not available</span>}</td>
              <td className="text-xs text-slate-500 whitespace-nowrap">{item.timestamp ? new Date(item.timestamp).toLocaleDateString(undefined, { day: '2-digit', month: 'short', year: 'numeric' }) : 'Not recorded'}</td>
              <td><Link className="icon-button" to={'/repository/' + item.id} aria-label={'Open analysis for ' + item.repo_url}><ArrowUpRight size={15} /></Link></td>
            </tr>)}</tbody>
          </table>
        </div>}
      </section>
    </div>
  )
}
