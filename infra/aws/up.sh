#!/bin/bash
# Create or update the AWS stack. Needs Docker, AWS CLI v2 (run `aws login` first) and GitHub CLI.
# Usage: SUFFIX=<something-unique> infra/aws/up.sh
set -euo pipefail
cd "$(dirname "$0")"
: "${SUFFIX:?set SUFFIX, it makes the bucket names unique}"
export AWS_REGION=us-east-1 AWS_PAGER=
STACK=gamebackend ASSETS=gamebackend-assets-$SUFFIX OPS=gamebackend-ops-$SUFFIX
KEY=${KEY:-$HOME/.ssh/gamebackend}
REPO=${REPO:-zeyad-shaban/cloud-racer}

[ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -C gamebackend -f "$KEY"
# GitHub's subject for new repositories contains numeric ids, so ask for it instead of guessing.
SUBJECT=$(gh api "repos/$REPO/actions/oidc/customization/sub" --jq .sub_claim_prefix):ref:refs/heads/main

upload_boot_files() { # the servers wait for these on their first start
  aws s3api wait bucket-exists --bucket "$OPS"
  aws s3 cp --only-show-errors host/deploy.sh "s3://$OPS/api/deploy.sh"
  aws s3 cp --only-show-errors host/mongo-init.js "s3://$OPS/db/mongo-init.js"
  if ! aws s3api head-object --bucket "$OPS" --key db/mongo.env >/dev/null 2>&1; then
    local root app; root=$(openssl rand -hex 24) app=$(openssl rand -hex 24)
    printf 'MONGO_INITDB_ROOT_USERNAME=root\nMONGO_INITDB_ROOT_PASSWORD=%s\nAPP_PASSWORD=%s\n' "$root" "$app" |
      aws s3 cp --only-show-errors - "s3://$OPS/db/mongo.env"
    printf 'MONGO_URI=mongodb://game-api:%s@10.0.2.10:27017/cloudracer\nMONGO_DB=cloudracer\nS3_REGION=us-east-1\nS3_BUCKET=%s\n' "$app" "$ASSETS" |
      aws s3 cp --only-show-errors - "s3://$OPS/api/backend.env"
  fi
  if ! aws s3api head-object --bucket "$OPS" --key db/mongo.tar.gz >/dev/null 2>&1; then
    docker pull -q --platform linux/amd64 mongo:7
    docker save mongo:7 | gzip -1 > /tmp/mongo.tar.gz
    aws s3 cp --only-show-errors /tmp/mongo.tar.gz "s3://$OPS/db/mongo.tar.gz" && rm /tmp/mongo.tar.gz
  fi
}

upload_boot_files &
aws cloudformation deploy --stack-name $STACK --template-file template.yaml \
  --capabilities CAPABILITY_NAMED_IAM --no-fail-on-empty-changeset --tags Project=gamebackend Owner=p1 \
  --parameter-overrides AssetsBucketName="$ASSETS" OpsBucketName="$OPS" GitHubSubject="$SUBJECT" \
    SshPublicKey="$(cat "$KEY.pub")" TeamCidr="${TEAM_CIDR:-$(curl -fsS https://checkip.amazonaws.com)/32}"
wait $!
aws cloudformation describe-stacks --stack-name $STACK --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output table
