#!/usr/bin/env bash
# Applies the image's Supabase migrations to the database in /opt/recipes/.env, in a one-off
# container from that image (spec §14, deploy step 2: after the pull, before the restart).
# Run as root: `sudo /opt/recipes/ops/migrate.sh recipes:<commit>`. Installed to
# /opt/recipes/ops/ by ops/setup-server.sh.
#
# The container runs supabase/apply-migrations.sh (the Supabase CLI's `db push`), the same
# command and files that were applied to recipes-dev first. A failure exits non-zero, so the
# deploy stops before restarting on the new image.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
IMAGE=${1:?usage: migrate.sh <image>}
ROOT=/opt/recipes

log() { logger -t recipes-migrate -- "$*"; echo "migrate: $*"; }

log "applying migrations from $IMAGE ($(docker image inspect -f '{{.Id}}' "$IMAGE"))"
# Locked down like the app container. The recipes network has IPv6, for Supabase's direct
# connection. HOME=/tmp: the CLI may look for its config there; the root filesystem is read-only.
docker run --rm --name recipes-migrate \
  --network recipes \
  --user 10001:10001 \
  --read-only --tmpfs /tmp -e HOME=/tmp \
  --cap-drop ALL --security-opt no-new-privileges \
  --env-file "$ROOT/.env" \
  "$IMAGE" /app/supabase/apply-migrations.sh
log "migrations applied"
