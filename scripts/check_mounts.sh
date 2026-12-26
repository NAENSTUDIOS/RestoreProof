#!/usr/bin/env bash
set -Eeuo pipefail

PGDATA="${PGDATA:-/pgdata-volume/cluster}"
PGWAL="${POSTGRES_INITDB_WALDIR:-/pgwal-volume/wal}"

fail() { echo "MOUNT_CONTRACT_FAILED: $*" >&2; exit 2; }

[[ -d "$PGDATA" ]] || fail "PGDATA directory is missing: $PGDATA"
[[ -d "$PGWAL" ]] || fail "PGWAL directory is missing: $PGWAL"
[[ -L "$PGDATA/pg_wal" ]] || fail "PGDATA/pg_wal is not a symlink"

expected_wal="$(readlink -e "$PGWAL" || true)"
resolved="$(readlink -e "$PGDATA/pg_wal" || true)"
[[ -n "$expected_wal" && "$resolved" == "$expected_wal" ]] || fail "pg_wal resolves to '$resolved', expected '$expected_wal'"

data_dev="$(stat -c '%d' "$PGDATA")"
wal_dev="$(stat -c '%d' "$PGWAL")"
[[ "$data_dev" != "$wal_dev" ]] || fail "PGDATA and PGWAL share the same filesystem device ($data_dev)"

expected_uid="$(id -u postgres)"
expected_gid="$(id -g postgres)"
data_owner="$(stat -c '%u:%g' "$PGDATA")"
wal_owner="$(stat -c '%u:%g' "$PGWAL")"
data_mode="$(stat -c '%a' "$PGDATA")"
wal_mode="$(stat -c '%a' "$PGWAL")"

[[ "$data_owner" == "$expected_uid:$expected_gid" ]] || fail "PGDATA owner=$data_owner expected=$expected_uid:$expected_gid"
[[ "$wal_owner" == "$expected_uid:$expected_gid" ]] || fail "PGWAL owner=$wal_owner expected=$expected_uid:$expected_gid"
[[ "$data_mode" == "700" ]] || fail "PGDATA mode=$data_mode expected=700"
[[ "$wal_mode" == "700" ]] || fail "PGWAL mode=$wal_mode expected=700"

printf '{"status":"MOUNT_CONTRACT_OK","pgdata":"%s","pgwal":"%s","uid":%s,"gid":%s,"mode":"0700","distinct_filesystems":true}
'   "$PGDATA" "$expected_wal" "$expected_uid" "$expected_gid"
