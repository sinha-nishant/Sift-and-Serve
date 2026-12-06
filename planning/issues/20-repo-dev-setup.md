# How are the repo, local development and deploys set up?

Type: grilling
Status: resolved
Blocked by: 19

## Question

Decide:

- The monorepo layout (React app, FastAPI app, shared types?) and the GitHub repo name and visibility.
- Local development: running FastAPI and the React dev server together, which Supabase project local dev uses, the `.env` contents and gitignore, and the python.org Python TLS fix.
- Testing before release now that Vercel preview URLs are gone: a staging instance, a second port on the same box, or local only.
- The deploy path from GitHub to Lightsail, picked from the research options.
- The personal site (`baking-streak`, not under git): put it under git, and decide how its static build reaches the Lightsail server, which serves it at `/`. Retire the Vercel project after the `www` DNS switch.
- Monorepo vs separate repos: the Author asked. **Decided 2026-12-06 by the Author: one monorepo** with `api/` (FastAPI), `web/` (React recipes app) and `site/` (the personal site). One server and one FastAPI app serve all three.
- The tracker's move from `.scratch/` to GitHub Issues.

## Comments

**2026-12-06, round 1 (Author).**
- R1: a private GitHub repo named **Recipes**.
- R2: a second free Supabase project, `recipes-dev`, for local development.
- R3: test locally only, with no staging. Roll back by deploying the previous commit.
- R4: **(b) GitHub Actions deploys on push.** The SSH deploy key is stored as a GitHub secret, and the Lightsail firewall must allow SSH from GitHub's runner IP ranges (or the deploy uses another reachable method; see the research file). The deploy script still waits for running publishes.
- R5: Supabase CLI migrations in the repo, applied by the deploy before the restart and tested on `recipes-dev` first.
- R6: move the tracker to GitHub Issues when the repo is created.

## Answer

- **Repo:** one private GitHub monorepo named **Recipes**:
  - `api/`: FastAPI, which serves everything.
  - `web/`: the React recipes app, built to `web/dist`.
  - `site/`: the personal site, moved from the `baking-streak` folder, which isn't under git, and built to `site/dist`.
- **Local development:**
  - The Vite dev server proxies `/recipes/api` to a local uvicorn.
  - A second free Supabase project, `recipes-dev`.
  - `.env` is gitignored.
  - Fix python.org Python's TLS certificates (`Install Certificates.command`).
- **Releases:**
  - No staging; testing is local.
  - GitHub Actions deploys on every push to `main`: it SSHes to the server with a deploy key kept as a GitHub secret, and the Lightsail firewall allows SSH from GitHub's runner ranges.
  - The deploy script: pull, build `web` and `site` on the server (fine at 2 GB), install `api` packages, apply Supabase CLI migrations, wait up to about 3 min for running publishes, then restart.
  - Rollback means deploying the previous commit.
- **Migrations:** Supabase CLI format in the repo, tested on `recipes-dev` first.
- **Cut-over:**
  1. Point `www` DNS (A/AAAA) at the Lightsail static IP once the server serves both sites.
  2. Then retire the Vercel project `baking-streak` (the Author does this).
- **Tracker:** moves from `.scratch/` to GitHub Issues when the repo is created.
