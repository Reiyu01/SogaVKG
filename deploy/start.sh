#!/bin/sh
# Container entrypoint. On Render, RENDER_EXTERNAL_URL is the public https URL;
# use it for any URL setting that was left empty so one deploy needs no edits.
set -e
PUBLIC_URL="${SOGAVKG_PUBLIC_URL:-${RENDER_EXTERNAL_URL:-}}"
if [ -n "$PUBLIC_URL" ]; then
  : "${CORS_ALLOW_ORIGINS:=$PUBLIC_URL}"
  : "${SOGAVKG_FRONTEND_URL:=$PUBLIC_URL}"
  : "${SOGAVKG_API_BASE_URL:=$PUBLIC_URL}"
  : "${GOOGLE_OAUTH_REDIRECT_URI:=$PUBLIC_URL/integrations/google/callback}"
  export CORS_ALLOW_ORIGINS SOGAVKG_FRONTEND_URL SOGAVKG_API_BASE_URL GOOGLE_OAUTH_REDIRECT_URI
fi
# Persistent folders (a mounted disk in production).
for dir in "$SOGAVKG_DATA_DIR" "$SOGAVKG_PROJECT_MAPPING_DIR"; do
  [ -n "$dir" ] && mkdir -p "$dir"
done
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
