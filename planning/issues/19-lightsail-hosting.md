# How is the Lightsail server set up, and how does www.sinhanishant.com/recipes reach it?

Type: grilling
Status: resolved
Blocked by: 18

## Question

Decide, using the Lightsail research:

- Instance or container service, and the plan size.
- The origin hostname (for example a `recipes-origin` subdomain; DNS at Squarespace) and how TLS is handled.
- The `baking-streak` rewrite: `/recipes/:path*` to the origin, and how the origin hostname is kept from serving duplicate content.
- What serves the React build: FastAPI's static files or a web server (Caddy or nginx) in front of FastAPI.
- The process manager, and how a publish's background task survives a deploy or restart (or doesn't, and the rerun-on-reopen covers it).
- Where secrets live on the box (Supabase service key, AI Gateway key) and who can SSH in.
- Region us-east-1 is decided (next to the Supabase project).

## Comments

**2026-12-06, round 1 (Author).** H1: **the $12 plan** (2 GB, 2 burstable vCPUs at a 20% baseline, dual-stack), chosen after seeing the tradeoffs against $7. With 2 GB the React build can run on the server, a swap file is optional, and there's headroom for photo resizing during a deploy. H2–H7 are awaiting answers: origin hostname and Caddy TLS, Caddy serving React and proxying `/api`, the Vercel secret header, systemd, Supabase direct connection over IPv6, `.env` and SSH-key-only access.

**2026-12-06, round 2 (Author).**
- H5 agreed: systemd. The Author asked how an interrupted publish is tracked; proposal sent: per-stage status and heartbeat rows in the Draft, a sweep at startup, and deploys that wait for running publishes.
- H6 agreed, conditional on the free plan supporting it. The Lightsail research confirmed the direct connection is available on Free (IPv6-only), and the dual-stack instance has IPv6, so the condition holds.
- H7 agreed: `.env` readable only by the app's user, SSH by key only.
- H2: the site must live at www.sinhanishant.com/recipes. Clarification sent: the origin hostname is hidden behind the rewrite, and Readers never see it.
- H3: the Author asked why Caddy is needed. Explanation and a no-Caddy alternative sent.

**2026-12-06, round 3 (Author).**
- H5 agreed: a stage-state row per Draft stage (`waiting`/`running`/`done`/`failed`, started and last-progress times), the 60 s rule, a startup sweep that marks `running` stages interrupted, and deploys that wait up to about 3 min for running stages.
- H2: **"remove this site from Vercel entirely."** No Vercel rewrite. Consequence sent to the Author for confirmation: `/recipes` can only be a path on `www` if `www` itself is served from Lightsail, so the personal site (`baking-streak`) would move to Lightsail too, and `www`'s DNS at Squarespace would point to the Lightsail static IP.
- H3: the Author asked how React is served. Explanation sent.

**2026-12-06, round 4 (Author).** H2 agreed: `www` moves to Lightsail, the personal site included; the AI Gateway stays. H3: **FastAPI does Caddy's jobs** (no separate web server). The Author also asked whether a monorepo suits Lightsail; answered on the repo ticket.

## Answer

- **Server:** one Lightsail **$12 instance** in us-east-1: 2 GB, 2 burstable vCPUs at a 20% baseline, dual-stack, static IP.
- **Domain:**
  - `www.sinhanishant.com` points at the static IP, using A and AAAA records at the DNS host. Nothing is served by Vercel: there's no rewrite, no hidden origin hostname and no secret header.
  - The bare `sinhanishant.com` keeps Squarespace's 301 to `www`.
  - The Vercel project `baking-streak` is retired once the server is live, a step the Author does.
  - The Vercel **AI Gateway** stays, as an API FastAPI calls.
- **One FastAPI app serves everything:**
  - `/`: the personal site's static build (moved from `baking-streak`).
  - `/recipes/api/...`: the API.
  - `/recipes/assets/...`: hashed React files, cached for a year.
  - Any other `/recipes/...` path: the React `index.html`, never cached. Recipe pages get their meta tags filled in by FastAPI (see the sharing ticket).
- **HTTPS without a web server:**
  - Uvicorn listens on 443 with a Let's Encrypt certificate and on 80 for HTTP→HTTPS redirects.
  - systemd grants permission to bind those ports (`AmbientCapabilities=CAP_NET_BIND_SERVICE`), so nothing runs as root.
  - Certbot uses **webroot** mode: FastAPI serves `/.well-known/acme-challenge/` from a folder.
  - A certbot deploy hook restarts FastAPI after each renewal, about every 60 days. The restart follows the deploy rule below.
- **Accepted consequences** of no separate web server:
  - Any FastAPI restart (deploy, renewal, crash) briefly takes down both sites, the static pages included.
  - Static files share FastAPI's workers with API requests.
  - Certificate renewal depends on the hook working, so the operations ticket must monitor expiry.
- **Process and restarts:**
  - systemd runs FastAPI and restarts it on crash.
  - Each Draft stage has a state row (`waiting`, `running`, `done`, `failed`) with its started and last-progress times.
  - The 60 s rule, plus a startup sweep that marks `running` stages interrupted.
  - Deploys and renewal restarts wait up to about 3 min for running stages.
- **Database:** Supabase's direct connection over IPv6, confirmed available on the free plan. The session pooler is the fallback.
- **Secrets:** an `.env` file readable only by the app's user. SSH by the Author's key only.
