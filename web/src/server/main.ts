import { createRenderer, listen } from './renderer'

// The renderer's entry point (#82): `node dist-server/main.js`, started and restarted by
// FastAPI's `python -m recipes_api.serve` in the app's container, on RENDERER_SOCKET.
const socketPath = process.env.RENDERER_SOCKET
if (!socketPath) {
  console.error('renderer: set RENDERER_SOCKET to the Unix socket to listen on')
  process.exit(2)
}

const server = createRenderer()
await listen(server, socketPath)
console.log(`renderer: listening on ${socketPath}`)

for (const signal of ['SIGTERM', 'SIGINT'] as const) {
  process.on(signal, () => server.close(() => process.exit(0)))
}
