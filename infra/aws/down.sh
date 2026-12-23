#!/bin/bash
# Delete everything up.sh created, including all game data. Usage: SUFFIX=<same as up.sh> infra/aws/down.sh
set -euo pipefail
: "${SUFFIX:?set SUFFIX to the value used with up.sh}"
export AWS_REGION=us-east-1 AWS_PAGER=
for bucket in gamebackend-assets-$SUFFIX gamebackend-ops-$SUFFIX; do
  aws s3 rm --recursive --only-show-errors "s3://$bucket" || true
done
aws cloudformation delete-stack --stack-name gamebackend
aws cloudformation wait stack-delete-complete --stack-name gamebackend
echo "Left with tag Project=gamebackend (terminated servers stay listed for about an hour):"
aws resourcegroupstaggingapi get-resources --tag-filters Key=Project,Values=gamebackend --query 'ResourceTagMappingList[].ResourceARN' --output text
