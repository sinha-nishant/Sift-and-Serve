// @vitest-environment node
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { request } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, expect, test } from 'vitest'
import { BROWNIES } from '../reader/testRecipe'
import { renderRecipePage } from './render'
import { createRenderer, listen } from './renderer'

// The renderer over its Unix socket, as FastAPI calls it (api/src/recipes_api/renderer.py).

let dir: string
let socketPath: string
let server: ReturnType<typeof createRenderer>

beforeEach(async () => {
  dir = mkdtempSync(join(tmpdir(), 'renderer-'))
  socketPath = join(dir, 'renderer.sock')
  server = createRenderer()
  await listen(server, socketPath)
})

afterEach(async () => {
  await new Promise((resolve) => server.close(resolve))
  rmSync(dir, { recursive: true, force: true })
})

function call(method: string, path: string, body?: string) {
  return new Promise<{ status: number; headers: Record<string, unknown>; text: string }>((resolve, reject) => {
    const req = request({ socketPath, method, path }, (res) => {
      const chunks: Buffer[] = []
      res.on('data', (chunk: Buffer) => chunks.push(chunk))
      res.on('end', () =>
        resolve({ status: res.statusCode ?? 0, headers: res.headers, text: Buffer.concat(chunks).toString('utf8') }),
      )
    })
    req.on('error', reject)
    req.end(body)
  })
}

test('it renders a posted page to the recipe page’s HTML', async () => {
  const response = await call('POST', '/render', JSON.stringify(BROWNIES))

  expect(response.status).toBe(200)
  expect(response.headers['content-type']).toBe('text/html; charset=utf-8')
  expect(response.headers['server-timing']).toMatch(/^render;dur=\d+(\.\d)?$/)
  expect(response.text).toBe(renderRecipePage(BROWNIES))
  expect(response.text).toContain('Fudgy Brownies')
})

test('it answers its health check', async () => {
  const response = await call('GET', '/health')
  expect(response.status).toBe(200)
  expect(response.text).toBe('ok')
})

test('a body that isn’t JSON, or isn’t a page at the defaults, is refused without stopping the renderer', async () => {
  expect((await call('POST', '/render', '{nope')).status).toBe(400)
  expect((await call('POST', '/render', '{"slug": "x"}')).status).toBe(400)
  expect((await call('POST', '/render', JSON.stringify({ ...BROWNIES, level: 'expert' }))).status).toBe(400)
  expect((await call('POST', '/render', 'null')).status).toBe(400)
  expect((await call('GET', '/render')).status).toBe(404)
  expect((await call('POST', '/render', JSON.stringify(BROWNIES))).status).toBe(200)
})

test('a body far bigger than any page is refused with 413', async () => {
  const response = await call('POST', '/render', 'x'.repeat(3_000_000))
  expect(response.status).toBe(413)
  expect((await call('GET', '/health')).status).toBe(200)
})

test('a socket file left by an earlier run is replaced', async () => {
  const again = createRenderer()
  await new Promise((resolve) => server.close(resolve))
  writeFileSync(socketPath, '')
  await listen(again, socketPath)
  server = again
  expect((await call('GET', '/health')).status).toBe(200)
})
