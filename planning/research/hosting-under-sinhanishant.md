# Research: serving the Recipes site at www.sinhanishant.com/recipes

Ticket: [01-hosting-under-sinhanishant](../issues/01-hosting-under-sinhanishant.md)
Researched: 2026-12-05. Vercel state gathered read-only through the Vercel MCP (nothing was changed); public behaviour checked with `curl`/`dig`.

## 1. How www.sinhanishant.com is hosted today

| Fact | Value | Source |
| --- | --- | --- |
| Vercel team | "Nish's projects", slug `nishs-projects-9239c964`, id `team_InzzKgihaf55wqY4v8UZcZ7M`. The only team; it has only one project. | MCP `list_teams`, `list_projects` |
| Project | `baking-streak` (`prj_yaHfctXlzB9yBGEOyYjem9cELXY8`), created Aug 2025 | MCP `get_project` |
| Framework | `vite`, Node 22.x. The served HTML is a Vite/React SPA shell (`/assets/index-*.js`, `<div id="root">`). | MCP `get_project`; `curl https://www.sinhanishant.com` |
| Local source | `/Users/nishantsinha/Projects/BakingStreak/baking_streak` (`.vercel/project.json` links it to the project). React 19, Vite 7, default `vite.config.ts` (no `base`), **no `vercel.json`**, **no router**, **no git repo** | local files |
| How it deploys | Vercel CLI from the local folder: the deployments carry no git metadata (`meta: {}`). Latest production deploy: 22 Nov 2026. | MCP `list_deployments` |
| Domains on the project | `www.sinhanishant.com` (verified, production, no redirect), `baking-streak.vercel.app`. `get_project` also lists `sinhanishant.com`. | MCP `list_project_domains`, `get_project` |
| DNS | Nameservers are Google Cloud DNS (`ns-cloud-a*.googledomains.com`). `www` is a CNAME to `…vercel-dns-017.com` (Vercel). The apex `sinhanishant.com` has A records pointing at **Squarespace** (198.49.23.145 / 198.185.159.144). Squarespace sends a 301 to `https://www.sinhanishant.com`, and Vercel reports the apex as `misconfigured: true`. | `dig`; `curl -I`; MCP `get_domain_config` |
| Routing today | `/recipes`, `/about` and `/favicon.ico` all return **404**: there is no SPA fallback and no rewrite. The `/recipes` path is therefore free. | `curl` |
| Deployment protection | `ssoProtection: all_except_custom_domains` (Vercel Authentication, Standard Protection). `baking-streak.vercel.app` → 200 (public); `baking-streak-nishs-projects-9239c964.vercel.app` → 302 to login. | MCP `get_project`; `curl`; [Deployment Protection docs](https://vercel.com/docs/deployment-protection) |

Plan: the MCP does not expose the billing plan. The map's "free plans only" rule implies Hobby, and the figures below assume Hobby.

## 2. Options for serving `/recipes`

The stack being served is a React + TS SPA plus a FastAPI backend (see map).

### Option A: separate `recipes` project, external rewrite from `baking-streak`

- **What changes on the existing site:** add a `vercel.json` to `baking-streak` and redeploy it:
  ```json
  { "rewrites": [
      { "source": "/recipes/:path*", "destination": "https://<recipes-project>.vercel.app/:path*" }
  ] }
  ```
  An external rewrite proxies the request and keeps the browser URL (`www.sinhanishant.com/recipes/...`). Vercel's docs list "Combine multiple Vercel applications into a single website" as a use case. ([Rewrites](https://vercel.com/docs/routing/rewrites))
- **Recipes project:** a new project in the same team. It can hold both the Vite frontend and FastAPI through **Services**, which are "available in Beta on all plans". In `vercel.json`, `/api/(.*)` goes to the FastAPI service and `/(.*)` goes to the frontend. ([Services](https://vercel.com/docs/services), [FastAPI on Vercel](https://vercel.com/docs/frameworks/backend/fastapi))
- **Path the recipes app sees:** with the destination above, the prefix is stripped, so `/recipes/api/x` arrives as `/api/x` and `/recipes/assets/y.js` as `/assets/y.js`. Inside the recipes project, services receive the path they were sent unchanged ("The service receives the original request path"). ([Services routing](https://vercel.com/docs/services/routing))
- **Protection:** the rewrite must target the project's **production `.vercel.app` alias**, which is public under Standard Protection (as `baking-streak.vercel.app` is today). It must not target team-scoped or per-deployment URLs, which redirect to the Vercel login page. ([Deployment Protection](https://vercel.com/docs/deployment-protection))
- **Caching:** for projects created before 6 Apr 2026, external rewrites are **not cached by default**. `baking-streak` was created in Aug 2025, so you opt in with the `x-vercel-enable-rewrite-caching: 1` header. The proxied hashed assets can then be cached at the edge. ([Rewrites: caching](https://vercel.com/docs/routing/rewrites#caching-rewrites-to-external-origins))
- **Cost and limits:** no feature-specific cap. Normal Hobby request, transfer and function usage applies, counted on both projects.
- **Downsides:** each Reader request passes through two projects (proxy hop). The recipes app is also reachable directly at `<recipes>.vercel.app`, which creates duplicate content. A host-based redirect inside the recipes project would loop, because proxied requests arrive at that host too. Use `<link rel="canonical">` or an `x-forwarded-host` check instead. A rewrite in `baking-streak` also forwards `x-forwarded-host`. (Same Rewrites page.)

### Option B: Vercel Microfrontends (`baking-streak` as the default app, `recipes` as a child at `/recipes/:path*`)

- `microfrontends.json` goes in the default app (`baking-streak`) and routes `/recipes/:path*` to the `recipes` project. Application names must match the project names. ([Quickstart](https://vercel.com/docs/microfrontends/quickstart))
- **Hobby limits:** 2 microfrontend projects and **50K microfrontends-routing requests/month** included, with no paid overage on Hobby. ([Microfrontends: limits and pricing](https://vercel.com/docs/microfrontends#limits-and-pricing))
- **Vite support:** through `@vercel/microfrontends/experimental/vite` (an **experimental** import path). Using a Vite base path "is discouraged", though it can be passed to the plugin as `basePath: '/recipes'`. Assets otherwise get a `/vc-ap-<hash>` prefix. ([Quickstart](https://vercel.com/docs/microfrontends/quickstart))
- **Upsides:** no proxy hop, first-party routing, a local-dev proxy, and no protection issue.
- **Downsides:** adds an npm package and config to the existing site, relies on an experimental Vite integration, and the 50K/month request cap is easy to hit on a public site.

### Option C: one project (merge into `baking-streak`, or move `www` onto a new monorepo project)

- Use Services in one project, for example: `home` (the existing site) at `/`, `recipes_web` at `/recipes/...`, and `recipes_api` at `/recipes/api/...`. ([Services](https://vercel.com/docs/services))
- **Caveat:** services receive the **original** path, so `/recipes/assets/x.js` reaches the frontend service as-is. The Vite build output would have to sit under a `recipes/` folder, or a `request.path` transform would be needed. ([Services routing](https://vercel.com/docs/services/routing), [vercel.json request.path transform](https://vercel.com/docs/project-configuration/vercel-json))
- **Upsides:** a single deploy and no proxy.
- **Downsides:** couples the personal site to this repo, and the personal site is currently CLI-deployed with no git. Moving the `www` domain is a production change to a live site.

## 3. What each option means for the React build

| Concern | A (rewrite, prefix stripped) | B (microfrontends) | C (one project) |
| --- | --- | --- | --- |
| Vite `base` | `'/recipes/'`. Vite rewrites asset URLs in JS, CSS and HTML; build URLs at runtime with `import.meta.env.BASE_URL`. ([Vite: public base path](https://vite.dev/guide/build.html#public-base-path), [`base`](https://vite.dev/config/shared-options.html#base)) | Default `/vc-ap-…` asset prefix from the plugin, or `basePath: '/recipes'` (discouraged) | `'/recipes/'` plus output placed under `recipes/` or a path transform |
| Output layout | Normal `dist/` at the recipes project root (the prefix is stripped by the proxy) | Normal | Must match `/recipes/...` |
| Client routing | `<BrowserRouter basename="/recipes">` (or `createBrowserRouter(..., { basename })`). ([React Router BrowserRouter](https://reactrouter.com/api/declarative-routers/BrowserRouter)) | Same `basename` | Same `basename` |
| SPA deep links | A fallback rewrite in the recipes project, `/(.*)` → `/index.html` (the filesystem is checked first). With Services the frontend service owns this. | In the child app | In the frontend service |
| API base URL | Relative `/recipes/api/...` from the browser; FastAPI routes at `/api/...` | `/recipes/api/...` | `/recipes/api/...` and FastAPI must expect the prefix (or use a transform) |
| Local dev | Vite dev server with `base: '/recipes/'`, and `vercel dev` for the services | Microfrontends local proxy | `vercel dev` |

## 4. Recommendation (the Author decides)

**Option A** is the best fit for the map's constraints:

- It is free on Hobby with no feature-specific cap. Option B caps at 50K routing requests per month.
- The existing site needs one small `vercel.json` and one redeploy.
- The Recipes monorepo stays independent: one Vercel project holding a Vite frontend and a FastAPI service, deployed from GitHub.
- The React build only needs `base: '/recipes/'`, `basename="/recipes"`, and relative `/recipes/api` calls.

The cost is a proxy hop. Turn on the rewrite-caching opt-in so static assets are cached at the edge.

## 5. Open questions surfaced

1. Confirm the team is on **Hobby**. Also note that Hobby is limited to non-commercial use.
2. **Supabase Auth redirect and site URLs** must be set to `https://www.sinhanishant.com/recipes/...` rather than the `.vercel.app` host. Do Author sign-in cookies or tokens work through the proxy? Supabase's default localStorage session is host-scoped to `www`, so it should.
3. **Preview deployments:** `www` rewrites only to production. To preview the recipes app you would open its protected preview URLs directly. Is that acceptable?
4. **Duplicate host:** should `<recipes>.vercel.app` be hidden (canonical tag, or `x-forwarded-host` gating), and should the project use a custom subdomain instead?
5. The apex `sinhanishant.com` is served by Squarespace (a 301 to `www`) and Vercel flags it as misconfigured. It works today; should it be cleaned up, or left alone as out of scope?
6. **Services is Beta.** Is that acceptable for v1? The alternative is FastAPI as a separate project or as plain Python Functions under `/api`.
7. Should the existing personal site (no git, CLI deploys) be put under git before its `vercel.json` changes?
