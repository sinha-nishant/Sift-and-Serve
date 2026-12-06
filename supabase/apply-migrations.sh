#!/usr/bin/env bash
# Applies supabase/migrations/ to the database in the environment, with the Supabase CLI's
# `db push` (it records each migration in supabase_migrations.schema_migrations and skips
# those already applied). The same files and command run everywhere (spec §14):
#
#   - Production: in a one-off container from the commit's image, before the app restarts
#     (ops/migrate.sh on the server). The image has the CLI at /usr/local/bin/supabase.
#   - recipes-dev, from the Mac, first: `supabase/apply-migrations.sh` from the repo root,
#     with .env holding recipes-dev's values and the CLI on PATH (or SUPABASE_CLI=<path>).
#
# It uses SUPABASE_DIRECT_DB_URL (IPv6), or SUPABASE_SESSION_POOLER_DB_URL (IPv4) when the
# direct one is empty or USE_SESSION_POOLER=1. Pass --dry-run to list what would be applied.
# The URL holds the database password, so it is never echoed, and the CLI's output has any
# postgres:// URL or password= redacted.
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ -z ${SUPABASE_DIRECT_DB_URL:-}${SUPABASE_SESSION_POOLER_DB_URL:-} && -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

if [[ ${USE_SESSION_POOLER:-0} == 1 || -z ${SUPABASE_DIRECT_DB_URL:-} ]]; then
  db_url=${SUPABASE_SESSION_POOLER_DB_URL:-}
  which="session pooler"
else
  db_url=$SUPABASE_DIRECT_DB_URL
  which="direct connection"
fi
[[ -n $db_url ]] || { echo "apply-migrations: set SUPABASE_DIRECT_DB_URL or SUPABASE_SESSION_POOLER_DB_URL" >&2; exit 1; }

echo "apply-migrations: pushing supabase/migrations over the $which"
# Opt out of telemetry; --yes because there is no one to answer the prompt.
export SUPABASE_TELEMETRY_DISABLED=1 DO_NOT_TRACK=1
"${SUPABASE_CLI:-supabase}" db push --workdir . --remote="$db_url" --skip-vault --yes "$@" 2>&1 \
  | sed -E -e 's#postgres(ql)?://[^[:space:]"'"'"']*#postgresql://[redacted]#g' \
      -e 's#password=[^[:space:]]*#password=[redacted]#g'
