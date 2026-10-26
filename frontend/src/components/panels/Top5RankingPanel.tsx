import { Trophy } from 'lucide-react'
import type { AnalysisResult, PredictedLocation } from '../../types'
import clsx from 'clsx'

const RANK_COLORS = ['text-amber-700', 'text-slate-700', 'text-orange-700', 'text-slate-500', 'text-slate-500']
const RANK_BG    = [
  'bg-amber-50/20 border-amber-200/40',
  'bg-slate-50/40 border-slate-200/40',
  'bg-orange-50/10 border-orange-200/30',
  'bg-slate-50/30 border-slate-200',
  'bg-slate-50/20 border-slate-200',
]

const STRENGTH_COLOR: Record<string, string> = {
  High:         'text-emerald-700 bg-emerald-50/30 border-emerald-200',
  Medium:       'text-amber-700 bg-amber-50/30 border-amber-200',
  Low:          'text-orange-700 bg-orange-50/30 border-orange-200',
  Insufficient: 'text-slate-500 bg-slate-50/30 border-slate-200',
}

function RankCard({ pred, rank }: { pred: PredictedLocation; rank: number }) {
  if (!pred) return null
  const fileParts = (pred.file ?? '').replace(/\\/g, '/').split('/')
  const fname = fileParts[fileParts.length - 1] || pred.file || '?'
  return (
    <div className={clsx('border rounded-lg p-3 flex items-start gap-3', RANK_BG[rank - 1] ?? RANK_BG[4])}>
      <div className={clsx('text-2xl font-bold shrink-0', RANK_COLORS[rank - 1] ?? RANK_COLORS[4])}>
        #{rank}
      </div>
      <div className="flex-1 min-w-0">
        <div className="font-mono text-sm text-blue-700 truncate" title={pred.file ?? ''}>{fname}</div>
        <div className="font-mono text-sm text-amber-700">{pred.function ?? ''}()</div>
        {pred.class_name && (
          <div className="text-xs text-slate-500">Class: {pred.class_name}</div>
        )}
        <div className="text-xs text-slate-500 mt-0.5">
          Lines {pred.line_start ?? '?'}–{pred.line_end ?? '?'}
        </div>
        <p className="text-xs text-slate-500 mt-1 leading-relaxed line-clamp-2">{pred.reason ?? ''}</p>
      </div>
      <div className="shrink-0">
        <span className={clsx(
          'text-xs px-2 py-0.5 rounded border',
          STRENGTH_COLOR[pred.evidence_strength] ?? STRENGTH_COLOR.Insufficient
        )}>
          {pred.evidence_strength}
        </span>
      </div>
    </div>
  )
}

interface Props { result: AnalysisResult }

export default function Top5RankingPanel({ result }: Props) {
  // Use primary predictions (already filtered to source files)
  const primary = result.primary_predictions?.filter(p => !p.is_test_file) ?? []

  if (!primary.length) return null

  return (
    <div className="card">
      <div className="card-header mb-4">
        <Trophy size={14} className="text-amber-700" />
        Final Localization Ranking
        <span className="ml-2 text-xs text-slate-500">
          Source: consensus across available approaches — production files only
        </span>
      </div>

      <div className="space-y-2">
        {primary.slice(0, 5).map((pred, i) => (
          <RankCard key={pred.file + pred.function + i} pred={pred} rank={i + 1} />
        ))}
      </div>

      {primary.length > 5 && (
        <p className="text-xs text-slate-500 mt-2 text-center">
          +{primary.length - 5} additional candidates
        </p>
      )}
    </div>
  )
}
