#!/usr/bin/env bash
# Makes the Lightsail Email contact method that Lightsail alarms send to (us-east-1). Lightsail
# alarms can't send to SNS, and CloudFormation has no resource for contact methods, so this is
# the one step outside a stack. Run it once before deploying recipes-monitoring:
#
#   infra/lightsail-contact.sh <address>
#
# Lightsail emails the address a verification link; alarms are only sent once it is clicked.
# Re-running with the same address does nothing. A region has at most one Email contact
# method: to change the address, delete it first (aws lightsail delete-contact-method
# --protocol Email) and run this again.
set -euo pipefail

ADDRESS=${1:?usage: lightsail-contact.sh <address>}
export AWS_REGION=${AWS_REGION:-us-east-1}

current=$(aws lightsail get-contact-methods --protocols Email \
  --query 'contactMethods[0].[contactEndpoint,status]' --output text)
if [[ $current == "None" || -z $current ]]; then
  aws lightsail create-contact-method --protocol Email --contact-endpoint "$ADDRESS" >/dev/null
  echo "created; Lightsail sent a verification email: click its link"
elif [[ ${current%%$'\t'*} == "$ADDRESS" ]]; then
  echo "exists, status ${current##*$'\t'}"
else
  echo "another Email contact method exists in $AWS_REGION; delete it first" >&2
  exit 1
fi
