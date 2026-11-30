import { Github, FileText, GitCommitHorizontal, Languages, Clock3 } from 'lucide-react'
import type { AnalysisResult } from '../../types'
import VerificationBadge from '../VerificationBadge'

interface Props { result: AnalysisResult }

export default function IssueSummaryCard({ result }: Props) {
  const repoName = result.repo_url.replace('https://github.com/', '').replace(/\.git$/, '')
  const statusClass = result.status === 'completed' ? 'badge-green' : result.status === 'failed' ? 'badge-red' : 'badge-yellow'
  return (
    <section className="card">
      <div className="section-heading flex-wrap">
        <div className="flex items-center gap-3 min-w-0">
          <span className="section-heading-icon shrink-0"><Github size={19} /></span>
          <div className="min-w-0"><p className="!mt-0 mb-1">Repository investigation</p>
            <a href={result.repo_url} target="_blank" rel="noopener noreferrer" className="font-semibold text-brand-700 break-all hover:underline">{repoName}</a>
          </div>
        </div>
        <span className={'badge capitalize ' + statusClass}>{result.status === 'partial' ? 'Partially completed' : result.status}</span>
      </div>
      <div className="flex flex-wrap gap-x-6 gap-y-3 text-xs text-slate-500 pb-5">
        <span className="inline-flex items-center gap-2"><GitCommitHorizontal size={15} /><span className="font-mono">{result.commit_hash?.slice(0, 8) || 'Commit unavailable'}</span></span>
        <span className="inline-flex items-center gap-2 capitalize"><Languages size={15} />{result.detected_language || 'Language unavailable'}</span>
        {result.timestamp && <span className="inline-flex items-center gap-2"><Clock3 size={15} />{new Date(result.timestamp).toLocaleString()}</span>}
      </div>
      <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
        <h3 className="flex items-center gap-2 text-xs font-semibold text-slate-600 mb-2"><FileText size={14} />Reported issue</h3>
        <p className="text-sm leading-relaxed whitespace-pre-wrap break-words">{result.issue_description}</p>
      </div>
      <div className="flex flex-wrap items-center gap-3 pt-5 text-xs text-slate-500">
        <span>Fix verification</span>
        {result.verification ? <VerificationBadge status={result.verification.status} /> : <span className="badge badge-gray">Not run</span>}
        {result.telemetry && <span className="sm:ml-auto">{(result.telemetry.duration_ms / 1000).toFixed(1)}s elapsed · {result.telemetry.total_llm_tokens.toLocaleString()} LLM tokens</span>}
      </div>
      {result.error && <p role="alert" className="text-sm text-rose-700 mt-4 break-words">{result.error}</p>}
    </section>
  )
}
