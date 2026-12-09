#!/usr/bin/env bash
set -euo pipefail

project=${1:?Usage: bash deploy-cloud-run.sh PROJECT_ID [REGION]}
region=${2:-us-central1}
service=findery-detective
cd -- "$(dirname -- "$0")"

project_number=$(gcloud projects describe "$project" --format='value(projectNumber)')
host="${service}-${project_number}.${region}.run.app"
gcloud run deploy "$service" \
  --project "$project" --region "$region" --source . \
  --allow-unauthenticated --ingress=all \
  --cpu 1 --memory 512Mi --concurrency 8 --min-instances 0 --max-instances 1 \
  --set-env-vars "FINDERY_PUBLIC_HOST=$host" --quiet

url=$(gcloud run services describe "$service" --project "$project" --region "$region" --format='value(status.url)')
if [[ "$url" != "https://$host" ]]; then
  host=${url#https://}
  gcloud run services update "$service" --project "$project" --region "$region" \
    --update-env-vars "FINDERY_PUBLIC_HOST=$host" --quiet
fi

bootstrap=$(curl --fail --silent --show-error --retry 3 "$url/api/bootstrap")
python3 -c 'import json,sys; config=json.load(sys.stdin); assert config["hosted"] and config["demo"] and config["user"] is None' <<<"$bootstrap"
printf 'Verified public Cloud Run URL: %s\n' "$url"
