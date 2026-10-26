import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { getAnalysis } from '../api/client'
import type { AnalysisResult } from '../types'
import { Loader2, AlertCircle, ArrowLeft } from 'lucide-react'
import Dashboard from '../components/Dashboard'

export default function RepositoryDetailsPage() {
  const { analysisId } = useParams<{ analysisId: string }>()
  const [result, setResult] = useState<AnalysisResult | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!analysisId) return
    setLoading(true)
    setError(null)
    setResult(null)
    getAnalysis(analysisId)
      .then(setResult)
      .catch(e => setError(e?.response?.data?.detail || e.message))
      .finally(() => setLoading(false))
  }, [analysisId])

  return (
    <div className="space-y-5">
      <div className="page-intro">
        <Link to="/history" className="inline-flex items-center gap-2 text-xs text-brand-700 hover:underline mb-6"><ArrowLeft size={14} /> Back to history</Link>
        <div className="page-eyebrow">Saved investigation</div>
        <h1>The evidence, <em>in one place.</em></h1>
        <p>Explore the ranked locations, retrieval evidence, proposed fix, and verification for this repository snapshot.</p>
      </div>

      {loading && (
        <div className="card flex items-center gap-3 justify-center py-10">
          <Loader2 size={20} className="animate-spin text-brand-500" />
          <span role="status" className="text-slate-500">Loading analysis...</span>
        </div>
      )}

      {error && (
        <div className="card border-rose-200/50 flex items-start gap-3">
          <AlertCircle size={16} className="text-rose-700 mt-0.5" />
          <span className="text-rose-700 text-sm">{error}</span>
        </div>
      )}

      {result && !loading && <Dashboard result={result} />}
    </div>
  )
}
