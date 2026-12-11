// Saves each page's ShareCard as public/share/<page>.png (1200×630), the picture a link to it
// shows (api share.py, PAGES). Run after changing the card or its words: `npm run share-cards`,
// then commit the PNGs. Needs Playwright's Chromium (`npx playwright install chromium`).
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { chromium } from 'playwright'
import { createServer } from 'vite'

const web = fileURLToPath(new URL('..', import.meta.url))
const PAGES = ['home', 'demo', 'join']

const server = await createServer({ root: web, logLevel: 'warn', server: { port: 0, strictPort: false } })
await server.listen()
const browser = await chromium.launch()
try {
  const base = server.resolvedUrls.local[0]
  const tab = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 })
  mkdirSync(`${web}public/share`, { recursive: true })
  for (const page of PAGES) {
    await tab.goto(`${base}share-cards.html?page=${page}`)
    const card = tab.locator('[data-share-card]')
    await card.waitFor()
    await tab.evaluate(() => document.fonts.ready)
    await card.screenshot({ path: `${web}public/share/${page}.png` })
    console.log(`public/share/${page}.png`)
  }
} finally {
  await browser.close()
  await server.close()
}
