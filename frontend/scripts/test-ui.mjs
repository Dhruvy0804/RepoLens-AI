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
    ['/repository/test-run', 'The evidence,'], ['/missing', 'Page not found'],
  ]) {
    const html = renderRoute(path)
    assert.ok(html.includes(heading), path + ' renders its page')
    for (const link of ['/history', '/observability', '/evaluation']) assert.ok(html.includes('href="' + link + '"'))
    assert.ok(html.includes('aria-controls="workspace-navigation"'))
    assert.ok(html.includes('Skip to content'))
  }
  const form = renderRoute('/')
  for (const id of ['repository-url', 'issue-description', 'failure-logs', 'docker-image']) {
    assert.ok(form.includes('id="' + id + '"'), id + ' remains available')
    assert.ok(form.includes('for="' + id + '"'), id + ' has a label')
  }
  assert.match(form, /id="repository-url"[^>]*required/)
  assert.match(form, /id="issue-description"[^>]*required/)
  assert.ok(form.includes('Code version &amp; fix testing') && form.includes('Runtime evidence'))
  const { default: Summary } = await server.ssrLoadModule('/src/components/cards/IssueSummaryCard.tsx')
  const result = {
    repo_url: 'https://github.com/test/dynamic-repo', commit_hash: '1234567890', status: 'failed',
    detected_language: 'python', issue_description: 'User supplied issue', timestamp: '2026-01-01T00:00:00Z',
  }
  const summary = renderToStaticMarkup(h(Summary, { result }))
  assert.ok(summary.includes('test/dynamic-repo') && summary.includes('User supplied issue'))
  assert.ok(summary.includes('badge-red') && summary.includes('Not run'))
  assert.ok(!summary.includes('CheckCircle'))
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
