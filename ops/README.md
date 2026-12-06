# Ops: the Lightsail server

The server (`recipes-web`, from `infra/`) runs the app as one Docker container, `recipes`,
which terminates HTTPS itself (spec §2). Everything below is set up by the scripts here.

## What is on the server

| Where | What |
|---|---|
| Docker container `recipes` | Image `recipes:current`. Runs `python -m recipes_api.serve` as uid 10001 (`recipes`), read-only root filesystem, no capabilities. Host 443 → container 8443 (the app, HTTPS), host 80 → 8080 (301 to HTTPS, except `/.well-known/acme-challenge/`). Restart policy `unless-stopped`. Logs to journald, tag `recipes`. |
| Docker network `recipes` | Has IPv6 (`--ipv6`), so Docker NATs IPv6 like IPv4 and the app sees real client addresses on both (per-IP rate limits, spec §12). |
| `/opt/recipes/.env` | The app's environment, `recipes:recipes` mode 0600. Names only for now (from `.env.example`); the deploy slice fills it from Parameter Store. Passed with `--env-file`. |
| `/opt/recipes/tls/` | Copy of the certificate, `root:recipes`, dir 0750, files 0640, mounted read-only at `/tls`. Certbot's own `live/` and `archive/` stay root-only. |
| `/opt/recipes/acme/` | Certbot's webroot, mounted read-only at `/acme`; FastAPI serves its `.well-known/acme-challenge/` files. |
| `/opt/recipes/ops/` | `restart.sh`, `migrate.sh`, `install-cert.sh` (certbot's deploy hook), `get-certificate.sh`. |
| certbot (Ubuntu apt) | Webroot mode, no email. `certbot.timer` renews at 30 days left; the deploy hook copies the new certificate to `tls/` and calls `restart.sh`. |
| unattended-upgrades | Security updates daily, `Automatic-Reboot "false"` (`/etc/apt/apt.conf.d/52recipes-unattended-upgrades`). The Author reboots by hand. |
| `recipes` user | uid/gid 10001, no login, no home. The same ids as the image's user. |

**Starts at boot, restarts on failure:** the container's `unless-stopped` policy, with
`docker.service` enabled. Docker starts the container when the daemon starts and restarts it
whenever it exits, unless someone ran `docker stop`. This is simpler than a systemd unit wrapping
`docker run`: one restart mechanism instead of two that could fight, and nothing to install.

**Ports as non-root:** the container listens on 8080/8443 and Docker publishes host 80/443 to
them, so the process needs no `CAP_NET_BIND_SERVICE`. This replaces the spec's systemd
`AmbientCapabilities` line, which was for running uvicorn outside Docker.

## Migrations

The image carries `supabase/migrations/` and the Supabase CLI. `migrate.sh <image>` applies them
in a one-off container from that image (`--rm`, same uid, read-only, no capabilities, the
`recipes` network for IPv6, `.env` for the database URL), running `supabase/apply-migrations.sh`,
the same command used on `recipes-dev` first (spec §14, deploy step 2). It runs after the build
(later, the pull) and before the restart; if it fails, the deploy stops and the old container
keeps running. It needs `SUPABASE_DIRECT_DB_URL` (or the session pooler's) in `.env`.

## One restart path

`/opt/recipes/ops/restart.sh` recreates the container from `recipes:current` (so a new image or a
changed `.env` takes effect). The deploy and certbot's deploy hook both call it. Spec §7's wait for
running Publishes goes in its `wait_for_running_publishes` placeholder (failures slice).

## Setting up or updating (from the Mac, temporary)

Commit first: only `HEAD` is sent.

```sh
ops/send-to-server.sh                  # git archive HEAD | ssh: setup-server.sh, then build-and-run.sh
ssh -i ~/.ssh/recipes-lightsail ubuntu@184.195.232.208 \
  sudo /opt/recipes/ops/get-certificate.sh next.sinhanishant.com    # once per hostname
```

- `setup-server.sh` (root, idempotent): packages, unattended-upgrades, the `recipes` user, the
  folders above, `.env` if missing, a self-signed placeholder certificate if none (so the container
  can start and answer the first challenge), the Docker network.
- `build-and-run.sh <commit>`: builds `recipes:<commit>` on the server, runs `migrate.sh` on it,
  tags it `recipes:current`, runs `restart.sh`. **Temporary:** spec §14 has GitHub Actions build the image and the server only
  pull it; the deploy slice (#39) swaps the build for a pull and SSH for Run Command.
- `get-certificate.sh <hostname>`: a staging dry run first (protects the production rate limits),
  then the real certificate with the deploy hook. Re-running keeps a valid certificate.

## Checks

```sh
curl -4 -I https://next.sinhanishant.com/recipes          # 200; also -6
curl -I http://next.sinhanishant.com/recipes              # 301 to https
sudo certbot renew --dry-run --run-deploy-hooks           # renewal through the webroot, and the hook
sudo journalctl -t recipes-certbot -t recipes-restart -t recipes-migrate   # the scripts' log lines
sudo journalctl -t recipes -f                             # the app's log
```

Renewal waits a random few minutes when not run from a terminal; that is certbot's own spread.
