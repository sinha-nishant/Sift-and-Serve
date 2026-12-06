#!/usr/bin/env bash
# One-time (and safe to re-run) setup of the Lightsail server. Run as root from a copy of the
# repo on the server: `sudo ops/setup-server.sh`. See ops/README.md.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
cd "$(dirname "$0")/.."

APP_UID=10001  # must match the Dockerfile
ROOT=/opt/recipes

# Packages: Docker (Ubuntu's docker.io), certbot, unattended-upgrades.
export DEBIAN_FRONTEND=noninteractive
missing=()
for pkg in docker.io certbot unattended-upgrades; do
  dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed" || missing+=("$pkg")
done
if ((${#missing[@]})); then
  apt-get update -q
  apt-get install -y -q "${missing[@]}"
fi
systemctl enable --now docker.service containerd.service

# Security patches daily, never an automatic reboot (spec §13): the Author reboots by hand.
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
cat > /etc/apt/apt.conf.d/52recipes-unattended-upgrades <<'EOF'
// Recipes (ops/setup-server.sh): security updates only (the 50unattended-upgrades default),
// and no automatic reboot.
Unattended-Upgrade::Automatic-Reboot "false";
EOF
systemctl enable --now unattended-upgrades.service apt-daily.timer apt-daily-upgrade.timer

# The app user. The container runs as this uid/gid; it owns nothing on disk but .env.
getent group recipes >/dev/null || groupadd --system --gid "$APP_UID" recipes
id recipes >/dev/null 2>&1 \
  || useradd --system --uid "$APP_UID" --gid recipes --no-create-home --home-dir /nonexistent \
       --shell /usr/sbin/nologin recipes

# Layout:
#   ops/   restart.sh, migrate.sh, certbot's deploy hook and get-certificate.sh (root-owned)
#   tls/   the certificate copy the container mounts read-only (root:recipes 0640)
#   acme/  certbot's webroot, mounted read-only for /.well-known/acme-challenge/
#   .env   the app's environment, readable only by the app user
install -d -o root -g root -m 0755 "$ROOT" "$ROOT/ops" "$ROOT/acme"
install -d -o root -g root -m 0755 "$ROOT/acme/.well-known" "$ROOT/acme/.well-known/acme-challenge"
install -d -o root -g recipes -m 0750 "$ROOT/tls"
install -o root -g root -m 0755 ops/restart.sh ops/migrate.sh ops/install-cert.sh ops/get-certificate.sh \
  "$ROOT/ops/"

# .env: names from .env.example with empty values until the deploy slice fills them from
# Parameter Store (/recipes/prod/). Never overwritten here.
if [[ ! -e $ROOT/.env ]]; then
  grep -E '^[A-Z_]+=' .env.example | sed 's/=.*/=/' > "$ROOT/.env.new"
  install -o recipes -g recipes -m 0600 "$ROOT/.env.new" "$ROOT/.env"
  rm "$ROOT/.env.new"
fi
chown recipes:recipes "$ROOT/.env"
chmod 0600 "$ROOT/.env"

# Until certbot has a certificate, a self-signed one lets the container start, so port 80
# can answer Let's Encrypt's challenge. ops/get-certificate.sh replaces it.
if [[ ! -e $ROOT/tls/fullchain.pem ]]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj "/CN=placeholder" \
    -keyout "$ROOT/tls/privkey.pem" -out "$ROOT/tls/fullchain.pem" 2>/dev/null
  chown root:recipes "$ROOT/tls/privkey.pem" "$ROOT/tls/fullchain.pem"
  chmod 0640 "$ROOT/tls/privkey.pem" "$ROOT/tls/fullchain.pem"
fi

# A Docker network with IPv6, so published ports keep the client's real address over IPv6
# too (Docker NATs it like IPv4 instead of proxying it). Rate limits are per IP (spec §12).
docker network inspect recipes >/dev/null 2>&1 || docker network create --ipv6 recipes >/dev/null

echo "setup-server: done"
