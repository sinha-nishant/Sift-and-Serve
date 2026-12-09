// Renders design-reference/screens.tsx to static HTML pages, sharing the app's compiled CSS (styles.css),
// for giving Claude Design a picture of the site's pages and fields. No scripts in the output.
// Run from the repo root after ./.design-sync/build.sh (which writes the CSS): node design-reference/build.mjs
import { build } from '../.ds-sync/node_modules/esbuild/lib/main.js'
import { readFileSync, writeFileSync, mkdirSync, rmSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const out = 'design-reference/pages'
const tmp = 'design-reference/.render.mjs'
await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { MemoryRouter } from 'react-router'
      import { screens } from './screens'
      export const pages = screens.map(([file, route, title, el]) =>
        [file, route, title, renderToStaticMarkup(<MemoryRouter initialEntries={[route]}>{el}</MemoryRouter>)])`,
    loader: 'tsx', resolveDir: 'design-reference',
  },
  bundle: true, platform: 'node', format: 'esm', jsx: 'automatic', outfile: tmp, logLevel: 'warning',
  banner: { js: "import { createRequire } from 'node:module'; const require = createRequire(import.meta.url);" },
  nodePaths: ['web/node_modules'], alias: { 'recipes-web': './.design-sync/entry.tsx' },
  define: { 'import.meta.env.VITE_SUPABASE_URL': '""', 'import.meta.env.VITE_SUPABASE_ANON_KEY': '""' },
})
const { pages } = await import(pathToFileURL(tmp).href)
rmSync(tmp)

const css = readFileSync('.design-sync/.cache/web.css', 'utf8')
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;')
rmSync(out, { recursive: true, force: true })
mkdirSync(out, { recursive: true })
writeFileSync(`${out}/styles.css`, css)
writeFileSync(`${out}/screens.md`, readFileSync('design-reference/screens.md', 'utf8'))
for (const [file, route, title, html] of pages) {
  writeFileSync(`${out}/${file}.html`, `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}</title><link rel="stylesheet" href="styles.css"></head>
<!-- Recipes site, route ${esc(route)}: ${esc(title)}. Static snapshot with sample data. -->
<body>${html}</body></html>
`)
}
writeFileSync(`${out}/index.html`, `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Recipes: every screen</title></head>
<body style="font-family:system-ui;max-width:40rem;margin:2rem auto"><h1>Recipes: every screen</h1><ul>
${pages.map(([f, r, t]) => `<li><a href="${f}.html">${esc(t)}</a> <code>${esc(r)}</code></li>`).join('\n')}
</ul></body></html>
`)
console.log(`${pages.length} pages written to ${out}/`)
