#!/usr/bin/env bash
set -euo pipefail

: "${APP_ECR_REPO:?APP_ECR_REPO is required}"
: "${APP_CLUSTER:?APP_CLUSTER is required}"
: "${APP_SERVICE:?APP_SERVICE is required}"
: "${AWS_DEFAULT_REGION:?AWS_DEFAULT_REGION is required}"

IMAGE_TAG="${COMMIT_ID:-local}"

# Agent identities (backend/board): bake the live state of the running app into the image as
# a fallback in case no task is serving when the new one starts (see backend/board/sync.py).
BOARD_PEER_URL="${BOARD_PEER_URL:-https://d31hwvaa0dwkwk.cloudfront.net}"
if curl -fsS --max-time 15 "${BOARD_PEER_URL}/board/export.json" -o backend/board/snapshot.json; then
  echo "Board snapshot saved ($(wc -c < backend/board/snapshot.json) bytes)"
else
  echo "Board snapshot unavailable (first deploy or board down); continuing without it"
  rm -f backend/board/snapshot.json
fi
# Same for the shared evidence record (backend/evidence/sync.py, ADR 0015).
if curl -fsS --max-time 15 "${BOARD_PEER_URL}/evidence/export.json" -o backend/evidence/snapshot.json; then
  echo "Evidence snapshot saved ($(wc -c < backend/evidence/snapshot.json) bytes)"
else
  echo "Evidence snapshot unavailable (first deploy with the record or app down); continuing without it"
  rm -f backend/evidence/snapshot.json
fi

echo "Building participant image ${APP_ECR_REPO}:${IMAGE_TAG}"
aws ecr get-login-password --region "$AWS_DEFAULT_REGION" |
  docker login --username AWS --password-stdin "${APP_ECR_REPO%%/*}"
docker build -t "${APP_ECR_REPO}:${IMAGE_TAG}" .
docker push "${APP_ECR_REPO}:${IMAGE_TAG}"
# The moving tag the service's task definition pulls. The shared (v1) app pulls :latest; the
# private v2 app (hk-core-v2-app, docs/wiki/testing-deploy.md) pulls :v2, so a v2 build
# (LATEST_TAG=v2 APP_SERVICE=hk-core-v2-app) never changes what the shared link runs.
LATEST_TAG="${LATEST_TAG:-latest}"
docker tag "${APP_ECR_REPO}:${IMAGE_TAG}" "${APP_ECR_REPO}:${LATEST_TAG}"
docker push "${APP_ECR_REPO}:${LATEST_TAG}"

aws ecs update-service \
  --cluster "$APP_CLUSTER" \
  --service "$APP_SERVICE" \
  --desired-count 1 \
  --force-new-deployment \
  --region "$AWS_DEFAULT_REGION" >/dev/null

echo "Participant service deployment requested."
