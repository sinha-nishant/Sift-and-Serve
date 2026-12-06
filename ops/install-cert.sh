#!/usr/bin/env bash
# Certbot's deploy hook: runs after a certificate is issued or renewed, as root, with
# RENEWED_LINEAGE=/etc/letsencrypt/live/<domain>. Installed to /opt/recipes/ops/.
#
# Certbot's live/ and archive/ folders stay root-only. The container's user (recipes,
# uid 10001) reads a copy in /opt/recipes/tls, owned root:recipes, mode 0640.
set -euo pipefail

: "${RENEWED_LINEAGE:?run by certbot as --deploy-hook}"
TLS=/opt/recipes/tls

for file in fullchain.pem privkey.pem; do
  install -o root -g recipes -m 0640 "$RENEWED_LINEAGE/$file" "$TLS/.$file.new"
  mv -f "$TLS/.$file.new" "$TLS/$file"
done
logger -t recipes-certbot -- "installed certificate from $RENEWED_LINEAGE into $TLS"

exec /opt/recipes/ops/restart.sh
