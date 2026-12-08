# Recipes

A personal baking-recipe site served at https://www.sinhanishant.com/recipes.

- [docs/spec-v1.md](docs/spec-v1.md): the v1 build spec.
- [CONTEXT.md](CONTEXT.md): the domain glossary. Use its terms in code and docs.

Layout: `api/` (FastAPI, serves everything), `web/` (React recipes app), `site/` (the personal site at `/`, a static Vite + React build), `ops/` (the server: Docker image, HTTPS, certbot; see [ops/README.md](ops/README.md)).

## Local development

No Docker locally: uvicorn and the Vite dev server run directly on the Mac. You need
[uv](https://docs.astral.sh/uv/) and Node.js 22.12 or later.

One-time setup:

1. `cp .env.example .env` and fill it in from the `recipes-dev` Supabase project. `.env` is gitignored.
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

The personal site works the same way: `cd site && npm ci && npm run build`, then open
http://127.0.0.1:8000/. FastAPI serves `site/dist` at `/` (`SITE_DIST_DIR` overrides the path);
without a build, `/` answers 503. `cd site && npm run dev` runs it on its own.

## Admin sign-in

The Admin area is `/recipes/admin` (sign-in at `/recipes/admin/login`): the Author's Supabase
Auth account, email and password, then a TOTP code (set up from a QR code on the first sign-in).
The web app gets the project URL and publishable key from `/recipes/api/auth-config`, so
`SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `AUTHOR_USER_ID` in `.env` are all it needs.
FastAPI checks every `/recipes/api/admin/...` request itself (`api/src/recipes_api/auth.py`):
the token must verify against the project's JWKS (fetched over HTTPS, so step 2 of the setup
above matters) and be the Author's at `aal2`. No token: 401; another user, or no TOTP yet: 403.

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
