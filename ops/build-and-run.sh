#!/usr/bin/env bash
# Builds the image from a copy of the repo on the server, tags it recipes:current and
# restarts the container on it. Run as root: `sudo ops/build-and-run.sh <commit>`.
#
# TEMPORARY (until the deploy slice, #39): spec §14 says the server never builds; GitHub
# Actions will build one image per commit and the deploy will pull it instead. Only the
# `docker build` line changes then: migrate, tag recipes:<commit> as current, restart.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
COMMIT=${1:?usage: build-and-run.sh <commit>}
cd "$(dirname "$0")/.."

docker build --pull --label "org.opencontainers.image.revision=$COMMIT" -t "recipes:$COMMIT" .
/opt/recipes/ops/migrate.sh "recipes:$COMMIT"
docker tag "recipes:$COMMIT" recipes:current
/opt/recipes/ops/restart.sh
