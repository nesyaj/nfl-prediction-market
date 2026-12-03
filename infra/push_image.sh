#!/usr/bin/env bash
# Build the dashboard image for AWS (linux/amd64) and push it to ECR.
# Usage (from the repo root, Docker Desktop running):  bash infra/push_image.sh
# Needs: AWS CLI profile "nfl-project" with permission to push to the nfl-dashboard ECR repository.
# After it finishes: ECS -> nfl-dashboard service -> Update service -> Force new deployment.
set -euo pipefail

ACCOUNT_ID="967172220875"
REGION="us-east-1"
PROFILE="${AWS_PROFILE:-nfl-project}"
REPO="nfl-dashboard"
REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"
IMAGE="${REGISTRY}/${REPO}:latest"

echo "Logging Docker in to ${REGISTRY} ..."
aws ecr get-login-password --region "${REGION}" --profile "${PROFILE}" \
  | docker login --username AWS --password-stdin "${REGISTRY}"

echo "Building and pushing ${IMAGE} (linux/amd64) ..."
docker buildx build --platform linux/amd64 -t "${IMAGE}" --push .

echo "Done. Now force a new deployment of the nfl-dashboard ECS service."
