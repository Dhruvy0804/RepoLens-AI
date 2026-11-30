import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'

const server = await createServer({ server: { middlewareMode: true }, appType: 'custom', logLevel: 'error' })
const originalError = console.error
console.error = (...args) => {
  if (String(args[0]).includes('useLayoutEffect does nothing on the server')) return
  originalError(...args)
}
try {
  const { default: App } = await server.ssrLoadModule('/src/App.tsx')
  const renderRoute = path => renderToStaticMarkup(h(MemoryRouter, { initialEntries: [path] }, h(App)))
  for (const [path, heading] of [
    ['/', 'A clearer path to'], ['/history', 'Pick up where'],
    ['/observability', 'Every run.'], ['/evaluation', 'Measure the'],
    ['/pr-review', 'Before you merge.'],
    ['/repository/test-run', 'The evidence,'], ['/missing', 'Page not found'],
  ]) {
    const html = renderRoute(path)
    assert.ok(html.includes(heading), path + ' renders its page')
    for (const link of ['/pr-review', '/history', '/observability', '/evaluation']) assert.ok(html.includes('href="' + link + '"'))
    assert.ok(html.includes('aria-controls="workspace-navigation"'))
    assert.ok(html.includes('Skip to content'))
  }
  const history = renderRoute('/history')
  const prForm = renderRoute('/pr-review')
  assert.ok(prForm.includes('for="pr-review-url"') && prForm.includes('id="pr-review-url"'))
  assert.ok(prForm.includes('Review pull request'))
  const { ReviewResults } = await server.ssrLoadModule('/src/pages/PRReview.tsx')
  const prResult = renderToStaticMarkup(h(ReviewResults, { review: {
    title: 'Example PR', head_commit: 'a'.repeat(40), merge_base: 'b'.repeat(40), summary: 'Partial review',
    recommendation: 'needs_human_review', reviewed_files: ['a.py'], changed_files: ['a.py', 'b.py'],
    findings: [], diff_truncated: true, rejected_findings: 1, limitations: 'Test evidence unavailable.',
  } }))
  for (const text of ['Human review required', 'Not run', 'Partial diff', 'remaining changes manually', 'No actionable findings', 'Download report']) assert.ok(prResult.includes(text))
  assert.match(history, /<button[^>]*disabled=""[^>]*>[\s\S]*?Clear history<\/button>/)
  const form = renderRoute('/')
  for (const id of ['repository-url', 'issue-description', 'failure-logs', 'docker-image']) {
    assert.ok(form.includes('id="' + id + '"'), id + ' remains available')
    assert.ok(form.includes('for="' + id + '"'), id + ' has a label')
  }
  assert.match(form, /id="repository-url"[^>]*required/)
  assert.match(form, /id="issue-description"[^>]*required/)
  assert.ok(form.includes('Code version &amp; fix testing') && form.includes('Runtime evidence'))
  assert.ok(form.includes('Use past bug memory'))
  const { default: MemoryPanel } = await server.ssrLoadModule('/src/components/panels/MemoryPanel.tsx')
  const renderMemory = memory => renderToStaticMarkup(h(MemoryRouter, {}, h(MemoryPanel, { memory })))
  assert.equal(renderMemory(undefined), '')
  assert.equal(renderMemory({}), '')
  assert.ok(renderMemory({ enabled: true, reused: false, matches: [] }).includes('No related past investigation'))
  const memoryHtml = renderMemory({ enabled: true, reused: true, matches: [{
    analysis_id: 'previous', timestamp: '2026-01-01T00:00:00Z', commit_hash: '123456789',
    issue: 'Earlier discount bug', root_cause: 'Incorrect arithmetic', verification_status: 'VERIFIED',
    evidence: 'test_verified', similarity: .8,
    locations: [{ file: 'cart.py', function: 'total', code_status: 'changed' }],
  }] })
  assert.ok(memoryHtml.includes('Findings reused'))
  assert.ok(memoryHtml.includes('Previously test-verified'))
  assert.ok(memoryHtml.includes('Function changed'))
  assert.ok(memoryHtml.includes('href="/repository/previous"'))
  const { EvaluationMetrics, MemoryEvaluation, metric } = await server.ssrLoadModule('/src/pages/Evaluation.tsx')
  assert.equal(metric(undefined, 'success_rate'), 'N/A')
  assert.equal(metric([.2065, 1], 'top1_ci95'), '20.6% – 100.0%')
  assert.equal(metric(0, 'avg_tokens'), '0')
  const evaluation = renderToStaticMarkup(h(EvaluationMetrics, { result: {
    configuration: { metrics_version: '2.0' },
    summaries: [{ approach: 'rag_llm', top1_accuracy: .5, top1_ci95: [.0945, .9055],
                  status_counts: { SUCCESS: 1, TIMEOUT: 1 }, warnings: [] }],
    comparison: { paired: [{ baseline: 'llm_only', candidate: 'rag_llm', paired_cases: 2,
      wins: 1, losses: 0, both_correct: 1, both_wrong: 0, top1_difference_pp: 50, mrr_difference: .5 }] },
  } }))
  assert.ok(evaluation.includes('Baseline comparison against LLM Only'))
  assert.ok(evaluation.includes('TIMEOUT (1)'))
  assert.ok(evaluation.includes('P95 localization latency'))
  assert.ok(evaluation.includes('N/A'))
  assert.ok(evaluation.includes('50.0%'))
  assert.equal((evaluation.match(/scope="row"/g) ?? []).length, 6)
  for (const removed of ['Candidate precision', 'Candidate F1', 'Backend CPU (%)', 'File-level Top-1', 'Median localization latency', '95% confidence interval']) {
    assert.ok(!evaluation.includes(removed), removed + ' is omitted from the compact table')
  }
  const noMemoryPairs = renderToStaticMarkup(h(MemoryEvaluation, { data: {
    memory_enabled_runs: 0, reused_runs: 0, matched_pairs: 0, history_limit: 200,
    reuse_rate: null, localization_tokens: { pairs: 0, reduction_percent: null },
    end_to_end_latency: { pairs: 0, reduction_percent: null }, note: 'Observational only',
  } }))
  assert.ok(noMemoryPairs.includes('N/A'))
  assert.ok(noMemoryPairs.includes('Observational only'))
  const { deriveStepStates } = await server.ssrLoadModule('/src/components/panels/LLMvsRAGPanel.tsx')
  const states = deriveStepStates(['llm', 'ranking', 'validation', 'predictions'].map(id => ({ id, label: id })),
    ['llm_call', 'llm_response_received', 'parsing'], 'PARSING_ERROR', false)
  assert.equal(states.llm, 'completed')
  assert.equal(states.ranking, 'failed')
  assert.equal(states.validation, 'waiting')
  assert.equal(states.predictions, 'waiting')
  const { default: Comparison } = await server.ssrLoadModule('/src/components/panels/ApproachComparisonPanel.tsx')
  const failedCard = renderToStaticMarkup(h(Comparison, { result: {
    approach_summaries: [], primary_predictions: [], approach_details: [{
      approach: 'rag_llm', status: 'PARSING_ERROR', top5_predictions: [],
      pipeline_stages: ['llm_response_received', 'parsing'], error: 'Invalid model JSON',
    }],
  } }))
  assert.ok(failedCard.includes('× parsing failed'))
  assert.ok(!failedCard.includes('✓ parsing'))
  const { default: Summary } = await server.ssrLoadModule('/src/components/cards/IssueSummaryCard.tsx')
  const result = {
    repo_url: 'https://github.com/test/dynamic-repo', commit_hash: '1234567890', status: 'failed',
    detected_language: 'python', issue_description: 'User supplied issue', timestamp: '2026-01-01T00:00:00Z',
  }
  const summary = renderToStaticMarkup(h(Summary, { result }))
  assert.ok(summary.includes('test/dynamic-repo') && summary.includes('User supplied issue'))
  assert.ok(summary.includes('badge-red') && summary.includes('Not run'))
  assert.ok(!summary.includes('CheckCircle'))
  const partial = renderToStaticMarkup(h(Summary, { result: { ...result, status: 'partial' } }))
  assert.ok(partial.includes('Partially completed') && partial.includes('badge-yellow'))
  const coverage = renderToStaticMarkup(h(Comparison, { result: {
    approach_summaries: [], primary_predictions: [], approach_details: [{
      approach: 'llm_only', status: 'SUCCESS', top5_predictions: [], retrieved_chunk_details: [],
      pipeline_stages: [], num_source_predictions: 0, num_test_predictions: 0,
      context_coverage: { included_functions: 2, available_functions: 5, omitted_functions: 3 },
    }],
  } }))
  assert.ok(coverage.includes('2/5 functions in code sample (3 omitted)'))
  const verified = renderToStaticMarkup(h(Summary, { result: { ...result, status: 'completed', verification: { status: 'VERIFIED' } } }))
  assert.ok(verified.includes('Verified'))
  function luminance(hex) {
    const rgb = hex.match(/\w\w/g).map(x => parseInt(x, 16) / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    return rgb[0] * .2126 + rgb[1] * .7152 + rgb[2] * .0722
  }
  for (const [fg, bg] of [['596d77', 'ffffff'], ['596d77', 'f5f8f8'], ['ffffff', '087f68'], ['a9c0c4', '132c32'], ['567568', 'f0f7f3']]) {
    const values = [luminance(fg), luminance(bg)].sort((a, b) => b - a)
    assert.ok((values[0] + .05) / (values[1] + .05) >= 4.5, fg + ' on ' + bg + ' meets WCAG AA text contrast')
  }
  console.log('UI checks passed: six routes, navigation, labelled controls, real result states, and key text contrast.')
} finally {
  console.error = originalError
  await server.close()
}
