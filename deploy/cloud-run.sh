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

# The key that signs finished reports, so the PDF endpoint renders only
# reports this server produced (backend/report_signing.py). Generated once
# and kept in Secret Manager, so reports stay exportable across restarts.
SIGNING_SECRET="report-signing-key"
if ! gcloud secrets describe "$SIGNING_SECRET" >/dev/null 2>&1; then
  openssl rand -hex 32 | tr -d '\n' | gcloud secrets create "$SIGNING_SECRET" \
    --replication-policy=automatic --data-file=-
fi

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
grant_access() {
  gcloud secrets add-iam-policy-binding "$1" \
    --member="serviceAccount:${RUNTIME_SA}" \
    --role=roles/secretmanager.secretAccessor >/dev/null
}

grant_access "$SIGNING_SECRET"
SECRETS="REPORT_SIGNING_KEY=${SIGNING_SECRET}:latest"
if gcloud secrets describe "$SECRET" >/dev/null 2>&1; then
  grant_access "$SECRET"
  SECRETS="${SECRETS},GEMINI_API_KEY=${SECRET}:latest"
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
#   MAX_CONCURRENT_PDFS    Each PDF export launches its own headless browser;
#                          one at a time leaves headroom next to a running audit.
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
  --set-env-vars "^@^ALLOWED_ORIGINS=${ALLOWED_ORIGINS}@MAX_CONCURRENT_AUDITS=1@MAX_CONCURRENT_PDFS=1" \
  --set-secrets "$SECRETS" \
  --quiet

# The deploy is done at this point. A long build can outlive Cloud Shell's
# sign-in, so don't let a failed lookup or health check read as a failed deploy.
URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)' 2>/dev/null || true)"
echo
if [ -z "$URL" ]; then
  echo "Deployed. Use the \"Service URL\" printed above (the lookup here failed, often"
  echo "because Cloud Shell's sign-in expired during the build; that doesn't affect the deploy)."
  URL="<Service URL>"
else
  echo "Deployed: $URL"
  echo "Health check (the first request after a deploy can take a few seconds):"
  curl -fsS --max-time 60 "$URL/health" && echo || echo "Health check didn't answer yet; open $URL/health in a browser."
fi

cat <<NEXT

Cloud Run gives a service two URLs (the "Service URL" above and this one);
both reach the same revision. If the frontend already points at either, there
is nothing to change. Otherwise, for a first deploy: in Vercel, set
VITE_API_BASE_URL=$URL for the frontend project, then redeploy it. The value
is baked in at build time, so saving it is not enough.
NEXT
