#!/usr/bin/env bash
# Build via Cloud Build and deploy the NeedGod roleplay backend to Cloud Run.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-needgod-flow}"
REGION="${REGION:-asia-east2}"
REPO_NAME="${REPO_NAME:-gospel-flow}"
SERVICE_NAME="${SERVICE_NAME:-needgod-flow-api}"
SA_EMAIL="${SA_EMAIL:-gospel-flow-runner@${PROJECT_ID}.iam.gserviceaccount.com}"
LLM_MODEL="${LLM_MODEL:-gemini-3.8-flash}"
LLM_THINKING_LEVEL="${LLM_THINKING_LEVEL:-LOW}"
VERTEX_LOCATION="${VERTEX_LOCATION:-asia-northeast1}"
ALLOWED_ORIGINS="${ALLOWED_ORIGINS:-https://kenhung.github.io,http://127.0.0.1:8000,http://localhost:8000}"
DAILY_BUDGET_HKD="${DAILY_BUDGET_HKD:-20.0}"

IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO_NAME}/${SERVICE_NAME}:latest"

echo "==> Building image ${IMAGE} via Cloud Build..."
gcloud builds submit \
  --project="${PROJECT_ID}" \
  --region="${REGION}" \
  --tag="${IMAGE}" \
  .

echo "==> Deploying ${SERVICE_NAME} to Cloud Run (${REGION})..."
gcloud run deploy "${SERVICE_NAME}" \
  --project="${PROJECT_ID}" \
  --region="${REGION}" \
  --image="${IMAGE}" \
  --service-account="${SA_EMAIL}" \
  --allow-unauthenticated \
  --min-instances=0 \
  --max-instances=5 \
  --concurrency=20 \
  --cpu=1 \
  --memory=512Mi \
  --timeout=120 \
  --set-env-vars="^@^GCP_PROJECT=${PROJECT_ID}@VERTEX_LOCATION=${VERTEX_LOCATION}@LLM_PROVIDER=vertex@LLM_MODEL=${LLM_MODEL}@LLM_THINKING_LEVEL=${LLM_THINKING_LEVEL}@STORE_BACKEND=firestore@SERVE_STATIC=false@ALLOWED_ORIGINS=${ALLOWED_ORIGINS}@DAILY_BUDGET_HKD=${DAILY_BUDGET_HKD}"

URL="$(gcloud run services describe "${SERVICE_NAME}" --project="${PROJECT_ID}" --region="${REGION}" --format='value(status.url)')"
echo "==> Deployed URL: ${URL}"
