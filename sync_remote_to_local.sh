#!/usr/bin/env bash
# sync_remote_to_local.sh
# -----------------------
# Copy only the amazon_promos data from remote → local, keeping local schema intact.

set -euo pipefail

# 1) Load environment variables from .env, filtering only valid KEY=VALUE lines
if [[ ! -f ".env" ]]; then
  echo "❌  .env file not found in $(pwd)."
  exit 1
fi
# Export only lines matching KEY=VALUE (ignores comments or malformed lines)
export $(grep -E '^[[:space:]]*[A-Za-z_][A-Za-z0-9_]*=' .env | xargs)

# 2) Confirm required variables are set
: "${REMOTE_HOST:?REMOTE_HOST must be set in .env}"
: "${REMOTE_PORT:?REMOTE_PORT must be set in .env}"
: "${REMOTE_DB:?REMOTE_DB must be set in .env}"
: "${REMOTE_USER:?REMOTE_USER must be set in .env}"
: "${REMOTE_PASS:?REMOTE_PASS must be set in .env}"
: "${LOCAL_HOST:?LOCAL_HOST must be set in .env}"
: "${LOCAL_PORT:?LOCAL_PORT must be set in .env}"
: "${LOCAL_DB:?LOCAL_DB must be set in .env}"
: "${LOCAL_USER:?LOCAL_USER must be set in .env}"
: "${LOCAL_PASS:?LOCAL_PASS must be set in .env}"

# 3) Dump remote data-only and import into local
echo "🌐  Syncing 'amazon_promos' from ${REMOTE_USER}@${REMOTE_HOST}:${REMOTE_PORT}/${REMOTE_DB} to local ${LOCAL_USER}@${LOCAL_HOST}:${LOCAL_PORT}/${LOCAL_DB}..."

mysqldump \
  -h "$REMOTE_HOST" \
  -P "$REMOTE_PORT" \
  -u "$REMOTE_USER" \
  -p"$REMOTE_PASS" \
  --no-create-info \
  "$REMOTE_DB" amazon_promos \
| mysql \
  -h "$LOCAL_HOST" \
  -P "$LOCAL_PORT" \
  -u "$LOCAL_USER" \
  -p"$LOCAL_PASS" \
  "$LOCAL_DB"

echo "✅  Data sync complete: 'amazon_promos' → '${LOCAL_DB}'. Rows transferred:"
# Display row count on local for confirmation
mysql -h "$LOCAL_HOST" -P "$LOCAL_PORT" \
      -u "$LOCAL_USER" -p"$LOCAL_PASS" \
      -e "SELECT COUNT(*) AS row_count FROM amazon_promos;" \
      "$LOCAL_DB"
