import { useState, type FormEvent } from 'react'
import { Download, GitPullRequest, Loader2 } from 'lucide-react'
import { reviewPullRequest, type PRReview } from '../api/client'

export function ReviewResults({ review }: { review: PRReview }) {
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(review, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url; link.download = 'pr-review-' + review.head_commit.slice(0, 12) + '.json'; link.click()
    URL.revokeObjectURL(url)
  }
  return <section className="space-y-4" aria-label="Pull request review results">
    <div className="card space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">{review.title || 'Review results'}</h2>
        <button type="button" className="btn-secondary" onClick={download}><Download size={16} />Download report</button>
      </div>
      <span className={'badge ' + (review.recommendation === 'changes_requested' ? 'badge-red' : 'badge-amber')}>
        {review.recommendation === 'changes_requested' ? 'Changes recommended' : 'Human review required'}
      </span>
      <p className="whitespace-pre-wrap text-sm">{review.summary}</p>
      <dl className="grid gap-3 text-xs sm:grid-cols-2">
        <div><dt className="text-slate-500">Reviewed commit</dt><dd className="font-mono break-all">{review.head_commit}</dd></div>
        <div><dt className="text-slate-500">Comparison ancestor</dt><dd className="font-mono break-all">{review.merge_base}</dd></div>
        <div><dt className="text-slate-500">Review coverage</dt><dd>{review.reviewed_files.length} of {review.changed_files.length} changed files have visible text hunks · {review.diff_truncated ? 'Partial diff' : 'Diff within context limit'}</dd></div>
        <div><dt className="text-slate-500">Tests</dt><dd>Not run</dd></div>
      </dl>
      <p role="note" className="text-xs text-slate-500">{review.limitations}</p>
      {review.diff_truncated && <p className="text-sm text-amber-700">Only part of this PR fit in the review context. Inspect the remaining changes manually.</p>}
      {review.rejected_findings > 0 && <p className="text-xs text-amber-700">{review.rejected_findings} model findings were discarded because their locations were outside the reviewed diff.</p>}
      <details className="text-xs"><summary className="cursor-pointer">Changed files</summary><ul className="mt-2 space-y-1">{review.changed_files.map(file => <li key={file} className="font-mono break-all">{file}</li>)}</ul></details>
    </div>
    {review.findings.length === 0 && <div className="card"><p>No actionable findings were returned. Human review and CI checks are still required.</p></div>}
    {review.findings.map((finding, index) => <article className="card space-y-3" key={index}>
      <div className="flex flex-wrap items-center gap-3"><span className={'badge ' + (finding.severity === 'high' ? 'badge-red' : 'badge-amber')}>{finding.severity}</span><h3 className="font-semibold">{finding.title}</h3></div>
      <p className="text-xs font-mono break-all">{finding.file}:{finding.line}</p>
      <p className="text-sm whitespace-pre-wrap">{finding.explanation}</p>
      <div className="rounded-lg bg-slate-50 p-4"><h4 className="text-xs font-semibold mb-2">Suggested fix</h4><p className="text-sm whitespace-pre-wrap">{finding.suggested_fix}</p></div>
    </article>)}
  </section>
}

export default function PRReviewPage() {
  const [url, setUrl] = useState('')
  const [focus, setFocus] = useState('')
  const [review, setReview] = useState<PRReview | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  async function submit(event: FormEvent) {
    event.preventDefault()
    setLoading(true); setError(''); setReview(null)
    try { setReview(await reviewPullRequest(url.trim(), focus.trim())) }
    catch (e: any) { setError(e.response?.data?.detail && typeof e.response.data.detail === 'string' ? e.response.data.detail : e.message || 'Review failed.') }
    finally { setLoading(false) }
  }
  return <div className="space-y-6">
    <div className="page-intro"><div className="page-eyebrow"><GitPullRequest size={12} /> Change-aware investigation</div>
      <h1>A second look. <em>Before you merge.</em></h1><p>Review a GitHub pull request for potential bugs, regressions, and security problems.</p></div>
    <form className="card space-y-4" onSubmit={submit}>
      <div><label htmlFor="pr-review-url" className="block text-sm font-medium mb-2">GitHub pull request URL</label>
        <input id="pr-review-url" type="url" required maxLength={1000} className="input-field w-full" placeholder="https://github.com/owner/repository/pull/123" value={url} onChange={e => setUrl(e.target.value)} disabled={loading} /></div>
      <div><label htmlFor="pr-review-focus" className="block text-sm font-medium mb-2">Review focus (optional)</label>
        <textarea id="pr-review-focus" maxLength={5000} rows={3} className="input-field w-full" placeholder="For example: check error handling and backwards compatibility." value={focus} onChange={e => setFocus(e.target.value)} disabled={loading} /></div>
      <p className="text-xs text-slate-500">Paste only the PR URL; no bug report is required. Private repositories require configured GitHub API and Git credentials. Reviews run on a fixed commit snapshot.</p>
      <button type="submit" className="btn-primary" disabled={loading}>{loading ? <Loader2 size={16} className="animate-spin" /> : <GitPullRequest size={16} />}{loading ? 'Reviewing pull request...' : 'Review pull request'}</button>
    </form>
    {loading && <p role="status" className="text-sm text-slate-500">Fetching the PR and its history, then reviewing the diff. Large repositories and local models can take several minutes.</p>}
    {error && <div role="alert" className="card border-rose-200 text-rose-700">{error}</div>}
    {review && <ReviewResults review={review} />}
  </div>
}
