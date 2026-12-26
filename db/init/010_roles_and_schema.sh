#!/usr/bin/env bash
set -Eeuo pipefail

: "${APP_DB_PASSWORD:?APP_DB_PASSWORD must be set for local initialization}"

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=ON_ERROR_STOP=1 \
  --set=db_name="$POSTGRES_DB" <<'SQL'
\getenv app_password APP_DB_PASSWORD
CREATE ROLE restoreproof_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE restoreproof_app
  LOGIN PASSWORD :'app_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;

REVOKE ALL ON DATABASE :"db_name" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db_name" TO restoreproof_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA restoreproof AUTHORIZATION restoreproof_owner;
SET ROLE restoreproof_owner;

CREATE TABLE restoreproof.run_metadata (
  run_id UUID PRIMARY KEY,
  seed TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE restoreproof.append_batches (
  run_id UUID NOT NULL REFERENCES restoreproof.run_metadata(run_id),
  batch_id UUID NOT NULL,
  first_sequence BIGINT NOT NULL,
  last_sequence BIGINT NOT NULL,
  item_count INTEGER NOT NULL CHECK (item_count > 0),
  committed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (run_id, batch_id),
  CHECK (last_sequence >= first_sequence),
  CHECK (last_sequence - first_sequence + 1 = item_count)
);

CREATE TABLE restoreproof.committed_writes (
  run_id UUID NOT NULL REFERENCES restoreproof.run_metadata(run_id),
  sequence BIGINT NOT NULL CHECK (sequence > 0),
  batch_id UUID NOT NULL,
  idempotency_key TEXT NOT NULL,
  payload JSONB NOT NULL,
  payload_sha256 TEXT NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
  committed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (run_id, sequence),
  UNIQUE (run_id, idempotency_key),
  FOREIGN KEY (run_id, batch_id)
    REFERENCES restoreproof.append_batches(run_id, batch_id)
    DEFERRABLE INITIALLY DEFERRED
);

CREATE INDEX committed_writes_run_sequence_idx
  ON restoreproof.committed_writes (run_id, sequence);

RESET ROLE;
GRANT USAGE ON SCHEMA restoreproof TO restoreproof_app;
GRANT SELECT, INSERT ON restoreproof.run_metadata TO restoreproof_app;
-- SELECT ... FOR UPDATE requires UPDATE privilege on at least one column.
-- Grant only a harmless metadata column, not blanket UPDATE on the table.
GRANT UPDATE (updated_at) ON restoreproof.run_metadata TO restoreproof_app;
GRANT SELECT, INSERT ON restoreproof.append_batches TO restoreproof_app;
GRANT SELECT, INSERT ON restoreproof.committed_writes TO restoreproof_app;
ALTER DEFAULT PRIVILEGES FOR ROLE restoreproof_owner IN SCHEMA restoreproof
  GRANT SELECT, INSERT ON TABLES TO restoreproof_app;
SQL
