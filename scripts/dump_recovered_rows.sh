#!/usr/bin/env bash
# Dump recovered PostgreSQL rows using psql stdin so psql variable interpolation is
# performed by psql's input reader (not by the server-side -c command parser).
# Usage: dump_recovered_rows.sh CONTAINER PG_USER RUN_ID OUTPUT_FILE
set -euo pipefail

if [[ $# -ne 4 ]]; then
  echo "Usage: $0 CONTAINER PG_USER RUN_ID OUTPUT_FILE" >&2
  exit 2
fi

CONTAINER_NAME="$1"
PG_SUPERUSER="$2"
RUN_ID="$3"
OUTPUT_FILE="$4"

if [[ ! "$RUN_ID" =~ ^[a-zA-Z0-9._-]+$ ]]; then
  echo "ERROR: invalid run_id" >&2
  exit 2
fi

if [[ -z "$CONTAINER_NAME" || -z "$PG_SUPERUSER" || -z "$OUTPUT_FILE" ]]; then
  echo "ERROR: container, PostgreSQL user and output path must be non-empty" >&2
  exit 2
fi

umask 077
: > "$OUTPUT_FILE"
chmod 0600 "$OUTPUT_FILE"

# psql reads this SQL on stdin. The :'run_id' value is quoted by psql itself,
# avoiding shell interpolation and avoiding psql -c's server-command parsing path.
docker exec -i "$CONTAINER_NAME" psql \
  -U "$PG_SUPERUSER" \
  -d restoreproof \
  -v "run_id=$RUN_ID" \
  -v ON_ERROR_STOP=1 \
  -At \
  -F $'\t' \
  > "$OUTPUT_FILE" <<'SQL'
SELECT sequence, payload::text, payload_sha256
FROM restoreproof.committed_writes
WHERE run_id = :'run_id'
ORDER BY sequence ASC;
SQL
