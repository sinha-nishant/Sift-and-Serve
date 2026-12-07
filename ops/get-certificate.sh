#!/usr/bin/env bash
# Gets the Let's Encrypt certificate for one or more hostnames, in webroot mode: certbot
# writes the challenge to /opt/recipes/acme, which the running container serves on port 80.
# The server serves a single certificate, so every name it answers for goes in one call
# (the first name names the certificate; --expand adds names to an existing one in place, so
# there is still only one certificate for certbot to renew). Run as root after the container
# is up:
#   sudo /opt/recipes/ops/get-certificate.sh next.sinhanishant.com
#   sudo /opt/recipes/ops/get-certificate.sh next.sinhanishant.com www.sinhanishant.com
#
# It first does a dry run against Let's Encrypt's staging server, so a broken setup can't
# use up the production rate limits. Safe to re-run: an existing certificate is kept until
# it is due for renewal. Certbot's timer renews it at 30 days left and runs the same hook.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
(( $# > 0 )) || { echo "usage: get-certificate.sh <hostname> [<hostname> ...]" >&2; exit 1; }
names=()
for name in "$@"; do names+=(-d "$name"); done

# No email: Let's Encrypt no longer sends expiry mail; a CloudWatch alarm watches expiry.
certonly=(certbot certonly --non-interactive --agree-tos --register-unsafely-without-email
  --webroot -w /opt/recipes/acme --expand "${names[@]}"
  --deploy-hook /opt/recipes/ops/install-cert.sh)

"${certonly[@]}" --dry-run
"${certonly[@]}" --keep-until-expiring

systemctl is-enabled certbot.timer
