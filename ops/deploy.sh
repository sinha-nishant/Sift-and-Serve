#!/usr/bin/env bash
# Deploys one commit's image (spec §14, Releases). Run as root by the Systems Manager document
# `recipes-deploy` (infra/deploy.yaml), from a copy of the image's own /app/ops, so each commit
# deploys with its own scripts:
#
#   deploy.sh <full commit sha>
#
# Steps; any failure stops the deploy before the restart, and the old container keeps running:
#   0. setup-server.sh: packages, ECR credential helper, the scripts into /opt/recipes/ops
#   1. pull the commit's image from ECR
#   2. rebuild /opt/recipes/.env from Parameter Store ($PARAMETER_PATH in settings.sh)
#   3. apply the image's migrations in a one-off container (migrate.sh)
#   4. tag it recipes:current and restart.sh (which waits for running Publishes first)
#   5. check /recipes/api/health on the new container (200: the database is reachable; and the
#      renderer answers, #82)
#
# Rollback: deploy the previous commit's SHA (its image is still in ECR, the last 10 are kept).
# Never prints .env values: write_env.py prints names only, migrate.sh redacts URLs.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
SHA=${1:?usage: deploy.sh <full commit sha>}
[[ $SHA =~ ^[0-9a-f]{40}$ ]] || { echo "deploy: not a full commit SHA: $SHA" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=ops/settings.sh
. "$HERE/settings.sh"
IMAGE=$REPOSITORY:$SHA
OPS=/opt/recipes/ops
export HOME=/root  # Run Command may leave it unset; docker and boto3 read ~/.docker and ~/.aws

log() { logger -t recipes-deploy -- "$*"; echo "deploy: $*"; }

log "deploying $SHA"
"$HERE/setup-server.sh"

log "1. pull $IMAGE"
docker pull -q "$IMAGE"

log "2. .env from Parameter Store $PARAMETER_PATH"
python3 "$OPS/write_env.py" --region "$AWS_REGION" "$PARAMETER_PATH" /opt/recipes/.env

log "3. migrations"
"$OPS/migrate.sh" "$IMAGE"

log "4. restart"
docker tag "$IMAGE" recipes:current
"$OPS/restart.sh"

log "5. health"
# 200 (the database answers) and the renderer, the container's second process, answering too
# (#82): recipe pages are served without it, but a deploy that can't run it is a failed deploy.
healthy=
for _ in $(seq 30); do
  if body=$(curl -fsSk --max-time 5 https://127.0.0.1/recipes/api/health 2>/dev/null) \
    && [[ $body == *'"renderer":"ok"'* ]]; then
    healthy=1
    log "healthy: $body"
    break
  fi
  sleep 2
done
[[ -n $healthy ]] || {
  log "the new container did not answer /recipes/api/health with 200 and the renderer ok in 60 s (last: ${body:-no answer})"
  exit 1
}

# Keep this image and the 2 newest others for a quick local rollback; ECR keeps 10.
docker image ls --format '{{.Repository}}:{{.Tag}}' "$REPOSITORY" | grep -vx "$IMAGE" | tail -n +3 \
  | xargs -r docker image rm >/dev/null 2>&1 || true
docker image prune -f >/dev/null

log "deployed $SHA; the recipes container runs revision $(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' recipes)"
