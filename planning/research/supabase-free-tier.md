# Supabase free tier and auth: what they mean for Recipes v1

Researched 2026-12-05 for [ticket 03](../issues/03-supabase-free-tier.md). Sources are Supabase's own pricing page and docs (read through the Supabase docs search MCP and by fetching the pages), plus read-only checks on the user's Supabase account.

## Current account state (read-only check)

- One organization ("Nishant's Org") with **one project already: `recipes`** (ref `zdbkzdkcyvtqewrqpjzt`, us-east-1, Postgres 17, status ACTIVE_HEALTHY, created 2026-12-05). So the free allowance of 2 active projects has one slot left, and v1 can use this project.
- That project's public JWKS (`https://zdbkzdkcyvtqewrqpjzt.supabase.co/auth/v1/.well-known/jwks.json`) serves one **ES256** (EC P-256) key. That means it already uses asymmetric signing keys, which is the setup the docs recommend for verifying tokens in a backend.

## Free plan limits

From [supabase.com/pricing](https://supabase.com/pricing):

| Resource | Free plan |
|---|---|
| Active projects | 2 |
| Database size | 500 MB per project |
| Egress | 5 GB (plus 5 GB cached egress) |
| File storage | 1 GB |
| Max file upload | 50 MB |
| Auth MAUs | 50,000 |
| Edge Function invocations | 500,000 |
| Image transformations | **Not included** |
| Backups | **No automatic backups** |
| Log retention | 1 day |
| Inactivity | Paused after 1 week of inactivity |

The file-size limit is confirmed in [Storage limits](https://supabase.com/docs/guides/storage/uploads/file-limits): on Free, the global limit "can't exceed 50 MB". Per-bucket limits (size and MIME types) can be set lower.

What this means for us:
- **500 MB of Postgres is plenty.** Recipes plus two Revisions each are text, a few KB per Recipe.
- **Photos are the pressure point: 1 GB stored and 5 GB+5 GB egress a month, with no server-side image transformations.** Resizing and thumbnails have to happen at publish time (in the browser or in FastAPI) before upload. Long `cache-control` values and Smart CDN reduce egress ([Storage optimizations](https://supabase.com/docs/guides/storage/production/scaling)). This feeds the map's "Photo handling" gap.
- **No automatic backups**, so we need our own (for example a scheduled `pg_dump`, or a git-tracked export). This is a new open question.

## Project pausing

From [Project Pausing](https://supabase.com/docs/guides/platform/free-project-pausing):
- Free projects with "low activity over a 7-day period" are paused. Activity means **user database activity**. In the docs' words, "a few user requests to the database each day over the previous week" is typically enough.
- The owner gets a warning email about a week before the pause and a confirmation email afterwards. Visiting the dashboard or making API calls prevents the pause.
- A paused project can be restored from the dashboard for **90 days**, with data and config intact. After that, the in-dashboard restore is no longer available.
- The only official way to stop pausing for good is upgrading to Pro. That is off the table under "free plans only".

Ways to handle it on a low-traffic personal site (our design, not Supabase guidance):
1. **Scheduled keep-alive:** a cron job that runs a real DB query at least daily, for example a `GET /rest/v1/recipes?select=id&limit=1` with the publishable key, or a FastAPI `/healthz` route that runs `select 1 from recipes limit 1`. Hosting options are a Vercel cron job or a GitHub Actions `schedule` workflow. Check the free-plan cron limits of whichever we choose. The job must touch the database, because a static page hit does not count.
2. **Rely on Reader traffic plus the warning email.** This is fragile: if the site is paused, Readers see errors until the Author resumes it by hand.
3. **Graceful degradation:** the frontend shows a friendly "temporarily unavailable" state when Supabase returns errors.

Recommendation: do 1 and 3.

## Restricting sign-in to the single Author

- **Disable sign-ups.** Under Auth, General configuration, turn off **"Allow new users to sign up"**. The docs say that when it's disabled, "only existing users can sign in" ([General configuration](https://supabase.com/docs/guides/auth/general-configuration)). Create the Author's user once, from the dashboard or with the admin API, before or while signups are off. A stricter alternative is the [Before User Created hook](https://supabase.com/docs/guides/auth/auth-hooks/before-user-created-hook), which can reject any signup.
- **Email + password** (recommended): no outgoing email after the Author user exists, so it isn't affected by the SMTP limits below.
- **Magic link / OTP:** works, but depends on email. The built-in SMTP sends **only to addresses on the project's team** and is capped at **2 emails/hour**. It is "best-effort", with no SLA, and the docs urge custom SMTP for production ([Auth SMTP](https://supabase.com/docs/guides/auth/auth-smtp), [Rate limits](https://supabase.com/docs/guides/auth/rate-limits)). If the Author is the project owner, magic links would technically reach them, but sign-in would break when delivery fails.
- **OAuth (e.g. GitHub/Google):** possible, but it needs a provider app to be configured, and with signups disabled the Author's identity must already exist. It's more setup than we need for one user.
- **Defense in depth:** besides disabling signups, FastAPI should also check that the token's `sub` equals a configured `AUTHOR_USER_ID`, so a stray account can never publish.

## How FastAPI verifies a Supabase session

From [JWTs](https://supabase.com/docs/guides/auth/jwts), [Signing keys](https://supabase.com/docs/guides/auth/signing-keys) and [OAuth flows: token validation](https://supabase.com/docs/guides/auth/oauth-server/oauth-flows):
- The frontend (supabase-js) signs in and sends `Authorization: Bearer <access_token>` to FastAPI.
- FastAPI verifies the token **locally against the project JWKS** at `https://<ref>.supabase.co/auth/v1/.well-known/jwks.json`. It checks the signature (ES256), `iss` = `https://<ref>.supabase.co/auth/v1`, `aud` = `authenticated` and `exp`, then authorizes on `sub`.
- Python options:
  - PyJWT's `PyJWKClient` plus `jwt.decode(..., algorithms=["ES256"], audience="authenticated", issuer=...)`. A generic library, as the docs recommend: "rely on … high-quality JWT verification libraries for your language."
  - `supabase-py`'s `auth.get_claims(jwt=...)`, which verifies against the JWKS ([reference](https://supabase.com/docs/reference/python/auth-getclaims)).
- JWKS caching: Supabase's edge caches the endpoint for 10 minutes. Don't cache it much longer in the app, or key rotation and revocation get harder.
- **Avoid the legacy HS256 shared secret.** Supabase "strongly recommend[s] against" verifying with it. The fallback for HS256 projects is calling `GET /auth/v1/user`, which is slower. Our project already uses ES256, so neither applies.
- **API keys:** the publishable key is safe in the frontend with RLS on. The secret (or service_role) key **bypasses RLS** and must stay in FastAPI's environment only ([Securing data](https://supabase.com/docs/guides/database/secure-data)).

## RLS: Readers reading directly vs through FastAPI

- Any table reachable through the Data API with the publishable key needs RLS enabled ([Securing data](https://supabase.com/docs/guides/database/secure-data)).
- On existing projects, new `public` tables are **automatically granted** to `anon`/`authenticated` (select/insert/update/delete) unless "Automatically expose new tables" is turned off. Supabase is moving to opt-in exposure, and defaults depend on project creation date ([Securing your API](https://supabase.com/docs/guides/api/securing-your-api)). Check the `recipes` project's default privileges when writing the first migration rather than assuming.
- **Option A: Readers read directly from Supabase** (supabase-js with the publishable key). Enable RLS on every table. Add a `select` policy for `anon` limited to published Recipes. Add no insert/update/delete policies for `anon`. Writes go through FastAPI using the secret key, or use `authenticated` policies tied to the Author's uid. Pros: fewer FastAPI hops, and Reader reads keep the DB "active". Cons: the schema is effectively a public API.
- **Option B: All reads go through FastAPI.** Turn off auto-exposure, or revoke `anon` grants, or disable the Data API entirely. FastAPI connects with the secret key or a direct Postgres connection. Pros: one place for access logic. Cons: every Reader request goes through a Python function.
- Storage needs the same decision: a **public bucket** for recipe photos (reads need no policy, served via CDN) with uploads limited to FastAPI or to the Author.

## Open questions surfaced

1. **Backups:** Free has no automatic backups. Do we need our own scheduled `pg_dump`/export, and where does it live?
2. **Keep-alive host:** which scheduler (Vercel cron or GitHub Actions) runs the daily DB ping within free limits?
3. **Read path:** Option A (direct Supabase reads with RLS) or Option B (everything through FastAPI)? This affects the data model and the API design.
4. **Image pipeline:** with no image transformations on Free, where do resizing and thumbnails happen (browser before upload, or FastAPI)? Adds to "Photo handling".
5. **Data API exposure default** of the existing `recipes` project: check it, and decide whether to turn off auto-expose.
