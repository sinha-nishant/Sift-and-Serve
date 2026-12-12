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

# Spec §6 "Restarts wait" and §14 deploy step 3: wait up to about 3 min for running Publishing
# stages and Recipe chat calls before stopping the container. The one check is
# `python -m recipes_api.stage_check` (running stages and chat calls that aren't stuck, and
# just-queued stages), run in a one-off container from the image about to start, locked down like
# migrate.sh's. If it can't answer, the restart goes ahead: a stage it cuts off is marked
# interrupted when the app starts, and offers Retry; a chat call it cuts off is marked
# interrupted and uncounted (spec-reader-chat §10.5).
WAIT_SECONDS=${WAIT_SECONDS:-180}
CHECK_EVERY=10

running_stages() {
  docker run --rm --name "recipes-stage-check-$$" \
    --network recipes \
    --user 10001:10001 \
    --read-only --tmpfs /tmp \
    --cap-drop ALL --security-opt no-new-privileges \
    --env-file "$ROOT/.env" \
    "$IMAGE" python -m recipes_api.stage_check
}

wait_for_running_publishes() {
  if [[ -z $(docker ps -q --filter "name=^${NAME}$") ]]; then
    return  # nothing running to cut off
  fi
  local deadline=$((SECONDS + WAIT_SECONDS)) count
  while :; do
    if ! count=$(running_stages); then
      log "couldn't check for running Publishing stages; restarting anyway"
      return
    fi
    if [[ $count == 0 ]]; then
      return
    fi
    if ((SECONDS >= deadline)); then
      log "$count Publishing stage(s) still running after ${WAIT_SECONDS} s; restarting anyway"
      return
    fi
    log "waiting for $count running Publishing stage(s)"
    sleep "$CHECK_EVERY"
  done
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
