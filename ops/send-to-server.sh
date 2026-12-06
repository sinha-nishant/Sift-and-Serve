#!/usr/bin/env bash
# From the Mac: sends the committed HEAD to the server, runs setup-server.sh and
# build-and-run.sh there. Uncommitted changes are not sent.
#
# TEMPORARY: uses SSH, which closes once Systems Manager takes over (spec §2), and builds on
# the server; the deploy slice (#39) replaces this with GitHub Actions and Run Command.
set -euo pipefail

HOST=${RECIPES_HOST:-ubuntu@184.195.232.208}
KEY=${RECIPES_SSH_KEY:-$HOME/.ssh/recipes-lightsail}
cd "$(git rev-parse --show-toplevel)"
COMMIT=$(git rev-parse --short=12 HEAD)
SRC=/tmp/recipes-src-$COMMIT

git archive --format=tar HEAD | ssh -i "$KEY" "$HOST" "
  set -e
  rm -rf $SRC && mkdir -p $SRC && tar -x -C $SRC
  sudo $SRC/ops/setup-server.sh
  sudo $SRC/ops/build-and-run.sh $COMMIT
  rm -rf $SRC
"
