#!/usr/bin/env bash
# RestoreProof Cleanroom Validator Script (v6.2-Hardening-RC5 candidate)
# Invoked via SSM Run Command inside the private, internet-isolated cleanroom validator EC2 instance
# (with restricted ssm, ssmmessages, and S3 Gateway VPC endpoints; no Internet Gateway or NAT Gateway).
# Verifies:
# 1. Fail-closed Nitro NVMe resolution (--raw) + blkid FS detection (XFS nouuid only for XFS)
# 2. PRE-START mount/symlink/ownership/permissions validation AND safe stale postmaster.pid check
#    BEFORE launching PostgreSQL 17 (NEW-ARCH-03)
# 3. PG17 crash recovery completion (pg_is_in_recovery() == false) + durability GUC assertions
#    (fsync=on, synchronous_commit=on, full_page_writes=on; records wal_sync_method & data_checksums)
# 4. Contiguous sequence integrity AND independent per-row canonical SHA-256 recomputation (RP6-04)
# 5. Online structural scan via pg_amcheck with full diagnostic log capture (RP6-10)
# 6. Graceful stop + LC_ALL=C pg_controldata ('shut down' + Data page checksum version 1)
# 7. Offline pg_checksums --check + explicit --region ap-south-1 S3 diagnostic upload + strict
#    Stage 1 restoreproof.ssm_result.v1 JSON output

set -euo pipefail

RUN_ID=""
PGDATA_VOL=""
PGWAL_VOL=""
EXPECTED_WATERMARK=""
EVIDENCE_BUCKET=""
LOG_S3_KEY=""
AWS_REGION="${AWS_REGION:-ap-south-1}"
PG_SUPERUSER="${PG_SUPERUSER:-restoreproof_bootstrap}"
ROWS_TMP_FILE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --run-id) [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }; RUN_ID="$2"; shift 2 ;;
    --pgdata-vol) [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }; PGDATA_VOL="$2"; shift 2 ;;
    --pgwal-vol) [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }; PGWAL_VOL="$2"; shift 2 ;;
    --expected-watermark) [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }; EXPECTED_WATERMARK="$2"; shift 2 ;;
    --evidence-bucket) [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }; EVIDENCE_BUCKET="$2"; shift 2 ;;
    --log-s3-key) [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }; LOG_S3_KEY="$2"; shift 2 ;;
    --region) [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }; AWS_REGION="$2"; shift 2 ;;
    --pg-user) [[ $# -ge 2 ]] || { echo "Missing value for $1" >&2; exit 2; }; PG_SUPERUSER="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$RUN_ID" || -z "$PGDATA_VOL" || -z "$PGWAL_VOL" || -z "$EXPECTED_WATERMARK" ]]; then
  echo "Usage: restoreproof_validate.sh --run-id ID --pgdata-vol VOL --pgwal-vol VOL --expected-watermark N [--evidence-bucket BKT] [--log-s3-key KEY] [--region REGION] [--pg-user USER]" >&2
  exit 2
fi

if [[ ! "$RUN_ID" =~ ^[a-zA-Z0-9._-]+$ ]]; then
  echo "ERROR: Invalid run_id format: ${RUN_ID}" >&2
  exit 2
fi

if [[ ! "$EXPECTED_WATERMARK" =~ ^[0-9]+$ ]]; then
  echo "ERROR: expected_watermark must be a non-negative integer" >&2
  exit 2
fi

if [[ -n "$EVIDENCE_BUCKET" ]]; then
  command -v aws >/dev/null 2>&1 || { echo "ERROR: aws CLI binary not found on validator AMI" >&2; exit 1; }
fi

LOG_S3_KEY="${LOG_S3_KEY:-ssm-logs/${RUN_ID}/validation.log}"
MANIFEST_PATH="/etc/restoreproof/ami-manifest.json"
PG_IMAGE="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["postgres_image"])' "$MANIFEST_PATH")"

PGDATA_DEV="$(python3 /usr/local/bin/resolve_ebs_device.py --volume-id "$PGDATA_VOL" --raw)"
PGWAL_DEV="$(python3 /usr/local/bin/resolve_ebs_device.py --volume-id "$PGWAL_VOL" --raw)"

if [[ -z "$PGDATA_DEV" || -z "$PGWAL_DEV" || "$PGDATA_DEV" == "$PGWAL_DEV" ]]; then
  echo "ERROR: Invalid or identical NVMe devices (PGDATA=${PGDATA_DEV}, PGWAL=${PGWAL_DEV})" >&2
  exit 1
fi

CONTAINER_NAME="rp-val-${RUN_ID//[^a-zA-Z0-9_-]/}"
DIAG_LOG_FILE="$(mktemp)"
CHECKSUM_ERR_FILE="$(mktemp)"
PAYLOAD_SUMMARY_FILE="$(mktemp)"

cleanup_resources() {
  docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
  rm -f "$DIAG_LOG_FILE" "$CHECKSUM_ERR_FILE" "$PAYLOAD_SUMMARY_FILE" >/dev/null 2>&1 || true
  if [[ -n "$ROWS_TMP_FILE" ]]; then rm -f "$ROWS_TMP_FILE" >/dev/null 2>&1 || true; fi
  if mountpoint -q /pgdata-volume 2>/dev/null; then umount /pgdata-volume || true; fi
  if mountpoint -q /pgwal-volume 2>/dev/null; then umount /pgwal-volume || true; fi
}
trap cleanup_resources EXIT

{
  echo "=== RestoreProof Private Cleanroom Diagnostic Log ==="
  echo "run_id=${RUN_ID}"
  echo "aws_region=${AWS_REGION}"
  echo "pgdata_vol=${PGDATA_VOL} dev=${PGDATA_DEV}"
  echo "pgwal_vol=${PGWAL_VOL} dev=${PGWAL_DEV}"
  echo "expected_watermark=${EXPECTED_WATERMARK}"
  echo "pg_image=${PG_IMAGE}"
} >"$DIAG_LOG_FILE"

mount_volume() {
  local dev="$1"
  local target="$2"
  mkdir -p "$target"
  if mountpoint -q "$target"; then
    echo "ERROR: Mount target already mounted: $target" >&2
    exit 1
  fi
  local fstype
  fstype="$(blkid -o value -s TYPE "$dev" 2>/dev/null || true)"
  if [[ "$fstype" == "xfs" ]]; then
    mount -t xfs -o nouuid "$dev" "$target"
  else
    mount "$dev" "$target"
  fi
}
mount_volume "$PGDATA_DEV" /pgdata-volume
mount_volume "$PGWAL_DEV" /pgwal-volume

# NEW-ARCH-03: Execute mount, symlink, filesystem identity, ownership, and permission
# preflight checks BEFORE starting PostgreSQL 17.
echo "=== Pre-Start Mount & Symlink Preflight ===" >>"$DIAG_LOG_FILE"
docker run --rm --entrypoint /bin/bash \
  -e PGDATA=/pgdata-volume/cluster \
  -e POSTGRES_INITDB_WALDIR=/pgwal-volume/wal \
  -v /pgdata-volume:/pgdata-volume:ro \
  -v /pgwal-volume:/pgwal-volume:ro \
  -v /usr/local/bin/check_restoreproof_mounts.sh:/usr/local/bin/check_restoreproof_mounts.sh:ro \
  "$PG_IMAGE" /usr/local/bin/check_restoreproof_mounts.sh >>"$DIAG_LOG_FILE" 2>&1
PREFLIGHT_MOUNTS_OK="true"

# NEW-ARCH-03: Safe stale postmaster.pid inspection (never blindly delete if a live postgres PID exists)
STALE_PID_ACTION="NONE"
PID_FILE="/pgdata-volume/cluster/postmaster.pid"
if [[ -f "$PID_FILE" ]]; then
  RECORDED_PID="$(head -n 1 "$PID_FILE" | tr -d '[:space:]')"
  if [[ "$RECORDED_PID" =~ ^[0-9]+$ ]] && kill -0 "$RECORDED_PID" 2>/dev/null && [[ -r "/proc/${RECORDED_PID}/comm" ]] && grep -qi "postgres" "/proc/${RECORDED_PID}/comm" 2>/dev/null; then
    echo "ERROR: Live PostgreSQL process (PID ${RECORDED_PID}) conflicts with ${PID_FILE}; refusing blind removal." >&2
    exit 1
  fi
  rm -f "$PID_FILE"
  STALE_PID_ACTION="REMOVED_STALE_PID"
  echo "Removed verified stale postmaster.pid (recorded_pid=${RECORDED_PID})" >>"$DIAG_LOG_FILE"
fi

PG_START_EPOCH="$(date +%s)"
docker run -d --name "$CONTAINER_NAME" \
  -e PGDATA=/pgdata-volume/cluster \
  -v /pgdata-volume:/pgdata-volume \
  -v /pgwal-volume:/pgwal-volume \
  -v /usr/local/bin/check_restoreproof_mounts.sh:/usr/local/bin/check_restoreproof_mounts.sh:ro \
  "$PG_IMAGE" >/dev/null

IN_RECOVERY="t"
for _ in $(seq 1 60); do
  if docker exec "$CONTAINER_NAME" pg_isready -U "$PG_SUPERUSER" >/dev/null 2>&1; then
    IN_RECOVERY="$(docker exec "$CONTAINER_NAME" psql -U "$PG_SUPERUSER" -d restoreproof -Atqc "SELECT pg_is_in_recovery();" 2>/dev/null | tr -d '[:space:]' || echo "t")"
    if [[ "$IN_RECOVERY" == "f" ]]; then
      break
    fi
  fi
  sleep 2
done
docker exec "$CONTAINER_NAME" pg_isready -U "$PG_SUPERUSER" >/dev/null

if [[ "$IN_RECOVERY" != "f" ]]; then
  echo "ERROR: PostgreSQL remained in recovery (pg_is_in_recovery='${IN_RECOVERY}')" >&2
  exit 1
fi
PG_RECOVERY_END_EPOCH="$(date +%s)"
PG_CRASH_RECOVERY_SECONDS="$((PG_RECOVERY_END_EPOCH - PG_START_EPOCH))"

# Durability GUC verification (Recommendation 4)
FSYNC_VAL="$(docker exec "$CONTAINER_NAME" psql -U "$PG_SUPERUSER" -d restoreproof -Atqc "SHOW fsync;" | tr -d '[:space:]')"
SYNC_COMMIT_VAL="$(docker exec "$CONTAINER_NAME" psql -U "$PG_SUPERUSER" -d restoreproof -Atqc "SHOW synchronous_commit;" | tr -d '[:space:]')"
FPW_VAL="$(docker exec "$CONTAINER_NAME" psql -U "$PG_SUPERUSER" -d restoreproof -Atqc "SHOW full_page_writes;" | tr -d '[:space:]')"
WAL_SYNC_METHOD_VAL="$(docker exec "$CONTAINER_NAME" psql -U "$PG_SUPERUSER" -d restoreproof -Atqc "SHOW wal_sync_method;" | tr -d '[:space:]')"
DATA_CHECKSUMS_VAL="$(docker exec "$CONTAINER_NAME" psql -U "$PG_SUPERUSER" -d restoreproof -Atqc "SHOW data_checksums;" | tr -d '[:space:]')"
{
  echo "=== PostgreSQL 17 Durability Settings ==="
  echo "fsync=${FSYNC_VAL} synchronous_commit=${SYNC_COMMIT_VAL} full_page_writes=${FPW_VAL} wal_sync_method=${WAL_SYNC_METHOD_VAL} data_checksums=${DATA_CHECKSUMS_VAL}"
} >>"$DIAG_LOG_FILE"

DURABILITY_OK="true"
if [[ "$FSYNC_VAL" != "on" || "$SYNC_COMMIT_VAL" != "on" || "$FPW_VAL" != "on" ]]; then
  DURABILITY_OK="false"
fi

SCAN_START_EPOCH="$(date +%s)"

# RP6-04 / RP-RC3-001: Independently recompute canonical SHA-256 of EVERY recovered row's payload
# Writes SQL output to a 0600 temp file and invokes standalone verify_row_stream.py (zero pipe/heredoc stdin collision).
ROWS_TMP_FILE="$(mktemp)"
chmod 0600 "$ROWS_TMP_FILE"
DUMP_ROWS_SCRIPT="/usr/local/bin/dump_recovered_rows.sh"
if [[ ! -f "$DUMP_ROWS_SCRIPT" ]]; then
  DUMP_ROWS_SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/dump_recovered_rows.sh"
fi
bash "$DUMP_ROWS_SCRIPT" "$CONTAINER_NAME" "$PG_SUPERUSER" "$RUN_ID" "$ROWS_TMP_FILE"
VERIFY_ROW_SCRIPT="/usr/local/bin/verify_row_stream.py"
if [[ ! -f "$VERIFY_ROW_SCRIPT" ]]; then
  VERIFY_ROW_SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/verify_row_stream.py"
fi
python3 "$VERIFY_ROW_SCRIPT" "$EXPECTED_WATERMARK" --input "$ROWS_TMP_FILE" >"$PAYLOAD_SUMMARY_FILE"
rm -f "$ROWS_TMP_FILE"

{
  echo "=== Payload Recompute Verification ==="
  cat "$PAYLOAD_SUMMARY_FILE"
} >>"$DIAG_LOG_FILE"

ROW_COUNT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["recovered_row_count"])' "$PAYLOAD_SUMMARY_FILE")"
RECOVERED_WATERMARK="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["recovered_watermark"])' "$PAYLOAD_SUMMARY_FILE")"
CONTIGUOUS_OK="$(python3 -c 'import json,sys; print("true" if json.load(open(sys.argv[1]))["contiguous_rows_verified"] else "false")' "$PAYLOAD_SUMMARY_FILE")"
PAYLOAD_HASHES_OK="$(python3 -c 'import json,sys; print("true" if json.load(open(sys.argv[1]))["payload_hashes_verified"] else "false")' "$PAYLOAD_SUMMARY_FILE")"
PAYLOAD_MISMATCH_COUNT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["payload_hash_mismatch_count"])' "$PAYLOAD_SUMMARY_FILE")"

# Layer 2: Online pg_amcheck structural verification with full diagnostic log capture (RP6-10)
AMCHECK_STATUS="PASS"
AMCHECK_LAYER="PASSED"
AMCHECK_BT_ERRORS=0
AMCHECK_HEAPAM_ROWS=0
echo "=== pg_amcheck ===" >>"$DIAG_LOG_FILE"
if ! docker exec "$CONTAINER_NAME" pg_amcheck -U "$PG_SUPERUSER" -d restoreproof --install-missing >>"$DIAG_LOG_FILE" 2>&1; then
  AMCHECK_STATUS="FAIL"
  AMCHECK_LAYER="FAILED"
  AMCHECK_BT_ERRORS=1
fi

# Graceful stop + assert LC_ALL=C pg_controldata ('shut down' + Data page checksum version 1)
docker stop -t 60 "$CONTAINER_NAME" >/dev/null
CONTROLDATA="$(docker run --rm --user postgres \
  -v /pgdata-volume:/pgdata-volume -v /pgwal-volume:/pgwal-volume \
  "$PG_IMAGE" bash -lc 'LC_ALL=C pg_controldata /pgdata-volume/cluster')"

{
  echo "=== pg_controldata ==="
  printf '%s\n' "$CONTROLDATA"
} >>"$DIAG_LOG_FILE"

CLUSTER_STATE="$(printf '%s\n' "$CONTROLDATA" | awk -F': +' '/Database cluster state/ {print $2}')"
CHECKSUM_VER="$(printf '%s\n' "$CONTROLDATA" | awk -F': +' '/Data page checksum version/ {print $2}')"

# Layer 3: Physical pg_checksums --check (only applicable when cluster checksums are enabled)
CHECKSUM_EXIT=0
CHECKSUM_BAD=0
CHECKSUM_STATUS="PASS"
CHECKSUM_LAYER="PASSED"
if [[ "${CHECKSUM_VER:-0}" != "1" || "$DATA_CHECKSUMS_VAL" != "on" ]]; then
  CHECKSUM_STATUS="NOT_APPLICABLE"
  CHECKSUM_LAYER="NOT_APPLICABLE"
  CHECKSUM_EXIT=1
else
  echo "=== pg_checksums --check ===" >>"$DIAG_LOG_FILE"
  if ! docker run --rm --user postgres \
    -v /pgdata-volume:/pgdata-volume -v /pgwal-volume:/pgwal-volume \
    "$PG_IMAGE" pg_checksums --check -D /pgdata-volume/cluster >>"$DIAG_LOG_FILE" 2>"$CHECKSUM_ERR_FILE"; then
    CHECKSUM_EXIT=1
    CHECKSUM_BAD=1
    CHECKSUM_STATUS="FAIL"
    CHECKSUM_LAYER="FAILED"
  fi
fi
cat "$CHECKSUM_ERR_FILE" >>"$DIAG_LOG_FILE"
CHECKSUM_ERR_PREVIEW="$(head -c 500 "$CHECKSUM_ERR_FILE" 2>/dev/null || true)"

SCAN_END_EPOCH="$(date +%s)"
VALIDATION_SCAN_SECONDS="$((SCAN_END_EPOCH - SCAN_START_EPOCH))"

# Upload full diagnostic log to S3 over the cleanroom S3 Gateway VPCE with explicit --region
LOG_UPLOADED="false"
if [[ -n "$EVIDENCE_BUCKET" ]]; then
  if aws s3 cp --region "$AWS_REGION" "$DIAG_LOG_FILE" "s3://${EVIDENCE_BUCKET}/${LOG_S3_KEY}" --only-show-errors >/dev/null 2>&1; then
    LOG_UPLOADED="true"
  fi
fi

SEMANTIC_LAYER="PASSED"
if [[ "$CONTIGUOUS_OK" != "true" || "$PAYLOAD_HASHES_OK" != "true" || "$DURABILITY_OK" != "true" ]]; then
  SEMANTIC_LAYER="FAILED"
fi

STATUS="PASS"
if [[ "$CLUSTER_STATE" != "shut down" || "${CHECKSUM_VER:-0}" != "1" || "$CHECKSUM_STATUS" != "PASS" || "$CONTIGUOUS_OK" != "true" || "$PAYLOAD_HASHES_OK" != "true" || "$AMCHECK_STATUS" != "PASS" || "$AMCHECK_BT_ERRORS" -ne 0 || "$DURABILITY_OK" != "true" ]]; then
  STATUS="FAIL"
fi
if [[ -n "$EVIDENCE_BUCKET" && "$LOG_UPLOADED" != "true" ]]; then
  STATUS="FAIL"
fi

python3 - \
  "$STATUS" \
  "$RUN_ID" \
  "$RECOVERED_WATERMARK" \
  "$EXPECTED_WATERMARK" \
  "$ROW_COUNT" \
  "$CONTIGUOUS_OK" \
  "$PAYLOAD_HASHES_OK" \
  "$PAYLOAD_MISMATCH_COUNT" \
  "${CHECKSUM_VER:-0}" \
  "$CHECKSUM_EXIT" \
  "$CHECKSUM_BAD" \
  "$CHECKSUM_STATUS" \
  "$AMCHECK_STATUS" \
  "$AMCHECK_BT_ERRORS" \
  "$AMCHECK_HEAPAM_ROWS" \
  "$CLUSTER_STATE" \
  "$LOG_S3_KEY" \
  "$LOG_UPLOADED" \
  "$CHECKSUM_ERR_PREVIEW" \
  "$PREFLIGHT_MOUNTS_OK" \
  "$STALE_PID_ACTION" \
  "$FSYNC_VAL" \
  "$SYNC_COMMIT_VAL" \
  "$FPW_VAL" \
  "$WAL_SYNC_METHOD_VAL" \
  "$DATA_CHECKSUMS_VAL" \
  "$SEMANTIC_LAYER" \
  "$AMCHECK_LAYER" \
  "$CHECKSUM_LAYER" \
  "$PG_CRASH_RECOVERY_SECONDS" \
  "$VALIDATION_SCAN_SECONDS" <<'PYEOF'
import json, sys
payload = {
    "schema_version": "restoreproof.ssm_result.v1",
    "status": sys.argv[1],
    "run_id": sys.argv[2],
    "recovered_watermark": int(sys.argv[3]),
    "expected_watermark": int(sys.argv[4]),
    "recovered_row_count": int(sys.argv[5]),
    "contiguous_rows_verified": sys.argv[6] == "true",
    "payload_hashes_verified": sys.argv[7] == "true",
    "payload_hash_mismatch_count": int(sys.argv[8]),
    "pg_is_in_recovery_final": False,
    "data_page_checksum_version": int(sys.argv[9]),
    "pg_checksums_exit_code": int(sys.argv[10]),
    "pg_checksums_bad_checksums": int(sys.argv[11]),
    "checksum_status": sys.argv[12],
    "amcheck_status": sys.argv[13],
    "amcheck_bt_errors": int(sys.argv[14]),
    "amcheck_heapam_rows": int(sys.argv[15]),
    "cluster_state_post_shutdown": sys.argv[16],
    "log_s3_key": sys.argv[17],
    "log_uploaded": sys.argv[18] == "true",
    "evidence_provenance": "aws_cleanroom_ssm_validator",
    "preflight_mounts_verified_before_pg_start": sys.argv[20] == "true",
    "stale_pid_action": sys.argv[21],
    "durability_settings": {
        "fsync": sys.argv[22],
        "synchronous_commit": sys.argv[23],
        "full_page_writes": sys.argv[24],
        "wal_sync_method": sys.argv[25],
        "data_checksums": sys.argv[26],
    },
    "integrity_layers": {
        "semantic": sys.argv[27],
        "structural_pg_amcheck": sys.argv[28],
        "physical_pg_checksums": sys.argv[29],
    },
    "pg_crash_recovery_seconds": int(sys.argv[30]),
    "validation_scan_seconds": int(sys.argv[31]),
}
if sys.argv[19]:
    payload["checksum_stderr_preview"] = sys.argv[19]
print(json.dumps(payload, separators=(",", ":")))
PYEOF

[[ "$STATUS" == "PASS" ]] || exit 1
