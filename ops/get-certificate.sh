#!/usr/bin/env bash
# Gets the Let's Encrypt certificate for a hostname, in webroot mode: certbot writes the
# challenge to /opt/recipes/acme, which the running container serves on port 80.
# Run as root after the container is up:
#   sudo /opt/recipes/ops/get-certificate.sh next.sinhanishant.com
#
# It first does a dry run against Let's Encrypt's staging server, so a broken setup can't
# use up the production rate limits. Safe to re-run: an existing certificate is kept until
# it is due for renewal. Certbot's timer renews it at 30 days left and runs the same hook.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
DOMAIN=${1:?usage: get-certificate.sh <hostname>}

# No email: Let's Encrypt no longer sends expiry mail; a CloudWatch alarm watches expiry.
certonly=(certbot certonly --non-interactive --agree-tos --register-unsafely-without-email
  --webroot -w /opt/recipes/acme -d "$DOMAIN"
  --deploy-hook /opt/recipes/ops/install-cert.sh)

"${certonly[@]}" --dry-run
"${certonly[@]}" --keep-until-expiring

systemctl is-enabled certbot.timer
