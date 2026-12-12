# Sift & Serve

A baking-recipe site with step-by-step recipes that adapt to the cook: **https://www.sinhanishant.com/recipes**

## What it does, in one example

An Author pastes a recipe the way they'd write it (a shorter version of the site's Brownies):

```text
Brownies

134g dark chocolate
100g coconut oil
35g Dutch-process cocoa
150g sugar
3 eggs
130g date syrup
60g flour
3/4 tsp salt

Melt the chocolate and coconut oil in a heat-proof bowl over a saucepan of simmering water, stirring. Take it off the heat as soon as it's smooth, at 35-46C on a food thermometer. If oil pools on top, it has overheated.

While it's still warm, sift in the cocoa and stir. This blooms it and deepens the flavour.

Mix the sugar and eggs, then the date syrup. Once the chocolate is lukewarm, mix them in. If it's hot, the eggs curdle and the batter turns grainy.

Fold in the flour and salt, stopping as soon as the last streaks of flour disappear. Bake in an 8x8 pan lined with parchment paper at 190C for 27-30 min, until a toothpick comes out with moist crumbs.
```

It comes back as a structured Recipe. Every step lists the ingredients it uses, with amounts,
right above it, and the Special Equipment is picked out (here an 8×8 square pan, parchment paper
and a food thermometer). The Recipe is written at three **Expertise Levels**. Here is the cocoa
step from a real demo run:

| Level | What it's for | The cocoa step |
| --- | --- | --- |
| **Beginner** | Talk me through it, with tips at every step | `35 g dutch-process cocoa`<br>While it's still warm, sift in the dutch-process cocoa and stir. This blooms it and deepens the flavour.<br>2.1 Sifting means shaking the cocoa through a sieve so it has no lumps. No sieve? Break up lumps with a fork first.<br>2.2 Blooming means stirring cocoa into something warm so its flavour comes out stronger.<br>2.3 Stir until smooth, with no dry cocoa or lumps left. |
| **Hobbyist** | Light supervision | `35 g dutch-process cocoa`<br>While it's still warm, sift in the dutch-process cocoa and stir. This blooms it and deepens the flavour. |
| **Expert** | I don't need instructions, I need a stopwatch | `35 g dutch-process cocoa`<br>While still warm, sift in the dutch-process cocoa and stir. |

It also estimates what the recipe leaves out, for the Author to check before publishing:

> **Check:** Estimated yield: 16 brownies (8x8 pan cut into 4 x 4 squares). Check it, or change it.

Readers then pick their Level on the Recipe page, scale the batch (½×, 1×, 2×, with a bigger
or smaller pan suggested when the batch outgrows it), and see amounts as written or in grams.

## Try the demo

**[www.sinhanishant.com/recipes/demo](https://www.sinhanishant.com/recipes/demo)**, no sign-in needed.

Paste any recipe and watch it go through the same pipeline the Author uses to publish:

1. **Processing** reads the free text into a structured recipe: ingredient lines, equipment,
   steps, and the links between each step and the ingredients, temperatures and times it uses.
   What the recipe leaves out (yield, total and active time, pan size) is estimated, for the
   Author to check. It flags problems to fix, such as an unused ingredient.
2. **Two rewrites run side by side**: a Beginner Revision, with techniques explained, doneness
   cues and common mistakes (from a web search), and a terse Expert Revision.
3. **Edit it** in the Author's own Review editor: ingredients, steps and the links between them,
   then "Rewrite with my edits" to write both Revisions again.

Nothing is saved: a demo run lives in the server's memory for 30 minutes after you last touch
it. Each visitor gets 5 runs a day, each behind a Cloudflare Turnstile check. The demo is also
linked from every Reader page's header ("Demo").

## What it does

**For Readers** (`/recipes`):

- A home page with search, Category chips and a sort (newest or A to Z) over a photo grid.
- Recipe pages that switch between three **Expertise Levels** (Beginner, Hobbyist, Expert),
  **scale** the batch (½×, 1×, 2×) and show amounts **as written or with grams**. Every number is
  recalculated on the server.
- Kitchen helpers: tick off ingredients as you measure them, tap a step's number when it's done,
  and "Keep screen on" so the phone doesn't sleep mid-recipe.
- Dark mode (follows the system until you choose), and pages that work on phones.
- Recipe pages are rendered on the server for fast loads and link previews.

**For Authors** (the Kitchen, `/recipes/kitchen`, signed in with a password and TOTP):

- Paste a recipe as text. Processing, weight lookups (grams for cups and the like, each with its
  source) and the Beginner and Expert rewrites run in the background, shown step by step with a
  progress rail.
- Review and fix everything before Publish; Must fix items block it. Estimated values (yield,
  times, pan size) are Check items to accept or change.
- Add a photo, set which scales are offered, publish, then edit with pending changes that stay
  private until "Publish changes". Every publish is kept as a Version that can be viewed or
  restored. Recipes can be unpublished or archived.

**AI:** Claude models through OpenRouter: Haiku 5.5 for Processing, Opus 5.5 for the Beginner
version, Sonnet 5.5 for the Expert one (`api/src/recipes_api/ai.py`).

## System design

```mermaid
flowchart TB
    browser["Reader / Author browser"]

    subgraph aws["AWS Lightsail server (us-east-1), one Docker container"]
        fastapi["FastAPI (uvicorn)<br/>HTTPS, API, static builds,<br/>background jobs, demo runs in memory"]
        renderer["Node renderer<br/>(server-side recipe pages)"]
        fastapi -- "Unix socket" --> renderer
    end

    subgraph supabase["Supabase"]
        db[("Postgres")]
        auth["Auth<br/>(password + TOTP)"]
        storage["Storage<br/>(photo CDN)"]
    end

    openrouter["OpenRouter<br/>Claude Haiku / Sonnet / Opus,<br/>web search"]
    turnstile["Cloudflare Turnstile"]

    browser -- "https://www.sinhanishant.com" --> fastapi
    browser -- "photos" --> storage
    browser -- "sign-in" --> auth
    fastapi -- "SQL (RLS on, no public API)" --> db
    fastapi -- "verify tokens (JWKS)" --> auth
    fastapi -- "AI calls" --> openrouter
    fastapi -- "verify demo / sign-in checks" --> turnstile

    subgraph deploy["Every push to main"]
        gha["GitHub Actions<br/>test, build image"] --> ecr[("Amazon ECR")]
        gha -- "SSM Run Command:<br/>pull, migrate, restart" --> fastapi
    end
```

- **One always-on server, one process.** FastAPI serves everything: the personal site at `/`,
  the recipes app and its API under `/recipes`, and HTTPS itself (Let's Encrypt via certbot).
  No cold starts or request time limits, so long AI jobs run in the background, and the demo
  can keep its runs in memory.
- **Server-rendered recipe pages.** A small Node process renders a recipe page's HTML from the
  same React components the browser runs, for fast first loads and link previews; the browser
  then takes over (hydrates) without asking the API again.
- **The database is private.** Supabase's public data API is off and every table has row-level
  security with no policies: only FastAPI reads and writes. Photos are the exception, loaded by
  the browser straight from Supabase's CDN.
- **AI behind the server.** All model calls go through OpenRouter, pinned to Anthropic, with
  prompt caching; the key never reaches the browser.
- **No stored cloud keys.** GitHub Actions signs in to AWS with OIDC, pushes one image per
  commit to ECR and deploys through Systems Manager Run Command; there is no SSH. Rollback is
  running the Deploy workflow with an older commit's SHA.
- **Monitoring:** a Route 53 health check, a certificate-expiry alarm and logs in CloudWatch.

The full design, with the reasoning behind each choice, is in [docs/spec-v1.md §2](docs/spec-v1.md#2-architecture).

## How it's built

- `api/`: FastAPI. It serves the API, both front ends and the server-rendered recipe pages.
- `web/`: the recipes app, React 19 + React Router + Tailwind v4, built with Vite. Fonts (Inter,
  Plus Jakarta Sans) are self-hosted.
- `site/`: the personal site at `/`, a static Vite + React build.
- `supabase/`: Postgres schema migrations; Supabase also does Auth and photo storage.
- `ops/` and `infra/`: the server (a Docker image on Lightsail, HTTPS, certbot) and its AWS
  setup; see [ops/README.md](ops/README.md). Every push to `main` tests, builds and deploys
  (`.github/workflows/deploy.yml`).
- `design-reference/`: the Claude Design boards the current look follows, and static snapshots
  of every page.

More: [docs/spec-v1.md](docs/spec-v1.md) (the v1 build spec) and [CONTEXT.md](CONTEXT.md) (the
domain glossary; use its terms in code and docs).

## Local development

No Docker locally: uvicorn and the Vite dev server run directly on the Mac. You need
[uv](https://docs.astral.sh/uv/) and Node.js 22.12 or later.

One-time setup:

1. Create `.env` at the repo root (it is gitignored) with values from the `recipes-dev` Supabase
   project: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`,
   `SUPABASE_DIRECT_DB_URL` and/or `SUPABASE_SESSION_POOLER_DB_URL`, plus `OPENROUTER_KEY` for
   the AI stages.
2. If your Python came from python.org, install its TLS certificates, or HTTPS calls fail with
   `CERTIFICATE_VERIFY_FAILED`: run `/Applications/Python 3.13/Install Certificates.command`.
3. `cd web && npm install` (uv installs the API's packages on first `uv run`).

Run both, each in its own terminal:

```sh
cd api && uv run uvicorn recipes_api.main:app --reload --env-file ../.env   # API on http://127.0.0.1:8000
cd web && npm run dev                                                        # app on http://localhost:5173/recipes
```

`/recipes/api/health` answers 200 when FastAPI reaches the database and 503 when it doesn't.
FastAPI uses `SUPABASE_DIRECT_DB_URL` (IPv6); set `USE_SESSION_POOLER=1`, or leave the direct
URL empty, to use `SUPABASE_SESSION_POOLER_DB_URL` (IPv4) instead.

Open http://localhost:5173/recipes. The Vite dev server proxies `/recipes/api` to uvicorn
(set `API_URL` to use another address).

To run the production build the way the server does, `cd web && npm run build`, then start
uvicorn as above and open http://127.0.0.1:8000/recipes. FastAPI serves `web/dist`
(`WEB_DIST_DIR` overrides the path). The build also makes the recipe page renderer,
`web/dist-server/main.js` (#82). Recipe pages are rendered on the server only when uvicorn knows
where it listens; to try it, start it and point uvicorn at it:

```sh
cd web && RENDERER_SOCKET=/tmp/recipes-renderer.sock NODE_ENV=production node dist-server/main.js
cd api && RENDERER_SOCKET=/tmp/recipes-renderer.sock uv run uvicorn recipes_api.main:app --env-file ../.env
```

**The demo locally** needs `OPENROUTER_KEY` and both Turnstile keys. Cloudflare's always-pass
test keys work: `TURNSTILE_SITE_KEY=1x00000000000000000000AA` and
`TURNSTILE_SECRET_KEY=1x0000000000000000000000000000000AA`. Without them,
http://localhost:5173/recipes/demo says the demo isn't available.

The personal site works the same way: `cd site && npm ci && npm run build`, then open
http://127.0.0.1:8000/. FastAPI serves `site/dist` at `/` (`SITE_DIST_DIR` overrides the path);
without a build, `/` answers 503. `cd site && npm run dev` runs it on its own.

## Kitchen sign-in

The Kitchen, where Authors work, is `/recipes/kitchen` (sign-in at `/recipes/kitchen/login`; old
`/recipes/admin/...` links redirect there). An Author signs in with their Supabase Auth account's
email and password; the Admin also needs a TOTP code (set up from a QR code on the first
sign-in). The web app gets the project URL and publishable key from `/recipes/api/auth-config`,
so `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in `.env` are all it needs.
FastAPI checks every `/recipes/api/admin/...` request itself (`api/src/recipes_api/auth.py`):
the token must verify against the project's JWKS (fetched over HTTPS, so step 2 of the setup
above matters) and belong to someone in the `authors` table who hasn't been removed, at `aal2`
for the Admin and `aal1` for other Authors. No token: 401; anyone else, a removed Author, or the
Admin without TOTP: 403. Another Author's Recipe answers 404 to all but the Admin.

**CAPTCHA (Cloudflare Turnstile):** optional. With `TURNSTILE_SITE_KEY` set, `auth-config` also
gives `turnstileSiteKey`, and the sign-in and forgot-password forms show the Turnstile widget
(managed mode) and send its token to Supabase Auth, which checks it when CAPTCHA is on for the
project. Unset (recipes-dev, local development), there is no widget, no Cloudflare script and no
token. To try the widget locally, put Cloudflare's always-pass test site key in `.env`:
`TURNSTILE_SITE_KEY=1x00000000000000000000AA`. Its dummy token passes only because CAPTCHA is
off on recipes-dev; never turn CAPTCHA on there with Cloudflare's test secret. Production setup:
`ops/README.md`, "Turnstile (CAPTCHA on sign-in)".

`api/tests/test_auth_supabase.py` checks this against recipes-dev with a throwaway user it
creates with `SUPABASE_SECRET_KEY` and deletes at the end.

## Database migrations

The schema lives in `supabase/migrations/`, applied with the
[Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started) (no
project linking, no access token). Apply them to `recipes-dev` first; the deploy applies the
same files to production from the image (spec §14, `ops/migrate.sh`).

```sh
supabase migration new <what_it_does>     # a new, timestamped file; never edit an applied one
supabase/apply-migrations.sh --dry-run    # what would be applied to recipes-dev (reads .env)
supabase/apply-migrations.sh              # apply them
```

`SUPABASE_CLI=<path>` points the script at a CLI that isn't on `PATH`. Every table gets row-level
security with no policies, and `anon` and `authenticated` get no privileges: only FastAPI reads
and writes.

Checks:

```sh
cd api && uv run pytest && uv run mypy     # database tests use recipes-dev from .env, or skip
cd web && npm test && npm run lint && npm run build
cd site && npm run lint && npm run build
```
