#!/usr/bin/env bash
# Upload web/ to the stack's private bucket and refresh CloudFront.
# Run after `sam deploy`, with credentials loaded (e.g. eval "$(aws configure export-credentials --profile es-estafa --format env)").
set -euo pipefail
STACK=${STACK:-es-estafa}
REGION=${AWS_REGION:-us-east-2}
out() { aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
          --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
BUCKET=$(out WebBucketName)
DIST=$(out WebDistributionId)
cd "$(dirname "$0")/../web"
aws s3 sync . "s3://$BUCKET/" --delete --region "$REGION" --cache-control "public, max-age=300"
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/*" --query Invalidation.Id --output text
echo "Live at $(out WebUrl)"
