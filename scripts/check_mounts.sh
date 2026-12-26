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
local_docker_mode="${RESTOREPROOF_LOCAL_DOCKER_MODE:-0}"
distinct_filesystems="true"

if [[ "$local_docker_mode" == "1" ]]; then
  mount_identity() {
    local resolved_path="$1"
    awk -v path="$resolved_path" '
      {
        mountpoint = $5
        if ((path == mountpoint || index(path, mountpoint "/") == 1) && length(mountpoint) > best_length) {
          best_length = length(mountpoint)
          identity = $1 ":" $3 ":" mountpoint
        }
      }
      END { if (best_length > 0) print identity }
    ' /proc/self/mountinfo
  }
  data_mount="$(mount_identity "$(readlink -e "$PGDATA")")"
  wal_mount="$(mount_identity "$(readlink -e "$PGWAL")")"
  [[ -n "$data_mount" && -n "$wal_mount" ]] || fail "Local Docker mode could not resolve PGDATA/PGWAL mount points"
  [[ "$data_mount" != "$wal_mount" ]] || fail "PGDATA and PGWAL resolve to the same Docker mount point ($data_mount)"
  if [[ "$data_dev" == "$wal_dev" ]]; then distinct_filesystems="false"; fi
else
  [[ "$data_dev" != "$wal_dev" ]] || fail "PGDATA and PGWAL share the same filesystem device ($data_dev)"
fi

expected_uid="$(id -u postgres)"
expected_gid="$(id -g postgres)"
data_owner="$(stat -c '%u:%g' "$PGDATA")"
wal_owner="$(stat -c '%u:%g' "$PGWAL")"
data_mode="$(stat -c '%a' "$PGDATA")"
wal_mode="$(stat -c '%a' "$PGWAL")"

if [[ "$local_docker_mode" == "1" ]]; then
  [[ "${data_owner%%:*}" == "$expected_uid" ]] || fail "Local PGDATA uid=${data_owner%%:*} expected=$expected_uid"
  [[ "${wal_owner%%:*}" == "$expected_uid" ]] || fail "Local PGWAL uid=${wal_owner%%:*} expected=$expected_uid"
  [[ "${data_owner##*:}" == "$expected_gid" || "${data_owner##*:}" == "0" ]] || fail "Local PGDATA gid=${data_owner##*:} expected=$expected_gid or root gid 0"
  [[ "${wal_owner##*:}" == "$expected_gid" || "${wal_owner##*:}" == "0" ]] || fail "Local PGWAL gid=${wal_owner##*:} expected=$expected_gid or root gid 0"
else
  [[ "$data_owner" == "$expected_uid:$expected_gid" ]] || fail "PGDATA owner=$data_owner expected=$expected_uid:$expected_gid"
  [[ "$wal_owner" == "$expected_uid:$expected_gid" ]] || fail "PGWAL owner=$wal_owner expected=$expected_uid:$expected_gid"
fi
[[ "$data_mode" == "700" ]] || fail "PGDATA mode=$data_mode expected=700"
[[ "$wal_mode" == "700" ]] || fail "PGWAL mode=$wal_mode expected=700"

printf '{"status":"MOUNT_CONTRACT_OK","mode":"%s","pgdata":"%s","pgwal":"%s","uid":%s,"gid":%s,"directory_mode":"0700","distinct_mountpoints":true,"distinct_filesystems":%s}\n' \
  "$([[ "$local_docker_mode" == "1" ]] && echo "LOCAL_DOCKER")" "$PGDATA" "$expected_wal" "$expected_uid" "$expected_gid" "$distinct_filesystems"
