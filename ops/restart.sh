#!/usr/bin/env bash
# (Re)starts the app container on the image tagged recipes:current. The one restart path:
# the deploy calls it after tagging a new image, and certbot's deploy hook calls it after
# installing a renewed certificate. Installed to /opt/recipes/ops/ by ops/setup-server.sh.
#
# It recreates the container rather than `docker restart`, so a new image or a changed .env
# takes effect. Any restart briefly takes the site down (accepted, spec §2).
set -euo pipefail

ROOT=/opt/recipes
NAME=recipes
IMAGE=recipes:current

log() { logger -t recipes-restart -- "$*"; echo "restart: $*"; }

wait_for_running_publishes() {
  # PLACEHOLDER (spec §7, added in the failures slice): wait up to about 3 min for running
  # Publishing stages to finish before stopping the container.
  :
}

docker image inspect "$IMAGE" >/dev/null || { log "no image $IMAGE; deploy one (ops/deploy.sh)"; exit 1; }

wait_for_running_publishes

log "restarting $NAME on $IMAGE ($(docker image inspect -f '{{.Id}}' "$IMAGE"))"
docker rm -f "$NAME" >/dev/null 2>&1 || true

# --restart unless-stopped: Docker starts it at boot and after any crash; a deliberate
# `docker stop` sticks. Ports 80/443 publish to unprivileged ports, so it runs as non-root
# with no capabilities at all.
docker run -d --name "$NAME" \
  --restart unless-stopped \
  --network recipes \
  -p 80:8080 -p 443:8443 \
  --user 10001:10001 \
  --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges \
  --env-file "$ROOT/.env" \
  -v "$ROOT/tls:/tls:ro" \
  -v "$ROOT/acme:/acme:ro" \
  --log-driver journald --log-opt tag=recipes \
  "$IMAGE" >/dev/null

log "started $NAME"
