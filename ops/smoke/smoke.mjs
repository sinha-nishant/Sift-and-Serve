// The live site after a deploy, in a real browser (Playwright's Chromium): what a Reader sees
// works, with no console errors. Read-only: no sign-in, and the demo page is opened but no run
// is started, so it costs nothing. Run by the Deploy workflow's "Smoke test" job; locally:
//   npm install --no-save playwright@1.65.2 && npx playwright install chromium
//   SITE=https://www.sinhanishant.com node ops/smoke/smoke.mjs
import { chromium } from 'playwright'

const site = (process.env.SITE ?? 'https://www.sinhanishant.com').replace(/\/$/, '')
const failures = []
const check = (ok, what) => {
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`)
  if (!ok) failures.push(what)
}

const browser = await chromium.launch()
const page = await browser.newPage()
const errors = []
// The demo's captcha (Cloudflare Turnstile) logs blank errors in a headless browser: not ours.
const captcha = (m) => /^https:\/\/challenges\.cloudflare\.com\//.test(m.location().url)
page.on('console', (m) => m.type() === 'error' && !captcha(m) && errors.push(`${page.url()}: ${m.text()}`))
page.on('pageerror', (e) => errors.push(`${page.url()}: ${e.message}`))

async function open(path) {
  const response = await page.goto(`${site}${path}`, { waitUntil: 'load' })
  return response?.status() ?? 0
}

try {
  // Home: the header, the demo link, the theme toggle.
  check((await open('/recipes')) === 200, 'home answers 200')
  check(await page.getByRole('heading', { level: 1 }).waitFor().then(() => true, () => false), 'home shows its heading')
  const demoLink = page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Demo', exact: true })
  check(await demoLink.isVisible(), 'the navbar links the demo')
  const dark = () => page.evaluate(() => document.documentElement.classList.contains('dark'))
  const before = await dark()
  await page.getByRole('button', { name: /dark|light/i }).first().click()
  check((await dark()) !== before, 'the theme toggle switches dark mode')

  // A recipe, when one is published: rendered on the server, then working in the browser.
  const card = page.locator('main a[href*="/recipes/"]').first()
  if ((await card.count()) > 0) {
    const href = await card.getAttribute('href')
    const html = await (await fetch(new URL(href, site))).text()
    check(/<h1[^>]*>[^<]+</.test(html), `${href} is rendered on the server`)
    check((await open(href)) === 200, `${href} answers 200`)
    check(await page.getByRole('heading', { level: 1 }).isVisible(), `${href} shows its title`)
    check((await page.getByRole('radiogroup').count()) > 0, `${href} shows its controls`)
  } else {
    console.log('skip no recipe is published yet')
  }

  // Not found, and the demo page (opened, not run).
  const seen = errors.length
  check((await open('/recipes/no-such-recipe-smoke-test')) === 404, 'an unknown recipe answers 404')
  check(await page.getByText(/not found|isn.t here|couldn.t find/i).first().waitFor().then(() => true, () => false), 'it shows the not-found page')
  // Its own 404s are the point here, not errors.
  errors.splice(seen, errors.length - seen, ...errors.slice(seen).filter((e) => !/status of 404/.test(e)))
  check((await open('/recipes/demo')) === 200, 'the demo page answers 200')
  const demoHeading = page.getByRole('heading', { level: 1, name: /recipe editor/i })
  check(await demoHeading.waitFor().then(() => true, () => false), 'the demo page shows its heading')

  // The personal site at /.
  check((await open('/')) === 200, 'the personal site answers 200')

  check(errors.length === 0, `no console errors${errors.length ? `:\n  ${errors.join('\n  ')}` : ''}`)
} catch (error) {
  check(false, `the smoke test ran to the end (${error.message})`)
} finally {
  await browser.close()
}

if (failures.length) {
  console.log(`\n${failures.length} check(s) failed`)
  process.exit(1)
}
