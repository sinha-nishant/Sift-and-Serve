# Research: running the recipes server on Lightsail (us-east-1)

Ticket: [18-lightsail-facts](../issues/18-lightsail-facts.md)
Researched: 2026-12-06. Sources: AWS docs and pricing pages, Supabase docs, Vercel docs. Read-only research. No cloud resource was created or changed.

Facts marked **(unconfirmed)** were not found in a primary source.

## 1. Instance plans vs the container service

### Instance plans (Linux, General Purpose)

All plans have 2 vCPUs up to the $44 plan. The vCPUs are burstable. Each plan has a CPU **baseline**. Above the baseline, the instance spends burst credits. The baselines below are per vCPU and are the same for IPv6-only plans.

| Dual-stack (public IPv4 + IPv6) | IPv6-only | RAM | SSD | Transfer | CPU baseline |
| --- | --- | --- | --- | --- | --- |
| $5 | $3.50 | 0.5 GB | 20 GB | 1 TB | 5% |
| **$7** | $5 | 1 GB | 40 GB | 2 TB | 10% |
| **$12** | $10 | 2 GB | 60 GB | 3 TB | 20% |
| $24 | $20 | 4 GB | 80 GB | 4 TB | 20% |

Sources: [Lightsail pricing](https://aws.amazon.com/lightsail/pricing/), [Baseline CPU performance](https://docs.aws.amazon.com/lightsail/latest/userguide/baseline-cpu-performance.html).

- Billing is hourly, up to the monthly price. ([Instance bundles](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html))
- Inbound and outbound traffic both count toward the transfer allowance. Only outbound traffic beyond the allowance is charged. The pricing page's example uses $0.09/GB. ([Pricing](https://aws.amazon.com/lightsail/pricing/))
- Burst credits work like this: the $7 plan earns 6 burst minutes per hour, and at 100% CPU it spends them at 100%. ([CPU burst capacity](https://docs.aws.amazon.com/lightsail/latest/userguide/monitoring-cpu-burst-capacity.html))
- You upsize by taking a snapshot and creating a larger instance from it. ([Burst page](https://docs.aws.amazon.com/lightsail/latest/userguide/identifying-instance-burst.html))
- **Free trial:** AWS sources disagree. The console help panel says the $5, $7 and $12 Linux plans are free for one month (750 hours). ([Instance plans help](https://docs.aws.amazon.com/help-panel/lightsail/latest/console/INSTANCE_CREATE_SIZE.html)) A campaign page says "3 months free". ([AWS campaign](https://aws.amazon.com/campaigns/aws-cloudserver/)) **(unconfirmed which applies to this account)**

### Container service (us-east-1)

| Power | Price/month per node | vCPU | RAM |
| --- | --- | --- | --- |
| Nano | $7 | 0.25 (shared) | 512 MB |
| Micro | $10 | 0.25 (shared) | 1 GB |
| Small | $15 | 0.5 (shared) | 1 GB |
| Medium | $40 | 1 | 2 GB |

- Each service includes 500 GB of transfer per month. Overage starts at $0.09/GB. ([Pricing](https://aws.amazon.com/lightsail/pricing/))
- The price is power × scale. It runs whether or not traffic arrives. There is no autoscaling and no scale-to-zero. ([AWS skill "deploying-containers-to-amazon-lightsail"](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-container-services.html))
- The service comes with a managed HTTPS URL at `https://<name>.<guid>.us-east-1.cs.amazonlightsail.com`. Its built-in load balancer talks HTTP to the container. The public endpoint is HTTPS only. ([Container deployments](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-container-services-deployments.html))
- Environment values are stored in the deployment spec. Anyone who can call `get-container-service-deployments` can read them, and there is no separate secrets mechanism. (Same skill.)
- **(unconfirmed)** No doc found that states the container service's request or idle timeout, or whether it buffers streamed responses.
- **(unconfirmed)** No doc found that says whether containers have outbound IPv6.

### What fits this app

The FastAPI process mostly waits on network I/O. During a publish it waits up to ~76 s for the Gateway, and the async server keeps handling other requests meanwhile. The React build is static files served by nginx or by FastAPI. Builds run in CI, not on the box.

- **Smallest plausible instance: the $7 dual-stack plan** (1 GB, 2 vCPU, 10% baseline). A small FastAPI app plus nginx fits in 1 GB. This is an estimate, not a documented figure.
- **The $12 plan** (2 GB, 20% baseline) leaves headroom. It doubles the CPU baseline, which matters if Docker builds or `pip install` ever run on the box.
- **The $5 plan (0.5 GB) is tight.** **(unconfirmed)** It may need swap once the OS, nginx, uvicorn workers and the deploy step run together.
- **Container Micro ($10)** has 1 GB of RAM but only a quarter of a shared vCPU. It costs more than the $7 instance, and its timeout and streaming behaviour are undocumented.
- **IPv6-only plans** ($5 for 1 GB) are cheaper, but see section 4. Vercel and GitHub Actions are IPv4-only.

## 2. Static IP, IPv6, firewall, snapshots, OS

- **Static IP:** free while attached to an instance. It costs $0.005/hour if left unattached for more than an hour. It cannot be attached to IPv6-only instances. The limit is 5 per account. Without one, the public IP changes on every stop/start. ([Billing FAQ](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-frequently-asked-questions-faq-billing-and-account-management.html), [Static IPs](https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-static-ip-addresses-in-amazon-lightsail.html), [FAQ](https://aws.amazon.com/lightsail/faq/))
- **IPv6:** on by default for instances created after 2021-01-12. A dual-stack instance "can communicate over IPv4 and IPv6". The IPv6 address is public, assigned automatically, and kept across stop/start. ([Enable/disable IPv6](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-enable-disable-ipv6.html), [IP addresses](https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-public-ip-and-private-ip-addresses-in-amazon-lightsail.html))
- **Firewall:** inbound rules are per protocol and port, with separate IPv4 and IPv6 rule sets. A rule can be restricted to source IPs or CIDRs, up to 60 per set through the API. All outbound traffic is allowed and cannot be filtered by the firewall. ([Firewalls](https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-firewall-and-port-mappings-in-amazon-lightsail.html), [Protocols and ports](https://docs.aws.amazon.com/help-panel/lightsail/latest/console/INSTANCE_NETWORKING_FIREWALL_APPLICATION_LAYER_PROTOCOL_TYPES.html))
- **Snapshots:** $0.05 per GB-month. ([Pricing](https://aws.amazon.com/lightsail/pricing/)) Automatic snapshots are free to turn on, and you pay only for the storage. They run daily at a time you choose. Only the latest 7 are kept, and they are deleted with the instance unless you copy them to manual snapshots. ([Snapshots](https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-snapshots-in-amazon-lightsail.html), [Keep automatic snapshots](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-keeping-automatic-snapshots.html), [FAQ](https://aws.amazon.com/lightsail/faq/))
- **OS images:** Amazon Linux 2023 and 2, Ubuntu (24, 22, 20), Debian (13, 12, 11), FreeBSD, openSUSE, CentOS/AlmaLinux. There are also app blueprints such as Nginx, Node.js, Django and LAMP. ([Update management](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-update-management.html), [IPv6-only blueprints](https://docs.aws.amazon.com/lightsail/latest/userguide/ipv6-only-blueprints.html))

## 3. TLS options

The browser never talks to Lightsail directly. It talks to `www.sinhanishant.com` on Vercel, which proxies to the origin. So the origin only needs a certificate that Vercel's proxy trusts. That can be a hostname under sinhanishant.com, or an AWS-provided default hostname.

| Option | Price | Renewal | Notes |
| --- | --- | --- | --- |
| **Let's Encrypt + Certbot on the instance** | Free | 90-day certificates. A snap-installed Certbot sets up a systemd timer or cron job for renewal. The standalone method needs nginx stopped and started around the renewal (a hook), or you use the nginx plugin. | The hostname must resolve to the instance, for example an A record such as `recipes-origin.sinhanishant.com` → static IP at Squarespace DNS. Uses HTTP-01 on port 80, or DNS-01 TXT records for wildcards. ([re:Post: Let's Encrypt on non-Bitnami Lightsail](https://repost.aws/knowledge-center/lightsail-standard-ssl-certificate), [Nginx + Certbot tutorial](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-using-lets-encrypt-certificates-with-nginx.html), [LAMP tutorial: "Renew … every 90 days"](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-lets-encrypt-certbot-lamp-lightsail.html)) |
| **Lightsail load balancer certificate** | Load balancer $18/month. The certificate is free. | AWS manages renewals. | Validated by CNAME records added at the DNS host. Up to 10 certificates per account, 2 per load balancer. ([Load balancer features](https://aws.amazon.com/lightsail/features/load-balancing/), [Pricing](https://aws.amazon.com/lightsail/pricing/), [CreateLoadBalancerTlsCertificate](https://docs.aws.amazon.com/sdk-for-kotlin/api/latest/lightsail/aws.sdk.kotlin.services.lightsail.model/-create-load-balancer-tls-certificate-request/-builder/certificate-name.html)) Idle timeout: **(unconfirmed)**. Classic ELB defaults to 60 s ([ELB idle timeout](https://aws.amazon.com/blogs/aws/elb-idle-timeout-control/)), but no Lightsail doc gives its value. |
| **Lightsail distribution (CloudFront)** | $2.50/month (50 GB), $10 (200 GB), $35 (500 GB) | A custom-domain certificate is a free Lightsail certificate validated by CNAME. Managed renewal is **(unconfirmed)** for distributions. | Comes with an HTTPS `*.cloudfront.net` domain, so the rewrite could target it without a custom certificate. The distribution→instance hop can be "HTTP Only" (the default), which is unencrypted on that leg unless the origin also has TLS. ([Distribution origins](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-distribution-origins.html), [Certificates](https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-tls-ssl-certificates-in-lightsail-https.html), [Custom domains](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-enabling-distribution-custom-domains.html)) It puts a second CDN behind Vercel's CDN. Origin timeouts and streaming behaviour are **(unconfirmed)**. |
| **Container service default domain** | Included in the service price | Managed | `https://…cs.amazonlightsail.com` is HTTPS out of the box. Only applies if the container service is chosen. ([Container services](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-container-services.html)) |

Not recommended: pointing the Vercel rewrite at `http://<static-ip>`. Traffic between Vercel and the origin would be unencrypted, including the Author's JWT. Whether Vercel accepts an `http://` or bare-IP destination is also **(unconfirmed)**: its docs only show `https://` hostnames.

## 4. Reaching Supabase from Lightsail

- **Confirmed: the direct connection is IPv6-only on the Free plan.** Supabase's connection table lists the direct connection `db.<ref>.supabase.co:5432` as IPv6 on Free and Paid, and IPv4 only with the IPv4 add-on. ([Connect to your database](https://supabase.com/docs/guides/database/connecting-to-postgres))
- **The IPv4 add-on costs $0.0055/hour (~$4/month)** and is for **Pro plans and above**. It is not dual-stack: turning it on replaces the AAAA record with an A record. ([IPv4 add-on](https://supabase.com/docs/guides/platform/ipv4-address), [Manage IPv4 usage](https://supabase.com/docs/guides/platform/manage-your-usage/ipv4))
- **A dual-stack Lightsail instance can use IPv6 outbound.** Lightsail says dual-stack resources "can communicate over IPv4 and IPv6". Outbound traffic is allowed by default. ([Enable IPv6](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-enable-disable-ipv6.html), [Protocols and ports](https://docs.aws.amazon.com/help-panel/lightsail/latest/console/INSTANCE_NETWORKING_FIREWALL_APPLICATION_LAYER_PROTOCOL_TYPES.html))
- Supabase recommends the direct connection for "persistent servers, such as virtual machines (VMs)… AWS EC2 machines". It says the session pooler is "only recommended as an alternative to a Direct Connection when connecting from an IPv4-only network". ([Connect to your database](https://supabase.com/docs/guides/database/connecting-to-postgres))
- **So FastAPI on a dual-stack Lightsail instance can use the direct connection** with an app-side pool, such as SQLAlchemy's or asyncpg's. Supabase says an app-side pooler "is enough on its own" on a VM. ([Pooling and limits](https://supabase.com/docs/guides/database/connecting-to-postgres/pooling-and-limits)) I did not test this from a live instance: check it with `psql` from the box.
- **Fallback: the Supavisor pooler at `aws-<region>.pooler.supabase.com`, which is IPv4-only on every tier.**
  - **Session mode (port 5432)** is meant for persistent backends on IPv4 networks. Its clients are capped by the "Pool Size" setting per role+database. ([Prisma troubleshooting](https://supabase.com/docs/guides/database/prisma/prisma-troubleshooting))
  - **Transaction mode (port 6543)** is meant for serverless code. It **does not support prepared statements**, so asyncpg or psycopg must turn them off. ([Connect to your database](https://supabase.com/docs/guides/database/connecting-to-postgres))
  - For one always-on server, session mode is the documented fit if the pooler is used.
- **Container service:** whether containers have outbound IPv6 is **(unconfirmed)**. If it chose that path, use the session pooler.
- **Note:** an earlier ticket (12) said "FastAPI via the pooler". On a dual-stack instance the direct connection is the documented first choice. The pooler remains a valid choice.

## 5. Deploying from GitHub

- **GitHub Actions over SSH to the instance.** This is a generic pattern, and AWS has no Lightsail-specific doc for it. The workflow builds the React bundle and Python package in CI, then copies them with `rsync`/`scp` and restarts a systemd unit.
  - GitHub-hosted runners are IPv4-only per Supabase's list ([IPv4 add-on page](https://supabase.com/docs/guides/platform/ipv4-address)), so this needs the dual-stack plan.
  - Port 22 must be open to GitHub's runner ranges, which are large and change often, or to everyone with key-only SSH. AWS advises limiting port 22 where possible and turning off password login. ([re:Post: preventing Lightsail abuse](https://repost.aws/articles/ARjMRraRdSQiqGtSzR2UD9Kg/how-to-respond-and-prevent-lightsail-abuse-notifications))
  - The SSH private key is stored as a GitHub secret.
- **Pull-based deploy** (also generic). A small script or timer on the box pulls from GitHub or GHCR. This keeps port 22 closed to the internet. AWS has no doc for it.
- **AWS CodeDeploy + CodePipeline to a Lightsail instance.** This is AWS-documented and triggers on GitHub pushes. It needs IAM users, an S3 bucket and the CodeDeploy agent on the instance. It is heavier to set up. ([AWS Compute Blog](https://aws.amazon.com/blogs/compute/using-aws-codedeploy-and-aws-codepipeline-to-deploy-applications-to-amazon-lightsail/))
- **Container service.** Build a Docker image, then either:
  - run `aws lightsail push-container-image` (needs the `lightsailctl` plugin), or
  - use `create-container-service-registry-login` + `docker push` + `register-container-image`,
  
  then run `create-container-service-deployment`. Rolling back means redeploying an earlier version. This runs from GitHub Actions with AWS credentials and has no SSH. ([Push container images](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-pushing-container-images.html), [ASP.NET on Lightsail containers blog](https://aws.amazon.com/blogs/compute/frictionless-hosting-of-containerized-asp-net-web-apps-using-amazon-lightsail/))

## 6. Vercel external rewrite from `baking-streak` to Lightsail

- **Setup:** a `rewrites` entry in `vercel.json` with an absolute `https://` destination. The browser URL stays `www.sinhanishant.com/recipes/...`. ([Rewrites](https://vercel.com/docs/routing/rewrites))
- **Headers Vercel adds for the origin:** `x-real-ip`, `x-forwarded-for` (the visitor's IP), `x-forwarded-host` (for example `www.sinhanishant.com`) and `x-forwarded-proto`. The docs do not state the `Host` header sent to the origin **(unconfirmed; probably the destination host)**. Nothing is *required* by Vercel. (Same page.)
- **Protecting the origin:** Vercel documents an origin secret. Store `ORIGIN_SECRET` as an environment variable, and set an `x-origin-secret` request header with a `routes` entry that has a `request.headers` `set` transform. The origin then rejects requests without it. This uses the `routes` syntax, not `rewrites`. Whether `routes` can be mixed with `rewrites`/`headers` in one `vercel.json` is **(unconfirmed)**: check before choosing. (Same page.)
- **Timeout:** the Proxied Request Timeout is **120 seconds** on every plan. If the origin "does not reply" in time, Vercel returns `ROUTER_EXTERNAL_TARGET_ERROR`. ([Limits: Proxied request timeout](https://vercel.com/docs/limits#proxied-request-timeout))
  - **(unconfirmed)** Does the 120 s cover the whole response or only the wait for the first byte? This decides whether a long Reader-chat stream can run past 2 minutes.
- **Streaming / buffering: (unconfirmed).** No Vercel doc says whether external rewrites pass chunked or SSE responses through without buffering. Test it with `curl -N` through the rewrite against a test SSE endpoint before relying on it.
  - The origin should send `Cache-Control: no-store` (and, behind nginx, `X-Accel-Buffering: no` or `proxy_buffering off`) on streamed routes.
  - nginx buffering is a known source of SSE stalls. **(unconfirmed for this setup)**
  - v1 does not depend on this: the publish runs as a background task and the browser polls every 5 s, so no 76 s request crosses the proxy.
- **Caching:** `baking-streak` was created in Aug 2025, before 2026-04-06. Its external rewrites are therefore **not cached unless it opts in**, either with the `x-vercel-enable-rewrite-caching: 1` header in `vercel.json` or with the dashboard setting. Once it opts in, Vercel honours upstream `Cache-Control`, `CDN-Cache-Control` and `Vercel-CDN-Cache-Control`. Value `0` opts out. `Vercel-Cache-Tag` allows purging by tag. ([Rewrites: caching](https://vercel.com/docs/routing/rewrites#caching-rewrites-to-external-origins), [Changelog](https://vercel.com/changelog/vercels-cdn-now-respects-cache-control-headers-from-external-origins-by-default))
- **Other:**
  - `/.well-known/acme-challenge` cannot be rewritten. That does not matter here: the origin gets its certificate on its own hostname. (Same page.)
  - Each rewrite or header counts as a Route. ([Limits](https://vercel.com/docs/limits))
  - Rewrite traffic shows under Observability → External Origins. ([Rewrites](https://vercel.com/docs/routing/rewrites))
- **IPv6-only origin:** Supabase lists Vercel among IPv4-only platforms ([IPv4 add-on page](https://supabase.com/docs/guides/platform/ipv4-address)). An IPv6-only Lightsail instance is therefore probably not reachable from Vercel's proxy **(unconfirmed from Vercel's own docs)**.

## What this means for the hosting decision

These are options and tradeoffs only. The Author decides in the hosting ticket.

**Compute**

- **A. $7 dual-stack instance (1 GB):** the cheapest plan that fits. You run the OS, nginx, systemd and updates yourself.
- **B. $12 dual-stack instance (2 GB):** $5/month more for double the RAM and CPU baseline, with less risk of memory or burst trouble.
- **C. Container service, Micro ($10) or Small ($15):** a managed HTTPS URL, no OS to patch, and image-based deploys with rollback. It costs more for less CPU. Its timeouts, streaming and IPv6 egress are undocumented, so it would likely need the session pooler.
- **IPv6-only plans** save $2/month but are probably unreachable from Vercel and GitHub Actions. They don't fit this design.

**TLS (instance options)**

- **Let's Encrypt on the box:** free. Renewal is automatic once set up. It needs a DNS A record at Squarespace for an origin hostname.
- **Distribution ($2.50/month):** an HTTPS `cloudfront.net` name with no DNS change. It adds a second CDN, and its behaviour on the origin leg and with streaming is unclear.
- **Load balancer ($18/month):** managed certificate, but more than the server costs.

**Database**

- **Direct IPv6 connection:** works from a dual-stack instance. It is free, and it is Supabase's documented choice for VMs. Verify it once from the box.
- **Supavisor session pooler:** the IPv4 fallback.
- **IPv4 add-on:** needs Supabase Pro, so it is out.

**Deploy**

- **GitHub Actions + SSH:** simple, but port 22 must be open to GitHub's IP ranges.
- **Pull-based:** keeps SSH closed, but you write the script yourself.
- **CodeDeploy:** AWS-documented, but heavy for one box.
- **Container push:** clean, but only if C is chosen.

**Proxy**

- Opt in to rewrite caching for hashed assets, and add the origin-secret header.
- Before building the Reader chat, test SSE through the rewrite.
- The 120 s proxied timeout is a hard ceiling to design around.

## Open questions

1. Is the AWS account eligible for the Lightsail free trial, and is it one month or three?
2. Does Vercel's 120 s proxied timeout cover the whole response or only the wait for the first byte? Do external rewrites stream without buffering? Both need a test.
3. Can `routes` (needed for the origin-secret transform) live alongside the existing `rewrites`/`headers` style in `baking-streak`'s `vercel.json`?
4. Which origin hostname (for example `recipes-origin.sinhanishant.com`) should go in Squarespace DNS, if Let's Encrypt is chosen?
