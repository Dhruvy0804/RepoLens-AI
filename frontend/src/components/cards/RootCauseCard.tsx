import type { AnalysisResult } from '../../types'
import { Target, ArrowRight } from 'lucide-react'

interface Props { result: AnalysisResult }

export default function RootCauseCard({ result }: Props) {
  const rc = result.bug_explanation?.root_cause
  const affected = result.bug_explanation?.affected_components ?? []

  if (!rc) return null

  return (
    <div className="card">
      <div className="card-header"><Target size={14} />Root Cause Analysis</div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {/* Root cause */}
        <div>
          <div className="text-xs text-slate-500 uppercase tracking-wider mb-2">Root Cause</div>
          <div className="bg-rose-50/30 border border-rose-200/40 rounded-lg p-3 space-y-1.5">
            <div className="font-mono text-sm text-blue-700">{rc.file}</div>
            <div className="font-mono text-sm text-amber-700">{rc.function}()</div>
            <div className="text-xs text-slate-500">Lines {rc.line_start}–{rc.line_end}</div>
            <p className="text-xs text-slate-700 leading-relaxed pt-1">{rc.explanation}</p>
          </div>
        </div>

        {/* Affected components */}
        <div>
          <div className="text-xs text-slate-500 uppercase tracking-wider mb-2">
            Affected Components
          </div>
          {affected.length === 0 ? (
            <p className="text-slate-500 text-sm">None identified.</p>
          ) : (
            <div className="space-y-2">
              {affected.map((ac, i) => (
                <div
                  key={i}
                  className="bg-amber-50/20 border border-amber-200/30 rounded-lg p-3 space-y-1"
                >
                  <div className="flex items-center gap-1.5">
                    <ArrowRight size={12} className="text-yellow-600" />
                    <span className="font-mono text-xs text-blue-700">{ac.file}</span>
                    <span className="font-mono text-xs text-amber-700">{ac.function}()</span>
                  </div>
                  <p className="text-xs text-slate-500 pl-4">{ac.how_affected}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
