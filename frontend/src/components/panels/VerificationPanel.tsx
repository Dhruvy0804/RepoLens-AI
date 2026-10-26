import { CheckCircle2, XCircle, AlertCircle } from 'lucide-react'
import type { VerificationResult } from '../../types'
import clsx from 'clsx'

interface Props { verification: VerificationResult }

export default function VerificationPanel({ verification: v }: Props) {
  const statusColor = {
    VERIFIED:               'text-emerald-700 border-emerald-200/50',
    PARTIALLY_VERIFIED:     'text-amber-700 border-amber-200/50',
    NOT_VERIFIED:           'text-rose-700 border-rose-200/50',
    VERIFICATION_UNAVAILABLE:'text-slate-500 border-slate-200',
  }[v.status] ?? 'text-slate-500'

  return (
    <div className={clsx('card border', statusColor)}>
      <div className="card-header mb-3">
        {v.status === 'VERIFIED' ? <CheckCircle2 size={14} className="text-emerald-700" />
          : v.status === 'NOT_VERIFIED' ? <XCircle size={14} className="text-rose-700" />
          : <AlertCircle size={14} className="text-amber-700" />}
        Verification
        <span className={clsx('ml-2 text-xs font-semibold', statusColor.split(' ')[0])}>{v.status}</span>
        {v.docker_used && <span className="ml-2 text-xs text-slate-500">Docker sandbox</span>}
      </div>
      <div className="grid grid-cols-2 gap-3 text-xs">
        <div>
          <div className="text-slate-500 mb-1">Before fix</div>
          <div className="text-emerald-700">✓ {v.passed_before} passed</div>
          {v.failed_before > 0 && <div className="text-rose-700">✗ {v.failed_before} failed</div>}
        </div>
        <div>
          <div className="text-slate-500 mb-1">After fix</div>
          <div className="text-emerald-700">✓ {v.passed_after} passed</div>
          {v.failed_after > 0 && <div className="text-rose-700">✗ {v.failed_after} failed</div>}
        </div>
      </div>
      {v.notes && <p className="text-xs text-slate-500 mt-2">{v.notes}</p>}
    </div>
  )
}
