# Recipes

A personal baking-recipe site served at https://www.sinhanishant.com/recipes.

- [docs/spec-v1.md](docs/spec-v1.md): the v1 build spec.
- [CONTEXT.md](CONTEXT.md): the domain glossary. Use its terms in code and docs.

Layout: `api/` (FastAPI, serves everything), `web/` (React recipes app), `site/` (the personal site, not moved in yet), `ops/` (the server: Docker image, HTTPS, certbot; see [ops/README.md](ops/README.md)).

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
cd api && uv run uvicorn recipes_api.main:app --reload    # API on http://127.0.0.1:8000
cd web && npm run dev                                      # app on http://localhost:5173/recipes
```

Open http://localhost:5173/recipes. The Vite dev server proxies `/recipes/api` to uvicorn
(set `API_URL` to use another address).

To run the production build the way the server does, `cd web && npm run build`, then start
uvicorn as above and open http://127.0.0.1:8000/recipes. FastAPI serves `web/dist`
(`WEB_DIST_DIR` overrides the path).

Checks:

```sh
cd api && uv run pytest && uv run mypy
cd web && npm test && npm run lint && npm run build
```
