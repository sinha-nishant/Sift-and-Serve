#!/usr/bin/env bash
# Setup of the Lightsail server, safe to re-run: every deploy runs it first (ops/deploy.sh),
# from the deployed image's copy of ops/. Run as root. See ops/README.md.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
cd "$(dirname "$0")"
# shellcheck source=ops/settings.sh
. ./settings.sh

APP_UID=10001  # must match the Dockerfile
ROOT=/opt/recipes

# Packages, all from Ubuntu's archive: Docker, certbot, unattended-upgrades, Amazon's ECR
# credential helper (docker pulls from ECR with the Systems Manager role's credentials) and
# boto3 (write_env.py reads Parameter Store with the same credentials).
export DEBIAN_FRONTEND=noninteractive
missing=()
for pkg in docker.io certbot unattended-upgrades amazon-ecr-credential-helper python3-boto3 curl gpg; do
  grep -q "install ok installed" <<<"$(dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null)" || missing+=("$pkg")
done
if ((${#missing[@]})); then
  apt-get update -q
  apt-get install -y -q "${missing[@]}"
fi
systemctl enable --now docker.service containerd.service

# Docker logs in to our ECR registry through the helper, which reads /root/.aws/credentials
# (the SSM Agent refreshes them every 30 min). No registry password is stored anywhere.
install -d -m 0700 /root/.docker
printf '{\n  "credHelpers": { "%s": "ecr-login" }\n}\n' "$REGISTRY" > /root/.docker/config.json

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
#   ops/   deploy.sh and what it runs, certbot's deploy hook, get-certificate.sh (root-owned)
#   tls/   the certificate copy the container mounts read-only (root:recipes 0640)
#   acme/  certbot's webroot, mounted read-only for /.well-known/acme-challenge/
#   .env   the app's environment, readable only by the app user
install -d -o root -g root -m 0755 "$ROOT" "$ROOT/ops" "$ROOT/acme"
install -d -o root -g root -m 0755 "$ROOT/acme/.well-known" "$ROOT/acme/.well-known/acme-challenge"
install -d -o root -g recipes -m 0750 "$ROOT/tls"
install -o root -g root -m 0755 settings.sh deploy.sh write_env.py restart.sh migrate.sh \
  install-cert.sh get-certificate.sh cert_days_left.py cloudwatch-agent.json "$ROOT/ops/"

# .env is rebuilt from Parameter Store by every deploy (write_env.py); here only its owner and
# mode are kept right.
if [[ -e $ROOT/.env ]]; then
  chown recipes:recipes "$ROOT/.env"
  chmod 0600 "$ROOT/.env"
fi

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

# Writes stdin to file $1 with mode $2 only if the content differs. True when it changed.
update_file() {
  local tmp
  tmp=$(mktemp)
  cat > "$tmp"
  if [[ -e $1 ]] && cmp -s "$tmp" "$1"; then
    rm -f "$tmp"
    return 1
  fi
  install -m "$2" "$tmp" "$1"
  rm -f "$tmp"
}

# Logs to CloudWatch (spec §13). The container logs to journald (restart.sh: Docker's journald
# driver, so each entry has CONTAINER_NAME=recipes and SYSLOG_IDENTIFIER=recipes) and these
# scripts log with tags recipes-*. The CloudWatch agent reads journald itself (its journald
# input, agent 1.300070.0 or later) and sends those entries to the log group /recipes/app
# (infra/ssm.yaml), streams `app` and `ops` (cloudwatch-agent.json). Not Docker's awslogs
# driver: dockerd keeps the Systems Manager credentials it read at start, and they expire
# within the hour (#64).

# The CloudWatch agent, from Amazon's download bucket (it is not in Ubuntu's archive), checked
# against Amazon's signing key with the fingerprint AWS documents. Installed once, or again when
# older than CWAGENT_MIN (the journald input needs it); otherwise not upgraded here.
CWAGENT=/opt/aws/amazon-cloudwatch-agent
CWAGENT_KEY=937616F3450B7D806CBD9725D58167303B789C72
CWAGENT_MIN=1.300070.0
cwagent_version=$(dpkg-query -W -f='${Status} ${Version}' amazon-cloudwatch-agent 2>/dev/null \
  | sed -n 's/^install ok installed //p' || true)
if [[ -z $cwagent_version ]] || dpkg --compare-versions "$cwagent_version" lt "$CWAGENT_MIN"; then
  (
    dl=$(mktemp -d)
    trap 'rm -rf "$dl"' EXIT
    base=https://amazoncloudwatch-agent-$AWS_REGION.s3.$AWS_REGION.amazonaws.com/ubuntu/amd64/latest
    curl -fsSL -o "$dl/agent.gpg" https://amazoncloudwatch-agent.s3.amazonaws.com/assets/amazon-cloudwatch-agent.gpg
    curl -fsSL -o "$dl/agent.deb" "$base/amazon-cloudwatch-agent.deb"
    curl -fsSL -o "$dl/agent.deb.sig" "$base/amazon-cloudwatch-agent.deb.sig"
    export GNUPGHOME=$dl/gnupg
    install -d -m 0700 "$GNUPGHOME"
    gpg --batch --quiet --import "$dl/agent.gpg"
    # VALIDSIG's last field is the primary key's fingerprint.
    status=$(gpg --batch --status-fd 1 --verify "$dl/agent.deb.sig" "$dl/agent.deb" 2>/dev/null || true)
    grep -Eq "^\[GNUPG:\] VALIDSIG .* $CWAGENT_KEY\$" <<<"$status" \
      || { echo "setup-server: the CloudWatch agent's signature did not verify" >&2; exit 1; }
    dpkg -i "$dl/agent.deb" >/dev/null
  )
fi

# The agent signs in with the Systems Manager role's credentials, which the SSM Agent keeps in
# /root/.aws/credentials (profile default) and refreshes every 30 minutes. No IAM user or key.
# It runs as root (cloudwatch-agent.json), so it can read that file.
agent_changed=false
update_file "$CWAGENT/etc/common-config.toml" 0644 <<'EOF' && agent_changed=true
# Recipes (ops/setup-server.sh): the SSM Agent's refreshed credentials for recipes-ssm-hybrid.
[credentials]
  shared_credential_profile = "default"
  shared_credential_file = "/root/.aws/credentials"
EOF
update_file "$CWAGENT/etc/recipes.json" 0644 < cloudwatch-agent.json && agent_changed=true
# On premises the agent takes the Region from the config file beside the credentials file (it
# won't start without one). The SSM Agent only writes credentials, so this file is ours.
update_file /root/.aws/config 0600 <<EOF && agent_changed=true
[default]
region = $AWS_REGION
EOF
if $agent_changed || ! systemctl is-active --quiet amazon-cloudwatch-agent.service; then
  "$CWAGENT/bin/amazon-cloudwatch-agent-ctl" -a fetch-config -m onPremise -s \
    -c "file:$CWAGENT/etc/recipes.json" >/dev/null
fi

# Days left on the served certificate, to CloudWatch once a day (cert_days_left.py); the alarm
# recipes-certificate-expiring (infra/monitoring.yaml) emails at 7 days or fewer.
timer_changed=false
update_file /etc/systemd/system/recipes-cert-metric.service 0644 <<EOF && timer_changed=true
[Unit]
Description=Recipes: publish the days left on the served certificate to CloudWatch
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
Environment=HOME=/root
ExecStart=/usr/bin/python3 $ROOT/ops/cert_days_left.py --region $AWS_REGION $SITE_HOSTNAME
SyslogIdentifier=recipes-cert-metric
EOF
update_file /etc/systemd/system/recipes-cert-metric.timer 0644 <<'EOF' && timer_changed=true
[Unit]
Description=Recipes: daily certificate days-left metric

[Timer]
OnCalendar=daily
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
EOF
if $timer_changed; then
  systemctl daemon-reload
  systemctl start --no-block recipes-cert-metric.service
fi
systemctl enable --now recipes-cert-metric.timer

echo "setup-server: done"
