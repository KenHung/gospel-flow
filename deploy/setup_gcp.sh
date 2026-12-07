#!/usr/bin/env bash
# Reproducible one-time GCP project, Firestore, Artifact Registry, IAM, and 100 HKD budget setup.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-needgod-flow}"
PROJECT_NAME="${PROJECT_NAME:-NeedGod Flow}"
REGION="${REGION:-asia-east2}"
BILLING_ACCOUNT="${BILLING_ACCOUNT:-01655E-3ECAD3-CAD6AB}"
BUDGET_AMOUNT="${BUDGET_AMOUNT:-100HKD}"
REPO_NAME="${REPO_NAME:-gospel-flow}"
SA_NAME="${SA_NAME:-gospel-flow-runner}"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "==> Creating project ${PROJECT_ID} (if not exists)..."
gcloud projects describe "${PROJECT_ID}" >/dev/null 2>&1 || \
  gcloud projects create "${PROJECT_ID}" --name="${PROJECT_NAME}"

PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"

echo "==> Linking billing account ${BILLING_ACCOUNT}..."
gcloud billing projects link "${PROJECT_ID}" --billing-account="${BILLING_ACCOUNT}"

echo "==> Enabling required GCP APIs..."
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  firestore.googleapis.com \
  aiplatform.googleapis.com \
  logging.googleapis.com \
  monitoring.googleapis.com \
  billingbudgets.googleapis.com \
  iam.googleapis.com \
  --project="${PROJECT_ID}"

echo "==> Creating ${BUDGET_AMOUNT} monthly billing budget..."
gcloud billing budgets create \
  --billing-project="${PROJECT_ID}" \
  --billing-account="${BILLING_ACCOUNT}" \
  --display-name="${PROJECT_NAME} ${BUDGET_AMOUNT} Monthly Budget" \
  --budget-amount="${BUDGET_AMOUNT}" \
  --filter-projects="projects/${PROJECT_NUMBER}" \
  --threshold-rule=percent=0.5 \
  --threshold-rule=percent=0.8 \
  --threshold-rule=percent=0.9 \
  --threshold-rule=percent=1.0 \
  --threshold-rule=percent=1.0,basis=forecasted-spend

echo "==> Creating Firestore Native database in ${REGION}..."
gcloud firestore databases describe --database="(default)" --project="${PROJECT_ID}" >/dev/null 2>&1 || \
  gcloud firestore databases create --database="(default)" --location="${REGION}" --type=firestore-native --project="${PROJECT_ID}"

echo "==> Creating Artifact Registry repo ${REPO_NAME} in ${REGION}..."
gcloud artifacts repositories describe "${REPO_NAME}" --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1 || \
  gcloud artifacts repositories create "${REPO_NAME}" \
    --repository-format=docker \
    --location="${REGION}" \
    --description="NeedGod Flow backend container images" \
    --project="${PROJECT_ID}"

echo "==> Creating least-privilege service account ${SA_EMAIL}..."
gcloud iam service-accounts describe "${SA_EMAIL}" --project="${PROJECT_ID}" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "${SA_NAME}" \
    --display-name="NeedGod Flow Cloud Run Runner" \
    --project="${PROJECT_ID}"

for ROLE in roles/datastore.user roles/aiplatform.user roles/logging.logWriter; do
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="${ROLE}" \
    --condition=None >/dev/null
done

echo "==> Setup complete for project ${PROJECT_ID} (${PROJECT_NUMBER})."
