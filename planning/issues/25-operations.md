# How is the site kept running and backed up?

Type: grilling
Status: resolved
Blocked by: 19

## Question

Decide:

- The keep-alive against Supabase's 7-day pause: a cron on the Lightsail box, and what it touches.
- Database backups (Supabase free has none): `pg_dump` from the box on a schedule, where the dumps live, how many are kept, and a restore test.
- Photo backups: whether to copy the Storage bucket too.
- Server upkeep: OS security updates, Lightsail snapshots, and disk space.
- HTTPS certificate: FastAPI serves it directly, renewed by certbot with a restart hook. Alert before expiry in case renewal fails.
- Monitoring: an uptime check and where alerts go, and FastAPI error logs with how long they're kept.
- The AI Gateway budget alert, already set at $10 a month, and what happens when it's reached.

## Comments

**2026-12-06, round 1 (Author).**
- O1: no separate keep-alive job ("not needed").
- O4, O5 and O7 agreed: automatic security updates with manual reboots; a free uptime monitor on `www` and a health endpoint; a daily certificate-expiry email at 14 days; a Lightsail low-CPU-credit alarm; and an "AI budget reached" stage message.
- O2: the Author asked for backup price tradeoffs, Lightsail vs Supabase's own backups.
- O3: the Author asked how photos could get wiped.
- O6: the Author asked how logs are accessed.
Answers sent; awaiting decisions.

**2026-12-06, round 2 (Author).**
- O2: **backups are deferred to a later effort.** v1 ships with no database backups beyond what Supabase's free plan gives, which is none. The price comparison is recorded: our own on Lightsail at under about $1/month (estimate) vs Supabase Pro at about $25/month.
- O3: photo copies are not needed.
- O6: the Author asked whether logs can be viewed in an AWS UI. Answer sent: the CloudWatch agent option.

**2026-12-06, Author.** O6: **CloudWatch.**

## Answer

- **Supabase pause:** no keep-alive job. Normal traffic is relied on, and a quiet week may pause the project.
- **Backups:** deferred to a later effort (on the map's Out of scope). The price comparison stays above. There are no photo copies.
- **Server upkeep:** automatic security updates (`unattended-upgrades`) with no automatic reboot; the Author reboots by hand when needed.
- **Monitoring:**
  - A free uptime monitor checks `https://www.sinhanishant.com` and a FastAPI health endpoint, alerting by email.
  - A daily certificate-expiry check emails at 14 days left.
  - A Lightsail alarm fires on low CPU burst credits.
- **Logs:** FastAPI logs go to journald on the server. The **CloudWatch agent** ships them to CloudWatch Logs in us-east-1, where the Author views, searches and alarms on them. The agent uses an IAM user with only `CloudWatchAgentServerPolicy`, with its key readable only by root (Lightsail has no instance roles). Expected volume is well under 1 GB a month, so likely within the free tier (unconfirmed). Retention in CloudWatch is to be set at build time; 30 days is suggested.
- **AI budget:** when the Gateway's $10 monthly budget is reached, the stage shows "AI budget reached for this month" with a link to Gateway billing, handled like an outage.
