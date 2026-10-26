import type { AnalysisResult } from '../../types'

function download(name: string, body: string, type: string) {

  const url = URL.createObjectURL(new Blob([body], { type }))

  const link = document.createElement('a')

  link.href = url; link.download = name; link.click()

  URL.revokeObjectURL(url)

}

export default function DevOpsPanel({ result }: { result: AnalysisResult }) {

  const trace = result.telemetry

  const revision = result.revision

  const evidence = result.failure_evidence

  const test = result.regression_test

  return (

    <section className="card space-y-4">

      <div className="flex items-center justify-between gap-3">

        <h2 className="font-semibold">AI DevOps evidence</h2>

        <button className="btn-primary text-xs" onClick={() => download(

          'analysis-' + result.analysis_id + '.json', JSON.stringify(result, null, 2), 'application/json',

        )}>Export analysis JSON</button>

      </div>

      {revision?.head_commit && <div className="text-xs text-slate-500 space-y-2">

        <p className="break-all">Head: {revision.head_commit}{revision.base_commit && ' · Base: ' + revision.base_commit}</p>

        {revision.pr_number && <p>PR #{revision.pr_number}: {revision.pr_title}</p>}

        {!!revision.changed_files?.length && <>

          <p>{revision.changed_files.length} changed files · {revision.changed_functions?.length ?? 0} functions in changed files · {revision.affected_callers?.length ?? 0} possible callers</p>

          <details><summary className="cursor-pointer">Changed files and potential impact</summary>

            <pre className="overflow-auto max-h-64 mt-2">{JSON.stringify({

              files: revision.changed_files, functions: revision.changed_functions, callers: revision.affected_callers,

            }, null, 2)}</pre>

          </details>

        </>}

        {revision.note && <p>{revision.note}</p>}

        {revision.diff && <details><summary className="cursor-pointer">Revision diff {revision.diff_truncated ? '(truncated)' : ''}</summary>

          <pre className="overflow-auto max-h-80 mt-2">{revision.diff}</pre>

        </details>}

      </div>}

      {evidence?.logs && <details className="text-xs text-slate-500">

        <summary className="cursor-pointer">Failure evidence · {evidence.matched_frames.length} matched stack frames {evidence.truncated ? '· truncated' : ''}</summary>

        <pre className="overflow-auto max-h-64 mt-2">{evidence.logs}</pre>

        {evidence.matched_frames.map((frame, i) => <p key={i}>{frame.file}:{frame.line} :: {frame.function}</p>)}

      </details>}

      {test && <div className="space-y-2">

        <h3 className="text-sm">Generated regression test · {test.status}</h3>

        {test.error && <p className="text-xs text-rose-700">{test.error}</p>}

        {test.explanation && <p className="text-xs text-slate-500">{test.explanation}</p>}

        {test.code && <>

          <pre className="text-xs bg-white p-3 rounded overflow-auto max-h-80">{test.code}</pre>

          <button className="btn-primary text-xs" onClick={() => download(test.file, test.code, 'text/plain')}>Download test</button>

          <p className="text-xs text-slate-500">Generated code is a proposal. Execution results appear only after sandbox verification.</p>

        </>}

      </div>}

      {trace && trace.stages?.length > 0 && <>

        <div className="text-sm text-slate-700">

          Total: {(trace.duration_ms / 1000).toFixed(2)} s · LLM tokens: {trace.total_llm_tokens ?? 'N/A'} ·

          Embeddings reused: {trace.index_cache?.reused_chunks ?? 0} · New: {trace.index_cache?.embedded_chunks ?? 0}

        </div>

        <div className="overflow-auto">

          <table className="w-full text-xs">

            <thead><tr className="text-left text-slate-500"><th className="p-2">Stage</th><th>Status</th><th>Duration</th><th>CPU</th><th>RSS peak</th></tr></thead>

            <tbody>{trace.stages.map((stage, i) => <tr key={i} className="border-t border-slate-200">

              <td className="p-2">{stage.stage}</td><td title={stage.error}>{stage.status}</td>

              <td>{(stage.duration_ms / 1000).toFixed(3)} s</td>

              <td>{stage.resources?.cpu_avg_percent == null ? 'N/A' : stage.resources.cpu_avg_percent + '%'}</td>

              <td>{stage.resources?.memory_rss_mb_peak == null ? 'N/A' : stage.resources.memory_rss_mb_peak + ' MB'}</td>

            </tr>)}</tbody>

          </table>

        </div>

        <p className="text-xs text-slate-500">{trace.resource_scope}</p>

        {trace.index_cache?.note && <p className="text-xs text-amber-400">{trace.index_cache.note}</p>}

      </>}

      {!!result.verification?.outputs && <details className="text-xs text-slate-500">

        <summary className="cursor-pointer">Sandbox commands and outputs</summary>

        <p className="mt-2">Reproduced before patch: {String(result.verification.regression_reproduced ?? 'N/A')} ·

          Fixed after patch: {String(result.verification.regression_fixed ?? 'N/A')} ·

          New regressions: {String(result.verification.regressions_detected ?? 'N/A')}</p>

        {Object.entries(result.verification.outputs).map(([stage, output]) => <div key={stage} className="mt-3">

          <p>{stage} · exit {result.verification?.exit_codes?.[stage]} · {result.verification?.commands?.[stage]}</p>

          <pre className="overflow-auto max-h-64 mt-1">{output}</pre>

        </div>)}

      </details>}

    </section>

  )

}

