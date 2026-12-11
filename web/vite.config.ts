import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'
import { defineConfig } from 'vitest/config'
import { BASE_PATH } from './src/basePath.ts'

// The recipes app lives under /recipes on the same origin as everything else
// (spec §2). Locally, `/recipes/api` goes to uvicorn (`API_URL`, default port 8000).
export default defineConfig({
  base: `${BASE_PATH}/`,
  plugins: [react(), tailwindcss(), serveBasePathWithoutSlash()],
  // The renderer (`vite build --ssr src/server/main.ts`, #82) is one file with React and the
  // router in it, so the image needs only Node and dist-server/, not node_modules.
  ssr: { noExternal: true },
  server: {
    proxy: {
      [`${BASE_PATH}/api`]: process.env.API_URL ?? 'http://127.0.0.1:8000',
      [`${BASE_PATH}/photos`]: process.env.API_URL ?? 'http://127.0.0.1:8000',
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test-setup.ts'],
  },
})

// Vite's dev server only answers `/recipes/`; FastAPI also serves `/recipes`, so do the same.
function serveBasePathWithoutSlash(): Plugin {
  return {
    name: 'serve-base-path-without-slash',
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        const [path, query] = (req.url ?? '').split(/(?=\?)/)
        if (path === BASE_PATH) req.url = `${BASE_PATH}/${query ?? ''}`
        next()
      })
    },
  }
}
