import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import ts from 'typescript'

const source = await readFile(new URL('../src/api/client.ts', import.meta.url), 'utf8')
let compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText
compiled = compiled.replace(/import axios from ['"]axios['"];?/, 'const axios = { create: () => ({}) };')
compiled = compiled.replaceAll('import.meta.env', '({})')
const { analyzeRepositoryStream } = await import('data:text/javascript;base64,' + Buffer.from(compiled).toString('base64'))
const request = { repo_url: 'https://github.com/example/repo', issue_description: 'Incorrect total' }

function stream(text, size = 7) {
  const bytes = new TextEncoder().encode(text)
  globalThis.fetch = async () => new Response(new ReadableStream({
    start(controller) {
      for (let index = 0; index < bytes.length; index += size) controller.enqueue(bytes.slice(index, index + size))
      controller.close()
    },
  }))
}

const result = { analysis_id: 'saved', status: 'completed', approach_details: [] }
for (const size of [1, 2, 3, 7, 31]) {
  stream(': ping\r\n\r\nevent: progress\r\ndata: {"stage":"parsing","message":"Scanning…"}\r\n\r\n' +
    'event: completed\r\ndata: ' + JSON.stringify({ result }) + '\r\n\r\n', size)
  const progress = []
  assert.deepEqual(await analyzeRepositoryStream(request, event => progress.push(event)), result)
  assert.equal(progress[0].stage, 'parsing')
  assert.equal(progress[0].message, 'Scanning…')
}

stream('event: error\ndata: {"message":"clone failed"}\n\n')
await assert.rejects(analyzeRepositoryStream(request, () => {}), /clone failed/)
stream('event: progress\ndata: {"stage":"parsing"}\n\n')
await assert.rejects(analyzeRepositoryStream(request, () => {}), /before completion/)
stream('event: completed\ndata: {"result":{"status":"failed","error":"no source"}}\n\n')
await assert.rejects(analyzeRepositoryStream(request, () => {}), /no source/)
globalThis.fetch = async () => new Response('{"detail":"invalid input"}', { status: 422 })
await assert.rejects(analyzeRepositoryStream(request, () => {}), /invalid input/)
console.log('Stream transport checks passed: split UTF-8/CRLF frames, progress, completion, errors, and truncation.')
