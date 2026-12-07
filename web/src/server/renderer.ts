import { rmSync } from 'node:fs'
import { createServer, type IncomingMessage, type Server, type ServerResponse } from 'node:http'
import { DEFAULT_CHOICES, type ReaderRecipe } from '../reader/recipe'
import { renderRecipePage } from './render'

// The renderer (#82, spec §14): a small HTTP server on a Unix socket, run next to uvicorn in the
// app's container. FastAPI (api/src/recipes_api/renderer.py) posts a published Recipe's page
// (the Reader API's JSON at Hobbyist 1× with grams) to /render and puts the HTML it gets back in
// #root. GET /health answers "ok". It reads nothing else and holds no state.

// A recipe page's JSON is a few tens of KB; anything far bigger isn't one.
const MAX_BODY_BYTES = 2_000_000

function reply(res: ServerResponse, status: number, body: string, headers: Record<string, string> = {}) {
  res.writeHead(status, { 'content-type': 'text/plain; charset=utf-8', ...headers })
  res.end(body)
}

function render(req: IncomingMessage, res: ServerResponse) {
  const chunks: Buffer[] = []
  let size = 0
  req.on('data', (chunk: Buffer) => {
    size += chunk.length
    // Past the limit the rest is read and dropped, so the caller still gets its 413.
    if (size <= MAX_BODY_BYTES) chunks.push(chunk)
  })
  req.on('end', () => {
    if (size > MAX_BODY_BYTES) {
      reply(res, 413, 'Too large')
      return
    }
    let recipe: unknown
    try {
      recipe = JSON.parse(Buffer.concat(chunks).toString('utf8'))
    } catch {
      reply(res, 400, 'Not JSON')
      return
    }
    if (!isFirstView(recipe)) {
      reply(res, 400, 'Not a recipe page at Hobbyist 1× with grams')
      return
    }
    try {
      const started = performance.now()
      const html = renderRecipePage(recipe)
      const ms = (performance.now() - started).toFixed(1)
      // How long the render took, for measuring it (FastAPI doesn't pass it on).
      reply(res, 200, html, { 'content-type': 'text/html; charset=utf-8', 'server-timing': `render;dur=${ms}` })
    } catch (error) {
      console.error('renderer: could not render', recipe.slug, error)
      reply(res, 500, 'Could not render')
    }
  })
}

// Only the page a shared link opens is rendered: any other would render as the page's "Loading…".
function isFirstView(value: unknown): value is ReaderRecipe {
  if (typeof value !== 'object' || value === null) return false
  const page = value as Partial<ReaderRecipe>
  return (
    typeof page.slug === 'string' &&
    typeof page.title === 'string' &&
    Array.isArray(page.groups) &&
    Array.isArray(page.method) &&
    page.level === DEFAULT_CHOICES.level &&
    page.factor === DEFAULT_CHOICES.factor &&
    page.grams === DEFAULT_CHOICES.grams
  )
}

export function createRenderer(): Server {
  return createServer((req, res) => {
    if (req.method === 'GET' && req.url === '/health') reply(res, 200, 'ok')
    else if (req.method === 'POST' && req.url === '/render') render(req, res)
    else reply(res, 404, 'Not found')
  })
}

// Listens on `socketPath`, replacing a socket file a previous run left behind.
export function listen(server: Server, socketPath: string): Promise<void> {
  rmSync(socketPath, { force: true })
  return new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(socketPath, () => {
      server.off('error', reject)
      resolve()
    })
  })
}
