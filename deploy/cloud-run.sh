#!/usr/bin/env bash
# Deploy the AuditPilot backend to Google Cloud Run.
#
# Run from the repo root, in Google Cloud Shell (gcloud is already signed in
# there) or anywhere `gcloud auth login` has been run:
#
#   ./deploy/cloud-run.sh PROJECT_ID [REGION]
#
# Safe to re-run: each step skips work that is already done, and the deploy
# itself creates a new revision. Cloud Build builds backend/Dockerfile, so no
# local Docker is needed.
#
# Optional environment overrides:
#   SERVICE          Cloud Run service name   (default: auditpilot-backend)
#   ALLOWED_ORIGINS  CORS origins, comma-separated
#                    (default: https://audit-pilot-ten.vercel.app)
set -euo pipefail

PROJECT_ID="${1:?usage: ./deploy/cloud-run.sh PROJECT_ID [REGION]}"
REGION="${2:-us-east1}"
SERVICE="${SERVICE:-auditpilot-backend}"
ALLOWED_ORIGINS="${ALLOWED_ORIGINS:-https://audit-pilot-ten.vercel.app}"
SECRET="gemini-api-key"

if [ ! -f backend/Dockerfile ]; then
  echo "Run this from the repository root." >&2
  exit 1
fi

gcloud config set project "$PROJECT_ID" >/dev/null

echo "Enabling APIs (first run takes a minute)..."
gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  secretmanager.googleapis.com

# The Gemini key lives in Secret Manager, never in an env var or the image.
# Without it, the Copy and Visual categories report "Analysis failed" and the
# rest of the audit still runs.
if ! gcloud secrets describe "$SECRET" >/dev/null 2>&1; then
  read -rsp "Gemini API key (input hidden; press Enter to skip): " GEMINI_KEY
  echo
  if [ -n "$GEMINI_KEY" ]; then
    printf '%s' "$GEMINI_KEY" | gcloud secrets create "$SECRET" \
      --replication-policy=automatic --data-file=-
  fi
  unset GEMINI_KEY
fi

SECRET_FLAGS=()
if gcloud secrets describe "$SECRET" >/dev/null 2>&1; then
  PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
  RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
  gcloud secrets add-iam-policy-binding "$SECRET" \
    --member="serviceAccount:${RUNTIME_SA}" \
    --role=roles/secretmanager.secretAccessor >/dev/null
  SECRET_FLAGS=(--set-secrets "GEMINI_API_KEY=${SECRET}:latest")
fi

# Why these flags:
#   --max-instances 1      Jobs live in one process's memory (jobs.py). With a
#                          second instance, a poll could land where its job
#                          doesn't exist and get a 404.
#   --no-cpu-throttling    The audit runs as a background task after
#                          POST /report/jobs has already answered. With
#                          request-only CPU, that task would barely run.
#   --min-instances 0      Scale to zero when idle, so it costs nothing then.
#                          The frontend pings /health on page load to hide the
#                          cold start.
#   --cpu 2 --memory 4Gi   One audit runs up to three Chromium processes at once.
#   MAX_CONCURRENT_AUDITS  Further audits queue as "pending" instead of
#                          running the single instance out of memory.
#   gen2                   Full Linux environment; Chromium is happier there.
# ALLOWED_ORIGINS contains commas, so the env var list uses "@" as its
# separator (the ^@^ prefix is gcloud's syntax for that).
gcloud run deploy "$SERVICE" \
  --source backend \
  --region "$REGION" \
  --allow-unauthenticated \
  --execution-environment gen2 \
  --cpu 2 \
  --memory 4Gi \
  --no-cpu-throttling \
  --min-instances 0 \
  --max-instances 1 \
  --timeout 300 \
  --set-env-vars "^@^ALLOWED_ORIGINS=${ALLOWED_ORIGINS}@MAX_CONCURRENT_AUDITS=1" \
  ${SECRET_FLAGS[@]+"${SECRET_FLAGS[@]}"} \
  --quiet

URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')"
echo
echo "Deployed: $URL"
echo "Health check:"
curl -fsS "$URL/health" && echo

cat <<NEXT

Next: in Vercel, set VITE_API_BASE_URL=$URL for the frontend project, then
redeploy it. The value is baked in at build time, so saving it is not enough.
NEXT
