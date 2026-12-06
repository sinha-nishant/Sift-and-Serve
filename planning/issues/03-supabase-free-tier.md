# What do Supabase's free-tier limits and auth options mean for us?

Type: research
Status: resolved
Blocked by: 

## Question

Supabase free tier: Postgres size, Storage size/bandwidth/file-size limits, project pausing after inactivity (and how to avoid/handle it for a low-traffic site), number of projects. Auth: how to restrict to a single Author (disable sign-ups, email/password vs magic link vs OAuth), and how a FastAPI backend verifies a Supabase session (JWT verification, JWKS/secret). Row Level Security implications if the frontend reads public recipes directly vs through FastAPI.

## Answer

- **Limits (Free):** 2 active projects (a `recipes` project already exists, ES256 keys, one slot left); 500 MB Postgres per project (ample for text); 1 GB Storage, 50 MB max file, 5 GB + 5 GB cached egress; **no image transformations** (resize at publish time); **no automatic backups**; 1-day logs.
- **Pausing:** projects with low DB activity over 7 days get paused. There is a warning email first, and restore is possible from the dashboard for 90 days. Only Pro removes pausing. Mitigation: a daily scheduled job that runs a real DB query (Vercel cron or GitHub Actions), plus a graceful "unavailable" state in the frontend.
- **Single Author:** turn off "Allow new users to sign up" and create the Author user by hand. Use **email + password**, because magic links rely on built-in SMTP (team-only addresses, 2 emails/h, best-effort). OAuth works but is unnecessary. FastAPI also enforces `sub == AUTHOR_USER_ID`.
- **FastAPI verification:** read the `Authorization: Bearer` token and verify it locally against `https://<ref>.supabase.co/auth/v1/.well-known/jwks.json`. Check ES256, `iss` = `https://<ref>.supabase.co/auth/v1`, `aud` = `authenticated`, and `exp`. Use PyJWT `PyJWKClient` or supabase-py `auth.get_claims`. Don't use the legacy HS256 secret. The secret key bypasses RLS and stays server-side.
- **RLS:** if Readers read directly with the publishable key, enable RLS with an `anon` select-only policy on published Recipes. Otherwise, route everything through FastAPI and turn off Data API auto-exposure. Recipe photos go in a public bucket.

[findings](../research/supabase-free-tier.md)
