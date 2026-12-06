# Can FastAPI run on Vercel's free tier for our needs?

Type: research
Status: resolved
Blocked by: 

## Question

How does a Python FastAPI app deploy on Vercel's Hobby (free) plan alongside a React frontend in one monorepo? Key facts: Python runtime support, function max duration (Publishing makes several sequential + parallel Haiku calls — will it fit?), cold starts, bundle size limits, request body limits (photo uploads), streaming, and any Hobby-plan usage caps or commercial-use restrictions.

## Answer

Yes, it fits. FastAPI is a first-class Vercel preset (Python 3.12 default; `app` in `main.py`/`app.py`/etc. or `tool.vercel.entrypoint`), deployed as one Fluid-compute function. React + FastAPI in one project via **Vercel Services** (Beta, all plans; `rewrites` route `/api/*` to the backend), or FastAPI can serve the built React app with `app.frontend()`.

- **Max duration on Hobby: 300 s (default and max).** A publish doing ~3 Haiku calls of several seconds each (~5–30 s) fits with a big margin; no Queues/Workflows needed. OpenRouter wait time doesn't count as Active CPU (memory time does, negligibly).
- **Request body: 4.5 MB hard limit on Hobby** (20 MiB beta needs Pro). Photos must upload directly from browser to Supabase Storage (signed URL) and/or be resized client-side; never through FastAPI.
- Bundle: 500 MB for Python. Streaming supported. Hobby: 2 GB/1 vCPU, single region (default iad1). Cold starts mitigated by Fluid (pre-warming, instance reuse, .pyc), no published numbers.
- Monthly caps: 1M invocations, 4 CPU-hrs, 360 GB-hrs, 100 GB transfer, 1M CDN requests. Exceeding pauses the whole Hobby team (503) for ~30 days, not auto-resumed.
- Terms: Hobby is for "personal or non-commercial use" only; no ads/affiliate/paid content without Pro.

Open questions: sub-path hosting at `/recipes` on the existing domain; direct-to-Supabase photo upload; whether reader pages hit FastAPI; accept Services Beta vs `app.frontend()`; rate-limiting to avoid a Hobby pause.

[findings](../research/fastapi-on-vercel-free.md)
