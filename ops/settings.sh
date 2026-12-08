# shellcheck shell=bash disable=SC2034  # used by the scripts that source this
# Settings shared by the server scripts (sourced by deploy.sh and setup-server.sh).

# Where the app's .env comes from (ops/write_env.py). /recipes/prod since launch (2026-12-07,
# spec §14), together with the ParameterPath of the recipes-ssm stack (infra/ssm.yaml). The names it must hold are write_env.py's
# REQUIRED: the Supabase settings, AUTHOR_USER_ID and OPENROUTER_KEY (the AI key, spec §2).
PARAMETER_PATH=/recipes/prod

# The private ECR repository GitHub Actions pushes one image per commit to (infra/deploy.yaml).
AWS_REGION=us-east-1
REGISTRY=682933273948.dkr.ecr.$AWS_REGION.amazonaws.com
REPOSITORY=$REGISTRY/recipes

# The hostname the site is served on: the daily certificate check (cert_days_left.py) measures
# the certificate served for it. www.sinhanishant.com since the cut-over (2026-12-07), together
# with the FullyQualifiedDomainName of the recipes-monitoring stack (infra/monitoring.yaml).
SITE_HOSTNAME=www.sinhanishant.com
