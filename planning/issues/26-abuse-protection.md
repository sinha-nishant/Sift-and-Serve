# How are the public and AI-backed routes protected from abuse?

Type: grilling
Status: resolved
Blocked by: 19

## Question

Decide:

- Rate limits for Reader routes (per IP), the publish and Admin routes (Author only, behind sign-in), and where they're enforced: FastAPI, which is the only thing in front of the site now; no Vercel, no web server. The Lightsail firewall only filters ports.
- Bot handling for a small always-on server: what happens under a traffic spike.
- Limits that will later cover the Reader chat: per-IP or per-session message caps, a daily spend cap, and what Readers see when a cap is hit. Recorded now so v1 doesn't block it; the chat itself is a later effort.

## Comments

**2026-12-06, round 1 (Author).** A1–A5 agreed as recommended:
- **A1:** about 60 API requests a minute per IP, enforced in FastAPI, with 429 beyond.
- **A2:** publishing capped at about 10 runs an hour.
- **A3:** Supabase Auth's sign-in limits plus TOTP.
- **A4:** large floods are an accepted v1 risk, caught by the CPU alarm, with a CDN as the later fix.
- **A5:** uploads over 20 MB are rejected early, and only the Author can upload.

A6, for the future Reader chat, is **set to 30 messages per IP a day**, plus an app-level daily spend cap and a plain message when a cap is hit. Not built in v1.

## Answer

Everything is enforced in FastAPI, which is the only thing in front of the site:
- **Readers:** about 60 API requests a minute per IP, with 429 beyond. Static files and photos aren't counted; photos come from Supabase.
- **Admin:**
  - Sign-in is required: Supabase Auth's own attempt limits plus TOTP.
  - Publishing is capped at about 10 runs an hour.
  - Uploads come from the Author only and are rejected over 20 MB before the body is read.
- **Floods:** large or distributed floods are an accepted v1 risk. The Lightsail CPU-credit alarm flags them, and a CDN in front is the later fix.
- **Future Reader chat** (not built in v1):
  - 30 messages per IP a day.
  - An app-level daily spend cap on top of the Gateway's monthly budget.
  - A plain message when a cap is hit.
