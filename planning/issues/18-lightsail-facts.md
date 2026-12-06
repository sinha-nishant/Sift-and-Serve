# What do Lightsail and Supabase offer for running the recipes server?

Type: research
Status: resolved
Blocked by: 

## Question

Gather the facts the hosting decision waits on, from AWS and Supabase docs, for us-east-1:

- Lightsail **instance** plans (price, RAM, CPU, included transfer) vs the Lightsail **container service**. Which is the smallest that comfortably runs FastAPI, serves the React build, and holds a 76 s streamed AI call while other requests continue?
- Static IP, IPv6 support, firewall, snapshots (price, automatic), and OS options.
- TLS options: Let's Encrypt on the box, a Lightsail load balancer certificate, or a Lightsail distribution. Price and renewal for each.
- Reaching Supabase from Lightsail: the direct Postgres connection is IPv6-only unless the IPv4 add-on is bought (confirm). Can a Lightsail instance use IPv6 outbound, or must FastAPI use the Supavisor pooler (session vs transaction mode)?
- Deploying from GitHub to Lightsail: GitHub Actions over SSH, the container service's image push, or another documented way.
- Vercel external rewrites from `baking-streak` to a non-Vercel origin: required headers, whether streamed responses pass through without buffering (the future Reader chat needs this), timeouts, caching opt-in.

Write findings to `research/lightsail-hosting.md`.

## Answer

Full findings: [research/lightsail-hosting.md](../research/lightsail-hosting.md). Items marked unconfirmed there need a quick test.

- **Plans:** the smallest instance that fits is **$7/month dual-stack** (1 GB, 2 burstable vCPU at a 10% baseline, 2 TB transfer). **$12** (2 GB, 20% baseline) gives headroom. Container service: Micro $10 (1 GB, 0.25 vCPU), Small $15. Its timeouts and streaming behaviour are undocumented. IPv6-only plans are $2 cheaper but probably unreachable from Vercel and GitHub Actions, which are IPv4-only.
- **Extras:**
  - A static IP is free while attached.
  - IPv6 is on by default.
  - The firewall has separate IPv4 and IPv6 rule sets, and outbound traffic is open.
  - Snapshots cost $0.05/GB-month. Automatic daily snapshots keep the last 7.
  - OS images include Ubuntu 24, Debian 12/13 and Amazon Linux 2023.
- **TLS options:**
  - Let's Encrypt with Certbot on the box: free, auto-renews, needs an A record at Squarespace.
  - Lightsail load balancer: $18/month, managed certificate.
  - Lightsail distribution: $2.50/month, `cloudfront.net` HTTPS.
- **Supabase:** confirmed that the direct connection is IPv6-only on Free. The IPv4 add-on (~$4/month) needs Pro. A dual-stack Lightsail instance can reach IPv6 outbound, so FastAPI can use the **direct connection**, which Supabase recommends for VMs. The Supavisor **session** pooler (IPv4) is the fallback. Transaction mode needs prepared statements turned off.
- **Deploy options:**
  - GitHub Actions over SSH (port 22 must be open to GitHub's IP ranges).
  - A pull-based script on the box.
  - CodeDeploy + CodePipeline (AWS-documented, heavy).
  - Container image push plus a deployment (container service only).
- **Vercel rewrite:**
  - Adds `x-forwarded-*` and `x-real-ip` headers.
  - Has an origin-secret pattern using a `routes` header transform.
  - Has a 120 s proxied timeout.
  - `baking-streak` needs `x-vercel-enable-rewrite-caching: 1` to cache.
  - **Whether streamed responses pass through unbuffered is undocumented. Test it before building the Reader chat.** v1 does not depend on streaming, because publishes run in the background and the browser polls.
