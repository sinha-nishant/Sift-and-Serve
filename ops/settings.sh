# shellcheck shell=bash disable=SC2034  # used by the scripts that source this
# Settings shared by the server scripts (sourced by deploy.sh and setup-server.sh).

# Where the app's .env comes from (ops/write_env.py). recipes-dev until launch; at launch
# change this one line to /recipes/prod (spec §14). The names it must hold are write_env.py's
# REQUIRED: the Supabase settings, AUTHOR_USER_ID and OPENROUTER_KEY (the AI key, spec §2).
PARAMETER_PATH=/recipes/dev

# The private ECR repository GitHub Actions pushes one image per commit to (infra/deploy.yaml).
AWS_REGION=us-east-1
REGISTRY=682933273948.dkr.ecr.$AWS_REGION.amazonaws.com
REPOSITORY=$REGISTRY/recipes

# The hostname the site is served on: the daily certificate check (cert_days_left.py) measures
# the certificate served for it. www.sinhanishant.com from cut-over, together with the
# FullyQualifiedDomainName of the recipes-monitoring stack (infra/monitoring.yaml).
SITE_HOSTNAME=next.sinhanishant.com
