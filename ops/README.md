# Ops: the Lightsail server

The server (`recipes-web`, from `infra/`) runs the app as one Docker container, `recipes`,
which terminates HTTPS itself (spec §2). Everything below is set up by the scripts here, which
every deploy runs from the deployed image. There is no SSH: port 22 is closed, and the server is
reached only through Systems Manager (Run Command, and Session Manager for a shell).

## What is on the server

| Where | What |
|---|---|
| Docker container `recipes` | Image `recipes:current` (a tag on the deployed `…/recipes:<sha>` from ECR; the commit is the image label `org.opencontainers.image.revision`). Runs `python -m recipes_api.serve` as uid 10001 (`recipes`), read-only root filesystem, no capabilities. Host 443 → container 8443 (the app, HTTPS), host 80 → 8080 (301 to HTTPS, except `/.well-known/acme-challenge/`). Restart policy `unless-stopped`. Logs to journald, tag `recipes`. Two processes (below). |
| Docker network `recipes` | Has IPv6 (`--ipv6`), so Docker NATs IPv6 like IPv4 and the app sees real client addresses on both (per-IP rate limits, spec §12). |
| `/opt/recipes/.env` | The app's environment, `recipes:recipes` mode 0600, rebuilt by every deploy from Parameter Store `/recipes/prod/` (`PARAMETER_PATH` in `settings.sh`; `/recipes/dev/` before launch) by `write_env.py`. Passed with `--env-file`. |
| `/opt/recipes/tls/` | Copy of the certificate, `root:recipes`, dir 0750, files 0640, mounted read-only at `/tls`. Certbot's own `live/` and `archive/` stay root-only. |
| `/opt/recipes/acme/` | Certbot's webroot, mounted read-only at `/acme`; FastAPI serves its `.well-known/acme-challenge/` files. |
| `/opt/recipes/ops/` | `deploy.sh`, `settings.sh`, `write_env.py`, `restart.sh`, `migrate.sh`, `install-cert.sh` (certbot's deploy hook), `get-certificate.sh`, `cert_days_left.py`, `cloudwatch-agent.json`. Replaced by every deploy. |
| CloudWatch agent (`/opt/aws/amazon-cloudwatch-agent`) | Amazon's `.deb`, checked against Amazon's signing key (fingerprint `9376 16F3 450B 7D80 6CBD 9725 D581 6730 3B78 9C72`), installed once (again only if older than 1.300070.0). Runs as root in on-premises mode with `etc/recipes.json` (from `cloudwatch-agent.json`). Reads journald and sends the app container's entries (`CONTAINER_NAME=recipes`) to the log group `/recipes/app`, stream `app`, and these scripts' (`SYSLOG_IDENTIFIER` `recipes-deploy`, `-restart`, `-migrate`, `-certbot`, `-cert-metric`) to stream `ops`. Each event is the journald entry as JSON; Route 53's successful health checks are dropped. Credentials: `etc/common-config.toml` names `/root/.aws/credentials`, profile `default`, the SSM Agent's refreshed role credentials; the Region is in `/root/.aws/config`. Its own log: `/opt/aws/amazon-cloudwatch-agent/logs/amazon-cloudwatch-agent.log`. |
| `recipes-cert-metric.timer` | Daily (random delay up to 30 min, catches up after downtime): `cert_days_left.py` reads the certificate the container serves on 127.0.0.1:443 for `SITE_HOSTNAME` (`settings.sh`) and publishes the days left as `Recipes/CertificateDaysLeft`. The alarm `recipes-certificate-expiring` (`infra/monitoring.yaml`) emails at 7 days or fewer, or after 2 days with no value. |
| `/root/.docker/config.json` | Docker uses Ubuntu's `amazon-ecr-credential-helper` for our ECR registry. It and `write_env.py` (Ubuntu's `python3-boto3`) use the Systems Manager role's short-lived credentials in `/root/.aws/credentials`, which the SSM Agent refreshes. No stored registry password or AWS key. |
| certbot (Ubuntu apt) | Webroot mode, no email. `certbot.timer` renews at 30 days left; the deploy hook copies the new certificate to `tls/` and calls `restart.sh`. |
| unattended-upgrades | Security updates daily, `Automatic-Reboot "false"` (`/etc/apt/apt.conf.d/52recipes-unattended-upgrades`). The Author reboots by hand. |
| `recipes` user | uid/gid 10001, no login, no home. The same ids as the image's user. |

**Starts at boot, restarts on failure:** the container's `unless-stopped` policy, with
`docker.service` enabled. Docker starts the container when the daemon starts and restarts it
whenever it exits, unless someone ran `docker stop`. This is simpler than a systemd unit wrapping
`docker run`: one restart mechanism instead of two that could fight, and nothing to install.

**Two processes in the container (#82):** `python -m recipes_api.serve` (uvicorn, PID 1) starts the
recipe page renderer, `node --max-old-space-size=128 /app/web/renderer/main.js`, listening on the
Unix socket `/tmp/recipes-renderer.sock` (the container's tmpfs). If node exits, serve logs
"The renderer exited with …" and starts it again after 1 s, doubling up to 60 s while it keeps
failing; meanwhile recipe pages are served without their rendered body (FastAPI logs "Renderer
didn't render …"). On SIGTERM serve stops both. Node gets only `PATH`, `RENDERER_SOCKET` and
`NODE_ENV`, none of `.env`. `/recipes/api/health` reports `"renderer": "ok"` or `"unavailable"`
without turning into a 503 over it; deploy step 5 and the workflow's outside check require "ok".
Its output goes to the container's log with the app's.

**Ports as non-root:** the container listens on 8080/8443 and Docker publishes host 80/443 to
them, so the process needs no `CAP_NET_BIND_SERVICE`. This replaces the spec's systemd
`AmbientCapabilities` line, which was for running uvicorn outside Docker.

## Deploys

Every push to `main` runs `.github/workflows/deploy.yml` (spec §14, Releases):

1. **Test**: API `pytest` and `mypy`, web typecheck, lint and tests, the personal site's lint and
   build, `shellcheck` on these scripts and `ops/tests` (`write_env.py`).
2. **Build**: one `linux/amd64` image for the commit, pushed to ECR as `recipes:<full sha>`
   (`infra/deploy.yaml`; ECR keeps the last 10).
3. **Deploy**: Run Command sends the `recipes-deploy` document to `recipes-web` with the SHA, waits
   for the result and prints the script's output; the job fails if the deploy fails. Then it
   checks `https://www.sinhanishant.com/recipes/api/health` from outside (200 with
   `"renderer":"ok"`).

GitHub signs in to AWS with OIDC as `recipes-github-deploy`: no AWS keys, SSH keys or registry
passwords are stored in GitHub. The document pulls the image, copies its `/app/ops` out and runs
`deploy.sh <sha>` from that copy, so each commit deploys with its own scripts:

0. `setup-server.sh`: packages, the credential helper, the scripts into `/opt/recipes/ops`, the
   CloudWatch agent and its config, the certificate metric timer (idempotent).
1. Pull the commit's image from ECR.
2. Rebuild `.env` from Parameter Store (`write_env.py`: all 7 names must be there; it writes a
   new 0600 file and renames it into place; it prints names only).
3. `migrate.sh`: apply the image's migrations in a one-off container (below).
4. Tag the image `recipes:current` and `restart.sh` (which first waits for running Publishes).
5. Check `/recipes/api/health` on the new container (200 means the database answers, and
   `"renderer":"ok"` that the recipe page renderer runs).

**Any failing step stops the deploy**: before step 4 the old container keeps running untouched.
A failure in step 5 means the new container is up but unhealthy: roll back.

**Rollback**: Actions → Deploy → Run workflow (on `main`) with the previous commit's full SHA
(`git rev-parse <commit>`). Its image is still in ECR, so the tests and build are skipped and only
the deploy runs. Run it again with an empty SHA to return to the head of `main`. From a terminal:

```sh
gh workflow run deploy.yml -f sha=<full sha>
```

Rolling back never undoes a migration. Rolling back past one is expected to stop at step 3, with
the current container still running: the CLI's `db push` refuses when the database has
migrations the image doesn't (not yet tried). Keep migrations compatible with the previous commit
and fix forward instead.

**Never printed**: `.env` values. `write_env.py` names parameters only, `apply-migrations.sh`
redacts database URLs, and nothing runs under `set -x`. The Run Command output (and so the
Actions log) is only these scripts' log lines and Docker's.

The server's role can read `/recipes/prod/*` only (`infra/ssm.yaml`). `PARAMETER_PATH` in `settings.sh`
and the `ParameterPath` of the `recipes-ssm` stack change together.

## Migrations

The image carries `supabase/migrations/` and the Supabase CLI. `migrate.sh <image>` applies them
in a one-off container from that image (`--rm`, same uid, read-only, no capabilities, the
`recipes` network for IPv6, `.env` for the database URL), running `supabase/apply-migrations.sh`,
the same command used on `recipes-dev` first (spec §14, deploy step 2). If it fails, the deploy
stops and the old container keeps running.

## One restart path

`/opt/recipes/ops/restart.sh` recreates the container from `recipes:current` (so a new image or a
changed `.env` takes effect). The deploy and certbot's deploy hook both call it.

First it waits up to about 3 min for running Publishing stages (spec §6 "Restarts wait", §14 deploy
step 3). The one check is `python -m recipes_api.stage_check`, run every 10 s in a one-off container
from `recipes:current` (locked down like the migrations container). It prints how many stages are
running and not stuck (an update in the last 60 s), plus any queued in the last 60 s. At 0, or after
3 min, or if the check can't reach the database, the restart goes ahead. A stage it cuts off is
marked interrupted when the app starts again, and the draft page offers Retry. Its log lines are
tagged `recipes-restart` ("waiting for 1 running Publishing stage(s)").

## Getting a shell, first-time setup

```sh
aws ssm start-session --target mi-0fea9be0353901e48       # or Fleet Manager in the console
sudo /opt/recipes/ops/get-certificate.sh next.sinhanishant.com www.sinhanishant.com   # every name, one certificate
```

A new server needs, before its first deploy: Docker and the ECR credential helper, which
`setup-server.sh` installs (run it once from a copy of `ops/` through Session Manager or Run
Command, `sudo ./setup-server.sh`), and the SSM Agent registration (`infra/README.md`). Then run
the workflow. `get-certificate.sh <hostname>` does a staging dry run first (protects the
production rate limits), then the real certificate with the deploy hook; re-running keeps a
valid certificate.

## Turnstile (CAPTCHA on sign-in)

Supabase Auth's built-in CAPTCHA, provider Cloudflare Turnstile, guards the Admin sign-in and
forgot-password forms (`web/src/admin/Turnstile.tsx`). The site key is public: the app reads it
from `TURNSTILE_SITE_KEY` in `.env` and serves it in `/recipes/api/auth-config`; unset, the forms
show no widget and send no token. The secret key lives only in Supabase. Supabase checks the token
on password sign-in and password-reset requests; the TOTP steps, token refreshes and the reset
link need none. The app sets no Content-Security-Policy; if one is added, it must allow
`https://challenges.cloudflare.com` in `script-src` and `frame-src`.

Setup, by hand, **in this order** (CAPTCHA on in Supabase before the site key is deployed would
refuse every sign-in, since the form wouldn't send a token):

1. **Cloudflare:** Turnstile → Add widget. Hostname `www.sinhanishant.com` (add `localhost` too
   to try the real widget locally), widget mode **Managed**. Copy the site key and the secret key.
2. **Parameter Store:** add the site key as `/recipes/prod/TURNSTILE_SITE_KEY`. Like the other
   names there it can be a SecureString (`write_env.py` reads every name under the path,
   decrypted; a plain String works too, as the key is public). It's optional, so it isn't in
   `REQUIRED`.
   ```sh
   aws ssm put-parameter --name /recipes/prod/TURNSTILE_SITE_KEY --type SecureString --value <site key>
   ```
3. **Deploy** (push to `main`, or run the workflow with an empty SHA): the deploy rebuilds `.env`
   and restarts the container. Check
   `curl -s https://www.sinhanishant.com/recipes/api/auth-config` shows `turnstileSiteKey`, and
   that `/recipes/kitchen/login` shows the widget and still signs in (CAPTCHA is still off, so
   Supabase ignores the token).
4. **Supabase production:** Authentication → Bot and Abuse Protection → Enable CAPTCHA
   protection, provider **Turnstile**, paste the **secret key**, Save. Then sign in again, and try
   "Forgot your password?", to confirm both work.

To turn it off again, reverse the order: disable CAPTCHA in Supabase first, then delete the
parameter and deploy. recipes-dev keeps CAPTCHA off and has no `TURNSTILE_SITE_KEY`. Locally,
Cloudflare's always-pass test site key `1x00000000000000000000AA` shows the widget (README.md,
"Admin sign-in").

### The demo (`/recipes/demo`)

The demo (spec §6, `api/src/recipes_api/demo.py`) checks each run's token itself, with
Cloudflare's siteverify, so it needs the **secret key** in the app too. It's off (the page says
it isn't available) unless `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` and `OPENROUTER_KEY` are
all set. After the steps above, add the same widget's secret key and deploy:

```sh
aws ssm put-parameter --name /recipes/prod/TURNSTILE_SECRET_KEY --type SecureString --value <secret key>
```

Check `curl -s https://www.sinhanishant.com/recipes/api/demo` shows `"available":true`. Locally
and on dev, use Cloudflare's always-pass pair: site key `1x00000000000000000000AA`, secret key
`1x0000000000000000000000000000000AA`. Each run costs real AI credits (about the same as
Processing plus both Revisions); the cap is 5 runs per IP a day and 2 at once, counted in memory.

### Several Authors: the join page and emails to the Admin

`/recipes/join` (Waitlist requests, `api/src/recipes_api/waitlist.py`) uses the same Turnstile
keys as the demo and is off without them.

Whenever another Author Publishes, the app emails the Admin through Resend
(`api/src/recipes_api/notify.py`). Both settings are optional; without them it logs instead:

```sh
aws ssm put-parameter --name /recipes/prod/RESEND_API_KEY --type SecureString --value <Resend API key>
aws ssm put-parameter --name /recipes/prod/NOTIFY_FROM --type SecureString --value 'Recipes <notify@your-verified-domain>'
```

Invitation emails come from Supabase Auth (its Resend SMTP), not this key. Supabase's redirect
URL allow-list must include `https://www.sinhanishant.com/recipes/kitchen/welcome` and
`.../recipes/kitchen/reset-password`.

## Checks

```sh
curl -4 -I https://www.sinhanishant.com/recipes          # 200; also -6
curl -I http://www.sinhanishant.com/recipes              # 301 to https
curl -s https://www.sinhanishant.com/recipes/api/health  # "renderer":"ok" too
sudo docker top recipes -o pid,rss,args                  # both processes and their memory (KB)
sudo certbot renew --dry-run --run-deploy-hooks           # renewal through the webroot, and the hook
sudo journalctl -t recipes-deploy -t recipes-certbot -t recipes-restart -t recipes-migrate   # the scripts' log lines
sudo journalctl -t recipes -f                             # the app's log
systemctl status amazon-cloudwatch-agent recipes-cert-metric.timer
sudo systemctl start recipes-cert-metric.service          # publish the days left now
aws logs tail /recipes/app --follow                       # from a laptop: the logs in CloudWatch
```

Renewal waits a random few minutes when not run from a terminal; that is certbot's own spread.
