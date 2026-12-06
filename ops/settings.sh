# shellcheck shell=bash disable=SC2034  # used by the scripts that source this
# Settings shared by the server scripts (sourced by deploy.sh and setup-server.sh).

# Where the app's .env comes from (ops/write_env.py). recipes-dev until launch; at launch
# change this one line to /recipes/prod (spec §14).
PARAMETER_PATH=/recipes/dev

# The private ECR repository GitHub Actions pushes one image per commit to (infra/deploy.yaml).
AWS_REGION=us-east-1
REGISTRY=682933273948.dkr.ecr.$AWS_REGION.amazonaws.com
REPOSITORY=$REGISTRY/recipes
