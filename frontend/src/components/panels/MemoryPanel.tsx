import { Brain, ArrowUpRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { RepositoryMemory } from '../../types'

export default function MemoryPanel({ memory }: { memory?: RepositoryMemory }) {
  if (!memory?.matches) return null
  return (
    <section className="card space-y-4" aria-label="Repository memory">
      <div className="section-heading flex-wrap">
        <div><h2 className="flex items-center gap-2"><Brain size={18} />Repository memory</h2>
          <p>Previous investigations for this repository, checked against the current code.</p></div>
        <span className={'badge ' + (memory.reused ? 'badge-green' : 'badge-gray')}>
          {memory.reused ? 'Findings reused' : memory.enabled ? 'Fresh analysis' : 'Memory off'}
        </span>
      </div>
      {memory.note && <p className="text-sm text-slate-600">{memory.note}</p>}
      {memory.reused && <p className="text-xs text-slate-500">
        Localization, explanation, and fix generation were reused. Current-run token usage is recorded in the trace; old test outcomes are shown below as historical evidence.
      </p>}
      {!memory.matches.length && memory.enabled && <p className="text-sm text-slate-500">
        No related past investigation found. This analysis is saved for future comparisons when storage succeeds.
      </p>}
      {memory.matches.map(match => (
        <article key={match.analysis_id} className="rounded-xl border border-slate-200 p-4 space-y-3">
          <div className="flex flex-wrap justify-between gap-3 text-xs text-slate-500">
            <span>{match.timestamp ? new Date(match.timestamp).toLocaleString() : 'Earlier investigation'} · commit {match.commit_hash.slice(0, 8) || 'unavailable'}</span>
            <span className={'badge ' + (match.evidence === 'test_verified' ? 'badge-green' : 'badge-yellow')}>
              {match.evidence === 'test_verified' ? 'Previously test-verified' : 'Unconfirmed finding'}
            </span>
          </div>
          <p className="text-sm whitespace-pre-wrap break-words">{match.issue}</p>
          {!!match.reuse_reasons?.length && <div className="text-xs text-amber-700"><strong>Why fresh analysis was needed</strong><ul>{match.reuse_reasons.map(reason => <li key={reason}>{reason}</li>)}</ul></div>}
          {match.root_cause && <p className="text-xs text-slate-500 leading-relaxed break-words">Previous finding: {match.root_cause}</p>}
          <ul className="space-y-2">{match.locations.map(location => (
            <li key={location.file + '::' + location.function} className="flex flex-wrap items-center gap-2 text-xs">
              <code className="break-all text-slate-600">{location.file} :: {location.function}</code>
              <span className={'badge ' + (location.code_status === 'unchanged' ? 'badge-gray' : 'badge-yellow')}>
                {location.code_status === 'unchanged' ? 'Function unchanged'
                  : location.code_status === 'changed' ? 'Function changed — recheck needed'
                  : location.code_status === 'missing' ? 'Function no longer found' : 'Previous code fingerprint unavailable'}
              </span>
            </li>
          ))}</ul>
          <Link className="inline-flex items-center gap-1 text-xs text-brand-700 hover:underline" to={'/repository/' + match.analysis_id}>
            Open previous investigation <ArrowUpRight size={13} />
          </Link>
        </article>
      ))}
    </section>
  )
}
