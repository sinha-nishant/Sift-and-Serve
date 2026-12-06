# FastAPI on Vercel Hobby (free): does it fit Recipes v1?

Researched 2026-12-05 against Vercel's official docs (pages last updated Jun–Nov 2026). Ticket: [02-fastapi-on-vercel-free](../issues/02-fastapi-on-vercel-free.md).

## Bottom line

Yes. FastAPI is a first-class Vercel framework preset, runs on Fluid compute by default, and the Hobby plan's function **max duration is 300 s** (also the default). A Publishing request doing ~3 Haiku calls of several seconds each (say 5–30 s total, even fully sequential) fits with a wide margin, and waiting on OpenRouter costs no Active CPU. The real Hobby constraints for us are the **4.5 MB request body limit** (photos must not go through FastAPI) and the **"personal or non-commercial use" clause** in the Terms.

## Facts

### Python runtime and FastAPI
- Vercel's Python runtime runs ASGI/WSGI apps; FastAPI is auto-detected from `requirements.txt`, `pyproject.toml`, or `Pipfile`. [Python runtime]
- Entrypoint: an `app` variable in `app.py`, `index.py`, `server.py`, `main.py`, `wsgi.py` or `asgi.py` (also under `src/` or `app/`), or `tool.vercel.entrypoint = "module:app"` in `pyproject.toml`. [Python runtime], [FastAPI]
- Python versions: 3.12 (default), 3.13, 3.14. Dependencies via `pyproject.toml` (+ optional `uv.lock`), `requirements.txt`, or Pipfile/Pipfile.lock. [Python runtime]
- The whole FastAPI app deploys as **one Vercel Function** on Fluid compute; configure it in `vercel.json` `functions` keyed by the entrypoint file (e.g. `"maxDuration"`). [FastAPI]
- Lifespan events are supported; shutdown cleanup is capped at 500 ms after SIGTERM. [FastAPI]
- Local dev: `vercel dev` (CLI >= 48.1.8). [FastAPI]

### Monorepo: React frontend + FastAPI backend in one project
- **Vercel Services** (Beta, "available on all plans") deploys multiple frontends/backends in one project from one repo. Each service has a `root`; public routing is top-level `rewrites`, e.g. `/api/(.*)` -> backend service, `/(.*)` -> frontend service. Build/runtime keys (`functions`, `buildCommand`, ...) move into the service object. [Services]
- Services are billed like Functions (Active CPU, provisioned memory, invocations); Hobby includes 1,000,000 service-to-service requests; the same function limits (memory, max duration) apply to each service. [Services pricing]
- Alternative without Services: FastAPI can serve a built frontend itself via `app.frontend("/", directory="dist")` or `app.mount(... StaticFiles ...)`; Vercel promotes those files to the CDN at build time (unless top-level middleware/`Depends` guards keep them in the function). [FastAPI]
- A `public/` dir at project root is served from the CDN directly. [FastAPI]

### Max duration (the Publishing question)
- Fluid compute, Node.js/Bun/Python: **Hobby 300 s default and 300 s maximum**; Pro/Enterprise 300 s default, 800 s max, 1800 s beta. Includes time to send the response, including streamed responses. Timeout -> 504 `FUNCTION_INVOCATION_TIMEOUT`. [Limits]
- Fluid compute is on by default for projects created since 2025-04-23. [Fluid compute]
- ~3 Haiku calls (1 parse, then 2 Revisions in parallel) of several seconds each = well under 300 s. Even 10x slower OpenRouter latency would still fit.
- If ever needed: Vercel Queues / Workflows (Python guides exist) or `waitUntil` background processing for work after the response. [FastAPI], [Fluid compute] Not needed for v1.

### Cold starts
- Fluid compute reduces cold starts via instance reuse/in-function concurrency (Python supported), bytecode optimization, and pre-warming of production deployments. [Fluid compute]
- Python builds precompile `.pyc` into the bundle "when space allows" to reduce init time. No tree-shaking for Python: keep deps lean. [Python runtime]
- Vercel publishes no cold-start number; expect a noticeable first hit after idle. Readers mostly hit static pages/Supabase reads, so impact depends on whether reader pages go through FastAPI (open question below).

### Bundle size
- Python functions: **500 MB uncompressed** (250 MB for other runtimes); "Large functions" beta up to 5 GB. FastAPI + httpx + supabase client is far below this. Use `excludeFiles` in `vercel.json` to trim. [Limits], [Python runtime]

### Request/response body (photo uploads)
- Request bodies: **4.5 MB** by default -> 413 `FUNCTION_PAYLOAD_TOO_LARGE`. The 20 MiB beta requires Performance (4 GB) memory, which is **Pro/Enterprise only**, so Hobby is stuck at 4.5 MB. [Limits]
- Response body limit 4.5 MB except streamed responses. [Limits]
- Implication: phone photos often exceed 4.5 MB. Upload photos **directly from the browser to Supabase Storage** (e.g. a signed upload URL issued by FastAPI), or resize client-side before upload. Do not proxy image bytes through FastAPI. (Supabase side not verified here.)

### Streaming
- Python runtime supports streaming responses; FastAPI `StreamingResponse` works. [Python runtime], [FastAPI] Streaming does not extend the 300 s cap. [Limits]

### Memory/CPU and regions
- Hobby: 2 GB / 1 vCPU (fixed). Single region, default `iad1` (changeable); no multi-region on Hobby. [Limits], [Fluid compute]
- File descriptors: 1,024 shared per instance — reuse HTTP clients/DB connections. [Limits]

### Hobby usage caps (per month)
| Resource | Hobby included |
|---|---|
| Function invocations | 1,000,000 |
| Active CPU | 4 CPU-hours |
| Provisioned memory | 360 GB-hrs |
| Fast Data Transfer | 100 GB |
| Fast Origin Transfer | 10 GB |
| CDN requests | 1,000,000 |
| Image transformations | 5,000 |
| Deployments/day | 100 |
| Runtime logs | 1 hour retention |
[Hobby plan]

- **Active CPU excludes I/O wait** (e.g. AI model calls); **provisioned memory keeps billing during I/O**. [Usage & pricing] A 30 s publish on a 2 GB instance ~ 0.017 GB-hr, so 360 GB-hrs is thousands of publishes; publishing volume is a non-issue.
- Exceeding a limit can **pause the Hobby team**: all deployments serve `503 DEPLOYMENT_PAUSED`; generally wait 30 days and it **doesn't resume on its own** (contact support or move to Pro). There is no spend cap / overage on Hobby. [Usage & pricing], [Fair use]

### Commercial use
- Terms of Service, section 4: "You shall only use the Services under a Hobby plan for your personal or non-commercial use." "Commercial" is not defined in the Terms. [Terms] (The fair-use page's example lists did not render in fetched content.)
- A personal recipe site with no ads/sales/sponsorships fits. Adding monetization (ads, affiliate links, paid content) would likely require Pro.

## Sources
- [Limits] Vercel Functions Limits — https://vercel.com/docs/functions/limitations (updated 2026-08-24)
- [Python runtime] Using the Python Runtime — https://vercel.com/docs/functions/runtimes/python (updated 2026-08-12)
- [FastAPI] Deploy a FastAPI app on Vercel — https://vercel.com/docs/frameworks/backend/fastapi (updated 2026-11-14)
- [Services] Services — https://vercel.com/docs/services (updated 2026-08-10)
- [Services pricing] Services Pricing and Limits — https://vercel.com/docs/services/pricing (updated 2026-08-31)
- [Fluid compute] Fluid compute — https://vercel.com/docs/fluid-compute (updated 2026-08-24)
- [Usage & pricing] Fluid compute pricing — https://vercel.com/docs/functions/usage-and-pricing (updated 2026-06-16)
- [Hobby plan] Vercel Hobby Plan — https://vercel.com/docs/plans/hobby (updated 2026-11-12)
- [Fair use] Fair Use Guidelines — https://vercel.com/docs/limits/fair-use-guidelines (updated 2026-11-12)
- [Terms] Vercel Terms of Service — https://vercel.com/legal/terms

## Open questions surfaced
1. **Sub-path hosting at www.sinhanishant.com/recipes**: is the existing site a separate Vercel project? If so, the main project needs a rewrite/microfrontend to route `/recipes/*` here, and the React app + FastAPI must be built with a `/recipes` base path. Not researched.
2. **Photo upload path**: confirm Supabase Storage signed/direct uploads from the browser (and client-side resize) to stay under 4.5 MB through Vercel and within free egress.
3. **Do reader pages hit FastAPI at all**, or read Supabase directly / get prerendered? Affects cold-start UX and invocation counts.
4. **Services is Beta**: accept Beta, or have FastAPI serve the built React app via `app.frontend()` (one function, no Services)?
5. Hard-pause on overage: consider a Firewall rate-limit/WAF rule on the publish and API routes to avoid a bot exhausting Hobby allowances.
