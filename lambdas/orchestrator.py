"""RestoreProof AWS Cleanroom Orchestrator Lambda (v6.2-Hardening-RC5 candidate).

Fully asynchronous Step Functions control plane:
- Zero blocking EC2/EBS waiters inside Lambda
- Persistent poll counters across all 6 ASL polling loops via payload[poll_state_key] (RP6-15)
- Exact snapshot cardinality enforcement (exactly 2 non-boot snapshots: pgdata + pgwal) (RP6-07)
- Validator root EBS volume accounting in launch, ready-poll, cleanup, and verify_cleanup (RP6-06)
- Strict versioned SSM proof contract (`restoreproof.ssm_result.v1`) with exact Python type checks
  (bool rejected as int) and zero favorable defaults in `write_evidence` (RP6-03)
- Active S3 `head_object` verification of uploaded diagnostic logs (ContentLength > 0) (RP6-10)
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shlex
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

_LOGGER = logging.getLogger(__name__)
if not _LOGGER.handlers:
    logging.basicConfig(level=logging.INFO)


def _ecmascript_number_text(value: int | float) -> str:
    """Render a finite Python number with ECMAScript/JSON.stringify number spelling."""
    if type(value) is int:
        return str(value)
    if not math.isfinite(value):
        raise ValueError("Canonical JSON does not permit NaN or Infinity.")
    if value == 0:
        return "0"
    absolute = abs(value)
    text = repr(value).lower()
    if 1e-6 <= absolute < 1e21:
        fixed = format(Decimal(text), "f")
        return fixed.rstrip("0").rstrip(".") if "." in fixed else fixed
    if "e" not in text:
        return text
    mantissa, exponent = text.split("e", 1)
    exponent_value = int(exponent)
    return f"{mantissa}e{'+' if exponent_value >= 0 else '-'}{abs(exponent_value)}"


def _canonical_json_text(value: Any) -> str:
    """Serialize JSON with ECMAScript number spelling and UTF-16 key ordering."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if type(value) is int or type(value) is float:
        return _ecmascript_number_text(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, list):
        return "[" + ",".join(_canonical_json_text(item) for item in value) + "]"
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("Canonical JSON object keys must be strings.")
        keys = sorted(value, key=lambda key: key.encode("utf-16-be", "surrogatepass"))
        return "{" + ",".join(
            json.dumps(key, ensure_ascii=False) + ":" + _canonical_json_text(value[key]) for key in keys
        ) + "}"
    raise TypeError(f"Unsupported canonical JSON value type: {type(value).__name__}")


def _canonical_json_bytes(value: Any) -> bytes:
    return _canonical_json_text(value).encode("utf-8")

def _log_json(event_name: str, **fields: Any) -> None:
    """Emit structured JSON log line for CloudWatch Logs Insights."""
    _LOGGER.info(json.dumps({"component": __name__, "event": event_name, **fields}, sort_keys=True, default=str))


MAX_SSM_INLINE_STDOUT = 24_000
MAX_SSM_INLINE_STDERR = 8_000
ALLOWED_SNAPSHOT_MODES = {"CRASH_CONSISTENT"}
SSM_RESULT_SCHEMA_VERSION = "restoreproof.ssm_result.v1"
EVIDENCE_SCHEMA_VERSION = "restoreproof.evidence.v1"

SNAPSHOT_OP_STATES = {
    "NOT_SUBMITTED",
    "SUBMISSION_IN_PROGRESS",
    "SUBMISSION_UNKNOWN",
    "SNAPSHOT_SET_DISCOVERED",
    "SNAPSHOT_SET_VERIFIED",
    "SNAPSHOT_SET_FAILED",
}


class TransientAwsThrottleError(RuntimeError):
    """Classified transient AWS API throttling/service error safe for bounded SFN retry."""


class TransientS3Error(RuntimeError):
    """Classified transient S3 error safe for bounded retry."""


class EvidenceConflictError(RuntimeError):
    """Raised when an evidence object already exists in S3 with a different SHA-256 digest."""


class SnapshotSubmissionUnknownError(RuntimeError):
    """Raised when CreateSnapshots outcome is ambiguous after bounded reconciliation (never blind-retried)."""


def deterministic_client_token(run_id: str, operation: str, salt: str = "") -> str:
    """Generate deterministic AWS ClientToken <= 64 chars bound to run_id + operation + immutable salt."""
    digest = hashlib.sha256(f"{run_id}:{operation}:{salt}".encode("utf-8")).hexdigest()[:44]
    op_slug = "".join(ch for ch in operation.lower() if ch.isalnum() or ch == "-")[:14]
    token = f"rp-{op_slug}-{digest}"
    assert len(token) <= 64
    return token


def _classify_aws_error(exc: Exception, *, s3: bool = False) -> Exception:
    code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
    msg = str(exc)
    throttle_markers = ("Throttling", "RequestLimitExceeded", "SlowDown", "ServiceUnavailable", "InternalError", "503")
    if any(m in code or m in msg for m in throttle_markers):
        return TransientS3Error(str(exc)) if s3 else TransientAwsThrottleError(str(exc))
    return exc


def _strict_json_loads(raw_text: str) -> dict[str, Any]:
    """Parse JSON strictly, rejecting duplicate object keys and NaN/Infinity."""
    def _reject_dups(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"Duplicate JSON key rejected: {k!r}")
            out[k] = v
        return out

    def _reject_constant(token: str) -> Any:
        raise ValueError(f"Non-finite JSON constant rejected: {token!r}")

    parsed = json.loads(raw_text, object_pairs_hook=_reject_dups, parse_constant=_reject_constant)
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object")
    return parsed


def _is_precondition_failed(exc: Exception) -> bool:
    code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
    msg = str(exc)
    return "PreconditionFailed" in code or "PreconditionFailed" in msg or "412" in msg


def _is_conditional_conflict(exc: Exception) -> bool:
    code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
    msg = str(exc)
    return "ConditionalRequestConflict" in code or "ConditionalRequestConflict" in msg or "409" in msg


def _is_no_such_key(exc: Exception) -> bool:
    code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
    msg = str(exc)
    return isinstance(exc, KeyError) or "NoSuchKey" in code or "NoSuchKey" in msg or "404" in code


def _persist_run_lease(
    s3_client: Any | None,
    cfg: dict[str, Any],
    run_id: str | None,
    state: str,
    *,
    execution_arn: str = "",
    resource_ids: dict[str, Any] | None = None,
    require_durable: bool = True,
) -> str | None:
    """Persist a merged lease using S3 conditional writes to prevent lost updates.

    New leases use IfNoneMatch="*"; updates use the exact ETag read from S3 via
    IfMatch. A bounded compare-and-swap retry re-reads and merges concurrent
    resource/state changes. The execution ARN remains immutable per run_id.
    """
    bucket = (cfg.get("LEASE_BUCKET") or cfg.get("EVIDENCE_BUCKET") or "").strip()
    if not s3_client or not bucket or not run_id or not hasattr(s3_client, "put_object"):
        if require_durable:
            raise RuntimeError(
                "Durable run lease persistence failed: LEASE_BUCKET/EVIDENCE_BUCKET, run_id, or S3 client "
                "is unavailable; refusing unleased AWS mutation (RP-RC3-002)."
            )
        return None
    if not hasattr(s3_client, "get_object"):
        raise RuntimeError(
            "Durable run lease update failed: S3 get_object is required to preserve execution and resource ownership metadata."
        )
    if resource_ids is not None and not isinstance(resource_ids, dict):
        raise ValueError("resource_ids must be a dictionary when provided")

    key = f"leases/{run_id}.json"
    incoming_arn = execution_arn.strip() if isinstance(execution_arn, str) else ""
    max_cas_attempts = 5

    for attempt in range(1, max_cas_attempts + 1):
        existing: dict[str, Any] = {}
        existing_etag: str | None = None
        object_exists = False
        try:
            response = s3_client.get_object(Bucket=bucket, Key=key)
        except Exception as exc:  # noqa: BLE001
            if not _is_no_such_key(exc):
                if not require_durable:
                    _log_json(
                        "best_effort_lease_update_skipped",
                        run_id=run_id,
                        state=state,
                        reason="lease_read_failed",
                        error=str(exc),
                    )
                    return None
                raise RuntimeError(f"Unable to read existing durable run lease s3://{bucket}/{key}: {exc}") from exc
        else:
            object_exists = True
            body = response.get("Body") if isinstance(response, dict) else None
            if body is None:
                raise RuntimeError(f"Existing durable run lease s3://{bucket}/{key} has no Body")
            raw = body.read() if hasattr(body, "read") else body
            if isinstance(raw, bytes):
                raw_text = raw.decode("utf-8")
            elif isinstance(raw, str):
                raw_text = raw
            else:
                raise RuntimeError(f"Existing durable run lease s3://{bucket}/{key} has an unsupported Body type")
            existing = _strict_json_loads(raw_text)
            existing_etag = response.get("ETag")
            if not isinstance(existing_etag, str) or not existing_etag.strip():
                raise RuntimeError(
                    f"Existing durable run lease s3://{bucket}/{key} has no ETag; refusing an unsafe unconditional update."
                )
            if existing.get("run_id") != run_id:
                raise RuntimeError(
                    f"Durable run lease identity mismatch at s3://{bucket}/{key}: "
                    f"stored run_id={existing.get('run_id')!r}, requested run_id={run_id!r}"
                )
            if existing.get("schema_version") != "restoreproof.run_lease.v1":
                raise RuntimeError(f"Unsupported durable run lease schema at s3://{bucket}/{key}")

        previous_arn = existing.get("execution_arn", "")
        if previous_arn and incoming_arn and previous_arn != incoming_arn:
            raise RuntimeError(
                f"Refusing to change immutable execution_arn for run_id={run_id}: "
                f"existing={previous_arn!r}, incoming={incoming_arn!r}"
            )
        effective_execution_arn = incoming_arn or (previous_arn if isinstance(previous_arn, str) else "")
        if not effective_execution_arn:
            if not require_durable:
                _log_json("best_effort_lease_update_skipped", run_id=run_id, state=state, reason="execution_arn_missing")
                return None
            raise RuntimeError(
                f"Durable run lease for run_id={run_id} has no Step Functions execution ARN; "
                "refusing to create or update an ownership record that the reaper cannot resolve."
            )

        previous_resources = existing.get("resource_ids")
        if previous_resources is not None and not isinstance(previous_resources, dict):
            raise RuntimeError(f"Durable run lease resource_ids is malformed for run_id={run_id}")
        merged_resources = dict(previous_resources or {})
        if resource_ids is not None:
            merged_resources.update(resource_ids)

        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=3600)
        reaper_eligible = state in {"CLEANUP_VERIFIED", "TERMINAL_SUCCESS", "TERMINAL_FAILURE"}
        record = {
            "schema_version": "restoreproof.run_lease.v1",
            "run_id": run_id,
            "state": state,
            "execution_arn": effective_execution_arn,
            "resource_ids": merged_resources,
            "heartbeat_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "lease_expires_utc": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reaper_eligible": reaper_eligible,
        }
        put_args: dict[str, Any] = {
            "Bucket": bucket,
            "Key": key,
            "Body": json.dumps(record, sort_keys=True).encode("utf-8"),
            "ContentType": "application/json",
        }
        if object_exists:
            put_args["IfMatch"] = existing_etag
        else:
            put_args["IfNoneMatch"] = "*"
        try:
            s3_client.put_object(**put_args)
            return key
        except Exception as exc:  # noqa: BLE001
            if _is_precondition_failed(exc) or _is_conditional_conflict(exc):
                _log_json(
                    "durable_lease_cas_conflict",
                    run_id=run_id,
                    state=state,
                    attempt=attempt,
                    max_attempts=max_cas_attempts,
                )
                continue
            raise

    raise RuntimeError(
        f"Unable to persist durable run lease s3://{bucket}/{key} after {max_cas_attempts} conditional-write attempts; "
        "refusing to proceed with potentially lost ownership metadata."
    )


def reconcile_create_snapshots(
    ec2_client: Any,
    source_instance_id: str,
    run_id: str,
    *,
    snapshot_mode: str = "CRASH_CONSISTENT",
    operation_journal: dict[str, Any] | None = None,
    s3_client: Any | None = None,
    journal_bucket: str | None = None,
    max_reconcile_attempts: int = 3,
    require_s3_journal: bool = False,
) -> dict[str, Any]:
    """Single-writer snapshot submission + durable S3 journal + bounded reconciliation (NEW-ARCH-02 / RC2-02).

    States: NOT_SUBMITTED -> SUBMISSION_IN_PROGRESS -> SNAPSHOT_SET_DISCOVERED -> SNAPSHOT_SET_VERIFIED
            Ambiguous response loss or competing invocation -> SUBMISSION_UNKNOWN -> bounded discovery
            -> SNAPSHOT_SET_VERIFIED or SnapshotSubmissionUnknownError.
    Persists pre-submission intent to S3 `journals/<run_id>/create_snapshots.json` with IfNoneMatch="*"
    so Lambda timeouts or concurrent invocations NEVER issue a blind duplicate CreateSnapshots.
    """
    journal = operation_journal if operation_journal is not None else {}
    req = build_create_snapshots_request(source_instance_id, run_id, snapshot_mode=snapshot_mode)
    snapset_id = next(
        (t["Value"] for t in req["TagSpecifications"][0]["Tags"] if t["Key"] == "SnapshotSetId"),
        f"snapset-{hashlib.sha256(run_id.encode('utf-8')).hexdigest()[:12]}",
    )
    journal_key = f"journals/{run_id}/create_snapshots.json"
    use_s3_journal = bool(
        s3_client and journal_bucket and hasattr(s3_client, "put_object") and hasattr(s3_client, "get_object")
    )
    if require_s3_journal and not use_s3_journal:
        raise RuntimeError(
            "Durable S3 snapshot journal is required before ec2:CreateSnapshots; "
            "LEASE_BUCKET/EVIDENCE_BUCKET or S3 client (put_object/get_object) is unavailable (RP-RC3-002)."
        )

    def _read_s3_journal() -> dict[str, Any] | None:
        if not (use_s3_journal and hasattr(s3_client, "get_object")):
            return None
        try:
            resp = s3_client.get_object(Bucket=journal_bucket, Key=journal_key)
            raw = resp["Body"].read() if hasattr(resp["Body"], "read") else bytes(resp["Body"])
            return _strict_json_loads(raw.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            if _is_no_such_key(exc):
                return None
            raise _classify_aws_error(exc, s3=True) from exc

    def _write_s3_journal(data: dict[str, Any], *, atomic_create: bool = False) -> None:
        if not use_s3_journal:
            return
        kwargs: dict[str, Any] = {
            "Bucket": journal_bucket,
            "Key": journal_key,
            "Body": json.dumps(data, sort_keys=True).encode("utf-8"),
            "ContentType": "application/json",
        }
        if atomic_create:
            kwargs["IfNoneMatch"] = "*"
        s3_client.put_object(**kwargs)

    # Load durable journal from S3 if available
    if use_s3_journal and not journal.get("state"):
        persisted = _read_s3_journal()
        if persisted:
            journal.update(persisted)

    state = journal.get("state", "NOT_SUBMITTED")

    def _discover_existing() -> list[dict[str, Any]]:
        resp = ec2_client.describe_snapshots(
            OwnerIds=["self"],
            Filters=[
                {"Name": "tag:Project", "Values": ["RestoreProof"]},
                {"Name": "tag:OwnerLayer", "Values": ["RestoreProofWorkflow"]},
                {"Name": "tag:RunId", "Values": [run_id]},
            ],
        )
        return list(resp.get("Snapshots") or [])

    if state == "SNAPSHOT_SET_VERIFIED" and "result" in journal:
        return dict(journal["result"])

    if state in {"SUBMISSION_IN_PROGRESS", "SUBMISSION_UNKNOWN"}:
        journal["state"] = "SUBMISSION_UNKNOWN"
        for attempt in range(1, max_reconcile_attempts + 1):
            found = _discover_existing()
            if found:
                journal["state"] = "SNAPSHOT_SET_DISCOVERED"
                parsed = parse_snapshot_set({"Snapshots": found})
                journal["state"] = "SNAPSHOT_SET_VERIFIED"
                parsed["snapshot_operation_state"] = "SNAPSHOT_SET_VERIFIED"
                parsed["snapshot_set_id"] = snapset_id
                parsed["reconciled_from_unknown"] = True
                parsed["reconcile_attempts"] = attempt
                journal["result"] = parsed
                _write_s3_journal(journal, atomic_create=False)
                return parsed
        journal["state"] = "SUBMISSION_UNKNOWN"
        _write_s3_journal(journal, atomic_create=False)
        raise SnapshotSubmissionUnknownError(
            f"CreateSnapshots outcome for run_id={run_id} remains SUBMISSION_UNKNOWN after "
            f"{max_reconcile_attempts} bounded reconciliation attempts; refusing duplicate CreateSnapshots."
        )

    # Single-writer pre-submission intent claim BEFORE calling ec2:CreateSnapshots
    journal["state"] = "SUBMISSION_IN_PROGRESS"
    journal["run_id"] = run_id
    journal["snapshot_set_id"] = snapset_id
    if use_s3_journal:
        try:
            _write_s3_journal(journal, atomic_create=True)
        except Exception as exc:  # noqa: BLE001
            if _is_precondition_failed(exc) or _is_conditional_conflict(exc):
                # Competing invocation already claimed submission; reconcile without calling CreateSnapshots!
                existing_j = _read_s3_journal() or {}
                journal.update(existing_j)
                if journal.get("state") == "SNAPSHOT_SET_VERIFIED" and "result" in journal:
                    return dict(journal["result"])
                journal["state"] = "SUBMISSION_UNKNOWN"
                for attempt in range(1, max_reconcile_attempts + 1):
                    found = _discover_existing()
                    if found:
                        parsed = parse_snapshot_set({"Snapshots": found})
                        journal["state"] = "SNAPSHOT_SET_VERIFIED"
                        parsed["snapshot_operation_state"] = "SNAPSHOT_SET_VERIFIED"
                        parsed["snapshot_set_id"] = snapset_id
                        parsed["reconciled_from_unknown"] = True
                        parsed["reconcile_attempts"] = attempt
                        journal["result"] = parsed
                        _write_s3_journal(journal, atomic_create=False)
                        return parsed
                raise SnapshotSubmissionUnknownError(
                    f"Competing snapshot submission for run_id={run_id} in progress; refusing duplicate CreateSnapshots."
                ) from exc
            raise _classify_aws_error(exc, s3=True) from exc

    try:
        resp = ec2_client.create_snapshots(**req)
    except Exception as exc:  # noqa: BLE001
        journal["state"] = "SUBMISSION_UNKNOWN"
        journal["last_error"] = str(exc)
        _write_s3_journal(journal, atomic_create=False)
        # Attempt bounded reconciliation before surfacing unknown/failure state
        for attempt in range(1, max_reconcile_attempts + 1):
            found = _discover_existing()
            if found:
                journal["state"] = "SNAPSHOT_SET_DISCOVERED"
                parsed = parse_snapshot_set({"Snapshots": found})
                journal["state"] = "SNAPSHOT_SET_VERIFIED"
                parsed["snapshot_operation_state"] = "SNAPSHOT_SET_VERIFIED"
                parsed["snapshot_set_id"] = snapset_id
                parsed["reconciled_from_unknown"] = True
                parsed["reconcile_attempts"] = attempt
                journal["result"] = parsed
                _write_s3_journal(journal, atomic_create=False)
                return parsed
        raise SnapshotSubmissionUnknownError(
            f"CreateSnapshots response lost/errored ({exc}) and snapshots not visible after "
            f"{max_reconcile_attempts} bounded reconciliation attempts (state=SUBMISSION_UNKNOWN)."
        ) from exc

    parsed = parse_snapshot_set(resp)
    journal["state"] = "SNAPSHOT_SET_VERIFIED"
    parsed["snapshot_operation_state"] = "SNAPSHOT_SET_VERIFIED"
    parsed["snapshot_set_id"] = snapset_id
    parsed["reconciled_from_unknown"] = False
    journal["result"] = parsed
    _write_s3_journal(journal, atomic_create=False)
    return parsed


def _parse_utc_datetime(value: Any) -> datetime | None:
    """Parse timezone-aware datetime or ISO-8601 UTC string; reject naive/malformed values (RP-RC3-003)."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return None
        return value.astimezone(timezone.utc)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            return None
        return dt.astimezone(timezone.utc)
    return None


def _is_valid_non_negative_number(value: Any) -> bool:
    """Return True iff value is a finite non-negative int/float (strictly rejecting bool/NaN/Inf)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def verify_s3_evidence_version(
    s3_client: Any,
    bucket: str,
    key: str,
    expected_version_id: str,
    expected_sha256: str,
    *,
    verify_retention: bool = False,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Version-aware evidence verification (V62-15 / RC2-04 / RP-RC3-003):
    Retrieves exact retained VersionId even if a Delete Marker exists, parses strict JSON
    (rejecting duplicate keys), strips digest/signature fields, RECOMPUTES canonical SHA-256,
    and verifies S3 Object Lock GOVERNANCE/COMPLIANCE retention with a future RetainUntilDate.
    """
    latest_delete_marker = False
    if hasattr(s3_client, "head_object"):
        try:
            s3_client.head_object(Bucket=bucket, Key=key)
        except Exception as exc:  # noqa: BLE001
            if "404" in str(exc) or "NoSuchKey" in str(exc) or "DeleteMarker" in str(exc):
                latest_delete_marker = True
            else:
                raise
    obj = s3_client.get_object(Bucket=bucket, Key=key, VersionId=expected_version_id)
    raw = obj["Body"].read() if hasattr(obj["Body"], "read") else bytes(obj["Body"])
    parsed = _strict_json_loads(raw.decode("utf-8"))
    embedded_sha = parsed.get("evidence_sha256") or parsed.get("manifest_sha256")
    canonical_body = {k: v for k, v in parsed.items() if k not in {"evidence_sha256", "manifest_sha256", "signature"}}
    canonical_bytes = _canonical_json_bytes(canonical_body)
    recomputed_sha = hashlib.sha256(canonical_bytes).hexdigest()
    verified = (recomputed_sha == expected_sha256) and (embedded_sha == expected_sha256)

    now = now_utc or datetime.now(timezone.utc)
    retention_verified: bool | None = None
    retention_mode: str | None = None
    retain_until_utc: str | None = None
    if verify_retention or hasattr(s3_client, "get_object_retention"):
        if not hasattr(s3_client, "get_object_retention"):
            retention_verified = False
        else:
            try:
                ret = s3_client.get_object_retention(Bucket=bucket, Key=key, VersionId=expected_version_id)
                ret_cfg = ret.get("Retention") or {}
                retention_mode = ret_cfg.get("Mode")
                retain_dt = _parse_utc_datetime(ret_cfg.get("RetainUntilDate"))
                if retain_dt is not None:
                    retain_until_utc = retain_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                retention_verified = (
                    (retention_mode in {"GOVERNANCE", "COMPLIANCE"})
                    and (retain_dt is not None)
                    and (retain_dt > now)
                )
            except Exception:  # noqa: BLE001
                retention_verified = False

    return {
        "version_id": expected_version_id,
        "latest_delete_marker_detected": latest_delete_marker,
        "retained_version_accessible": True,
        "digest_matches": verified,
        "recomputed_sha256": recomputed_sha,
        "embedded_sha256": embedded_sha,
        "actual_sha256": recomputed_sha,
        "retention_verified": retention_verified,
        "retention_mode": retention_mode,
        "retain_until_utc": retain_until_utc,
    }

def _is_strict_int(value: Any) -> bool:
    return type(value) is int


def _is_strict_bool(value: Any) -> bool:
    return type(value) is bool


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and len(value.strip()) > 0


def _next_poll_count(event: dict[str, Any], default_state_key: str) -> int:
    """Persist poll_count safely across Step Functions polling iterations (RP6-15)."""
    state_key = event.get("poll_state_key") or default_state_key
    payload = event.get("payload")
    prev = 0
    if isinstance(payload, dict):
        prior_state = payload.get(state_key)
        if isinstance(prior_state, dict) and _is_strict_int(prior_state.get("poll_count")):
            prev = prior_state["poll_count"]
    elif _is_strict_int(event.get("poll_count")):
        prev = event["poll_count"]
    return prev + 1


def build_create_snapshots_request(
    source_instance_id: str,
    run_id: str,
    snapshot_mode: str = "CRASH_CONSISTENT",
) -> dict[str, Any]:
    """Build ec2:CreateSnapshots request excluding boot volume (crash-consistent only)."""
    if snapshot_mode not in ALLOWED_SNAPSHOT_MODES:
        raise ValueError(
            f"Unsupported snapshot_mode {snapshot_mode!r}: only {sorted(ALLOWED_SNAPSHOT_MODES)} "
            "is implemented (QUIESCED is intentionally rejected until freeze/thaw hooks exist)."
        )
    return {
        "InstanceSpecification": {
            "InstanceId": source_instance_id,
            "ExcludeBootVolume": True,
        },
        "CopyTagsFromSource": "volume",
        "Description": f"RestoreProof {snapshot_mode} multi-volume snapshot set for {run_id}",
        "TagSpecifications": [
            {
                "ResourceType": "snapshot",
                "Tags": [
                    {"Key": "Project", "Value": "RestoreProof"},
                    {"Key": "OwnerLayer", "Value": "RestoreProofWorkflow"},
                    {"Key": "Role", "Value": "DrillSnapshot"},
                    {"Key": "RunId", "Value": run_id},
                    {"Key": "SnapshotMode", "Value": snapshot_mode},
                    {"Key": "SnapshotSetId", "Value": f"snapset-{hashlib.sha256(run_id.encode('utf-8')).hexdigest()[:12]}"},
                ],
            }
        ],
    }


def _tag_map(tags: list[dict[str, str]] | None) -> dict[str, str]:
    return {t["Key"]: t["Value"] for t in (tags or []) if "Key" in t and "Value" in t}


def parse_snapshot_set(response: dict[str, Any]) -> dict[str, Any]:
    """Fail-closed validation of the exact PGDATA/PGWAL multi-volume snapshot set.

    EC2 returns one shared StartTime for all snapshots created by one
    CreateSnapshots request. Requiring that timestamp, two distinct source
    VolumeIds, and two distinct SnapshotIds prevents a partial or mis-bound
    set from reaching restore-volume creation.
    """
    snaps = response.get("Snapshots") or []
    all_returned_ids = [s.get("SnapshotId") for s in snaps if isinstance(s, dict) and s.get("SnapshotId")]
    if len(snaps) != 2:
        raise ValueError(
            f"Expected exact cardinality of 2 non-boot snapshots (pgdata + pgwal), received {len(snaps)} "
            f"(returned_snapshot_ids={all_returned_ids})"
        )

    valid_states = {"pending", "completed", "error", "recoverable", "recovering"}
    roles: dict[str, str] = {}
    source_volume_map: dict[str, dict[str, str]] = {}
    source_volume_ids: set[str] = set()
    snapshot_ids: list[str] = []
    shared_start_time: datetime | None = None

    for snap in snaps:
        if not isinstance(snap, dict):
            raise ValueError("Snapshot entry must be an object")
        snap_id = snap.get("SnapshotId")
        if not _is_non_empty_str(snap_id):
            raise ValueError(f"Snapshot entry missing SnapshotId (returned_snapshot_ids={all_returned_ids})")
        if snap_id in snapshot_ids:
            raise ValueError(f"Duplicate SnapshotId {snap_id!r} in snapshot set")
        snapshot_ids.append(snap_id)

        state = snap.get("State")
        if state not in valid_states:
            raise ValueError(f"Snapshot {snap_id} has missing or unsupported state {state!r}")
        if state == "error":
            raise ValueError(f"Snapshot {snap_id} entered error state")

        start_time = _parse_utc_datetime(snap.get("StartTime"))
        if start_time is None:
            raise ValueError(f"Snapshot {snap_id} is missing a valid timezone-aware StartTime")
        if shared_start_time is None:
            shared_start_time = start_time
        elif start_time != shared_start_time:
            raise ValueError(
                "Snapshot set contains inconsistent StartTime values; snapshots must originate "
                "from the same CreateSnapshots request"
            )

        source_volume_id = snap.get("VolumeId")
        if not _is_non_empty_str(source_volume_id):
            raise ValueError(f"Snapshot {snap_id} is missing its source VolumeId")
        if source_volume_id in source_volume_ids:
            raise ValueError(f"Duplicate source VolumeId {source_volume_id!r} in snapshot set")
        source_volume_ids.add(source_volume_id)

        tags = _tag_map(snap.get("Tags"))
        role = tags.get("VolumeRole")
        if role == "root":
            raise ValueError(f"Refusing snapshot set containing root/boot volume ({snap_id})")
        if role not in {"pgdata", "pgwal"}:
            raise ValueError(
                f"Unexpected snapshot {snap_id} with unsupported VolumeRole={role!r} "
                f"(returned_snapshot_ids={all_returned_ids})"
            )
        if role in roles:
            raise ValueError(f"Duplicate snapshot role {role!r} (returned_snapshot_ids={all_returned_ids})")
        roles[role] = snap_id
        source_volume_map[source_volume_id] = {"snapshot_id": snap_id, "role": role}

    if "pgdata" not in roles or "pgwal" not in roles:
        raise ValueError(f"Snapshot set missing required VolumeRole tags; found {sorted(roles.keys())}")
    if len(source_volume_ids) != 2 or len(snapshot_ids) != 2:
        raise ValueError("Snapshot set must bind exactly two distinct source volumes to two distinct snapshots")
    return {
        "pgdata_snapshot_id": roles["pgdata"],
        "pgwal_snapshot_id": roles["pgwal"],
        "snapshot_ids": snapshot_ids,
        "source_volume_map": source_volume_map,
        "snapshot_start_time": shared_start_time.strftime("%Y-%m-%dT%H:%M:%SZ") if shared_start_time else None,
        "rto_started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def evaluate_snapshot_poll(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    if not snapshots:
        return {"state": "ERROR", "reason": "EMPTY_SNAPSHOT_LIST"}
    states = [s.get("State", "unknown") for s in snapshots]
    if any(st == "error" for st in states):
        return {"state": "ERROR", "states": states}
    if all(st == "completed" for st in states):
        return {"state": "COMPLETED", "states": states}
    return {"state": "PENDING", "states": states}


def build_validator_launch_request(
    ami_id: str,
    subnet_id: str,
    security_group_id: str,
    instance_profile_name: str,
    run_id: str,
    instance_type: str = "t4g.small",
) -> dict[str, Any]:
    """Launch isolated t4g.small validator: standard CPU credits, IMDSv2 HopLimit=1, no public IP."""
    return {
        "ClientToken": deterministic_client_token(run_id, "validator", f"{ami_id}:{subnet_id}"),
        "ImageId": ami_id,
        "InstanceType": instance_type,
        "MinCount": 1,
        "MaxCount": 1,
        "CreditSpecification": {"CpuCredits": "standard"},
        "IamInstanceProfile": {"Name": instance_profile_name},
        "NetworkInterfaces": [
            {
                "DeviceIndex": 0,
                "SubnetId": subnet_id,
                "Groups": [security_group_id],
                "AssociatePublicIpAddress": False,
            }
        ],
        "MetadataOptions": {"HttpTokens": "required", "HttpEndpoint": "enabled", "HttpPutResponseHopLimit": 1},
        "TagSpecifications": [
            {
                "ResourceType": "instance",
                "Tags": [
                    {"Key": "Project", "Value": "RestoreProof"},
                    {"Key": "Role", "Value": "CleanroomValidator"},
                    {"Key": "RunId", "Value": run_id},
                    {"Key": "OwnerLayer", "Value": "RestoreProofWorkflow"},
                ],
            },
            {
                "ResourceType": "volume",
                "Tags": [
                    {"Key": "Project", "Value": "RestoreProof"},
                    {"Key": "Role", "Value": "CleanroomValidatorRoot"},
                    {"Key": "RunId", "Value": run_id},
                    {"Key": "OwnerLayer", "Value": "RestoreProofWorkflow"},
                ],
            },
        ],
    }


def _extract_root_volume_id(instance_obj: dict[str, Any]) -> str | None:
    """Extract the validator boot/root EBS volume ID from EC2 Instance BlockDeviceMappings (RP6-06)."""
    root_dev = instance_obj.get("RootDeviceName")
    mappings = instance_obj.get("BlockDeviceMappings") or []
    for mapping in mappings:
        ebs = mapping.get("Ebs") or {}
        vol_id = ebs.get("VolumeId")
        if not vol_id:
            continue
        if root_dev and mapping.get("DeviceName") == root_dev:
            return str(vol_id)
    for mapping in mappings:
        vol_id = (mapping.get("Ebs") or {}).get("VolumeId")
        if vol_id:
            return str(vol_id)
    return None


def build_create_volume_request(
    snapshot_id: str,
    availability_zone: str,
    run_id: str,
    volume_role: str,
) -> dict[str, Any]:
    if volume_role not in {"pgdata", "pgwal"}:
        raise ValueError(f"Unsupported volume_role: {volume_role}")
    return {
        "ClientToken": deterministic_client_token(run_id, f"vol-{volume_role}", f"{snapshot_id}:{availability_zone}"),
        "AvailabilityZone": availability_zone,
        "SnapshotId": snapshot_id,
        "VolumeType": "gp3",
        "Encrypted": True,
        "TagSpecifications": [
            {
                "ResourceType": "volume",
                "Tags": [
                    {"Key": "Project", "Value": "RestoreProof"},
                    {"Key": "Role", "Value": "RestoredCleanroomVolume"},
                    {"Key": "VolumeRole", "Value": volume_role},
                    {"Key": "RunId", "Value": run_id},
                    {"Key": "OwnerLayer", "Value": "RestoreProofWorkflow"},
                ],
            }
        ],
    }


def build_ssm_validation_command(
    instance_id: str,
    run_id: str,
    pgdata_volume_id: str,
    pgwal_volume_id: str,
    evidence_bucket: str,
    expected_watermark: int,
) -> dict[str, Any]:
    log_s3_key = f"ssm-logs/{run_id}/validation.log"
    return {
        "InstanceIds": [instance_id],
        "DocumentName": "AWS-RunShellScript",
        "TimeoutSeconds": 600,
        "OutputS3BucketName": evidence_bucket,
        "OutputS3KeyPrefix": f"ssm-logs/{run_id}",
        "Parameters": {
            "commands": [
                " ".join(
                    [
                        "/usr/local/bin/restoreproof_validate.sh",
                        "--run-id",
                        shlex.quote(str(run_id)),
                        "--pgdata-vol",
                        shlex.quote(str(pgdata_volume_id)),
                        "--pgwal-vol",
                        shlex.quote(str(pgwal_volume_id)),
                        "--expected-watermark",
                        shlex.quote(str(int(expected_watermark))),
                        "--evidence-bucket",
                        shlex.quote(str(evidence_bucket)),
                        "--log-s3-key",
                        shlex.quote(str(log_s3_key)),
                    ]
                )
            ]
        },
    }


def parse_ssm_compact_result(
    stdout: str,
    stderr: str,
    *,
    expected_run_id: str | None = None,
    expected_watermark: int | None = None,
) -> dict[str, Any]:
    """Fail-closed validation of strict `restoreproof.ssm_result.v1` validator output (RP6-03)."""
    if len(stdout) >= MAX_SSM_INLINE_STDOUT:
        raise ValueError(f"SSM stdout hit 24,000-char truncation ceiling ({len(stdout)} chars)")
    if len(stderr) >= MAX_SSM_INLINE_STDERR:
        raise ValueError(f"SSM stderr hit 8,000-char truncation ceiling ({len(stderr)} chars)")
    # SSM stdout is an evidence boundary: reject duplicate keys and non-finite JSON constants.
    parsed = _strict_json_loads(stdout)
    if not isinstance(parsed, dict):
        raise ValueError("SSM validator output must be a JSON object")

    if parsed.get("schema_version") != SSM_RESULT_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported or missing SSM result schema_version: {parsed.get('schema_version')!r} "
            f"(expected {SSM_RESULT_SCHEMA_VERSION!r})"
        )

    required_str_fields = (
        "status",
        "run_id",
        "cluster_state_post_shutdown",
        "checksum_status",
        "amcheck_status",
        "log_s3_key",
        "evidence_provenance",
    )
    for field in required_str_fields:
        if not _is_non_empty_str(parsed.get(field)):
            raise ValueError(f"Missing or invalid non-empty string field in SSM result: {field}")

    required_int_fields = (
        "expected_watermark",
        "recovered_watermark",
        "recovered_row_count",
        "payload_hash_mismatch_count",
        "data_page_checksum_version",
        "pg_checksums_exit_code",
        "pg_checksums_bad_checksums",
        "amcheck_bt_errors",
        "amcheck_heapam_rows",
    )
    for field in required_int_fields:
        val = parsed.get(field)
        if not _is_strict_int(val) or val < 0:
            raise ValueError(f"Field {field!r} must be a non-negative strict int (not bool); got {val!r}")

    required_bool_fields = (
        "contiguous_rows_verified",
        "payload_hashes_verified",
        "pg_is_in_recovery_final",
    )
    for field in required_bool_fields:
        if not _is_strict_bool(parsed.get(field)):
            raise ValueError(f"Field {field!r} must be a strict bool; got {parsed.get(field)!r}")

    required_timing_fields = ("pg_crash_recovery_seconds", "validation_scan_seconds")
    for field in required_timing_fields:
        value = parsed.get(field)
        if not _is_valid_non_negative_number(value):
            raise ValueError(
                f"Field {field!r} must be a finite non-negative number (not bool/null); got {value!r}"
            )

    if parsed["status"] not in {"PASS", "FAIL"}:
        raise ValueError(f"Invalid SSM status {parsed['status']!r}; expected 'PASS' or 'FAIL'")
    if parsed["checksum_status"] not in {"PASS", "FAIL"}:
        raise ValueError(f"Invalid checksum_status {parsed['checksum_status']!r}")
    if parsed["amcheck_status"] not in {"PASS", "FAIL"}:
        raise ValueError(f"Invalid amcheck_status {parsed['amcheck_status']!r}")

    if expected_run_id is not None and parsed["run_id"] != expected_run_id:
        raise ValueError(f"SSM result run_id mismatch: expected {expected_run_id!r}, got {parsed['run_id']!r}")
    if expected_watermark is not None:
        if not _is_strict_int(expected_watermark):
            raise ValueError(f"expected_watermark must be strict int, got {expected_watermark!r}")
        if parsed["expected_watermark"] != expected_watermark:
            raise ValueError(
                f"SSM result expected_watermark mismatch: expected {expected_watermark}, got {parsed['expected_watermark']}"
            )

    # Cross-check internal consistency: status == PASS cannot contradict underlying checks
    checks_pass = (
        parsed["pg_is_in_recovery_final"] is False
        and parsed["cluster_state_post_shutdown"] == "shut down"
        and parsed["data_page_checksum_version"] == 1
        and parsed["pg_checksums_exit_code"] == 0
        and parsed["pg_checksums_bad_checksums"] == 0
        and parsed["checksum_status"] == "PASS"
        and parsed["amcheck_status"] == "PASS"
        and parsed["amcheck_bt_errors"] == 0
        and parsed["amcheck_heapam_rows"] == 0
        and parsed["contiguous_rows_verified"] is True
        and parsed["payload_hashes_verified"] is True
        and parsed["payload_hash_mismatch_count"] == 0
        and parsed["recovered_watermark"] >= parsed["expected_watermark"]
        and parsed["recovered_row_count"] == parsed["recovered_watermark"]
    )
    if parsed["status"] == "PASS" and not checks_pass:
        raise ValueError("Contradictory SSM result: status='PASS' disagrees with underlying proof fields")

    return parsed


def build_evidence_manifest(
    run_id: str,
    snapshot_mode: str,
    rto_started_at: str,
    rto_completed_at: str,
    rto_seconds: float,
    expected_watermark: int,
    recovered_watermark: int,
    checksum_status: str,
    cleanup_status: str,
    *,
    aws_region: str = "ap-south-1",
    pg_is_in_recovery_final: bool,
    cluster_state_post_shutdown: str,
    data_page_checksum_version: int,
    pg_checksums_exit_code: int,
    pg_checksums_bad_checksums: int,
    amcheck_bt_errors: int,
    amcheck_heapam_rows: int,
    recovered_row_count: int | None = None,
    contiguous_rows_verified: bool,
    payload_hashes_verified: bool,
    payload_hash_mismatch_count: int,
    amcheck_status: str,
    log_s3_key: str | None = None,
    log_s3_verified: bool,
    evidence_provenance: str = "aws_cleanroom_ssm_validator",
    orphan_aws_resources: list[str] | None = None,
    prev_evidence_sha256: str = "0" * 64,
    sequence_no: int = 1,
) -> dict[str, Any]:
    """Assemble unified strict `restoreproof.evidence.v1` SHA-256 WORM evidence manifest (RP6-03)."""
    for fname, val in (
        ("expected_watermark", expected_watermark),
        ("recovered_watermark", recovered_watermark),
        ("data_page_checksum_version", data_page_checksum_version),
        ("pg_checksums_exit_code", pg_checksums_exit_code),
        ("pg_checksums_bad_checksums", pg_checksums_bad_checksums),
        ("amcheck_bt_errors", amcheck_bt_errors),
        ("amcheck_heapam_rows", amcheck_heapam_rows),
        ("payload_hash_mismatch_count", payload_hash_mismatch_count),
        ("sequence_no", sequence_no),
    ):
        if not _is_strict_int(val):
            raise ValueError(f"build_evidence_manifest: {fname} must be strict int (not bool), got {val!r}")

    for fname, val in (
        ("pg_is_in_recovery_final", pg_is_in_recovery_final),
        ("contiguous_rows_verified", contiguous_rows_verified),
        ("payload_hashes_verified", payload_hashes_verified),
        ("log_s3_verified", log_s3_verified),
    ):
        if not _is_strict_bool(val):
            raise ValueError(f"build_evidence_manifest: {fname} must be strict bool, got {val!r}")

    row_count = recovered_watermark if recovered_row_count is None else recovered_row_count
    if not _is_strict_int(row_count):
        raise ValueError(f"build_evidence_manifest: recovered_row_count must be strict int, got {row_count!r}")

    orphans = list(orphan_aws_resources or [])
    clean_ok = cleanup_status in {"VERIFIED_ZERO_ORPHANS", "CLEAN", "VERIFIED_CLEAN"} and len(orphans) == 0
    normalized_cleanup_status = (
        "VERIFIED_ZERO_ORPHANS" if clean_ok
        else "ORPHANS_REMAINING" if orphans
        else cleanup_status if cleanup_status in {"CLEANUP_UNVERIFIED", "UNKNOWN", "NOT_APPLICABLE"}
        else "CLEANUP_UNVERIFIED"
    )

    all_ok = (
        pg_is_in_recovery_final is False
        and cluster_state_post_shutdown == "shut down"
        and data_page_checksum_version == 1
        and pg_checksums_exit_code == 0
        and pg_checksums_bad_checksums == 0
        and amcheck_status == "PASS"
        and amcheck_bt_errors == 0
        and amcheck_heapam_rows == 0
        and recovered_watermark >= expected_watermark
        and row_count == recovered_watermark
        and contiguous_rows_verified is True
        and payload_hashes_verified is True
        and payload_hash_mismatch_count == 0
        and checksum_status == "PASS"
        and log_s3_verified is True
        and clean_ok
    )
    verdict = "PASS" if all_ok else "FAIL"
    rounded_rto = round(float(rto_seconds), 2)
    normalized_rto: int | float = int(rounded_rto) if rounded_rto.is_integer() else rounded_rto

    checks: dict[str, Any] = {
        "pg_is_in_recovery_final": pg_is_in_recovery_final,
        "cluster_state_post_shutdown": cluster_state_post_shutdown,
        "data_page_checksum_version": data_page_checksum_version,
        "pg_checksums_exit_code": pg_checksums_exit_code,
        "pg_checksums_bad_checksums": pg_checksums_bad_checksums,
        "amcheck_status": amcheck_status,
        "amcheck_bt_errors": amcheck_bt_errors,
        "amcheck_heapam_rows": amcheck_heapam_rows,
        "watermark_expected_seq": expected_watermark,
        "watermark_recovered_seq": recovered_watermark,
        "recovered_row_count": row_count,
        "contiguous_rows_verified": contiguous_rows_verified,
        "payload_hashes_verified": payload_hashes_verified,
        "payload_hash_mismatch_count": payload_hash_mismatch_count,
        "diagnostic_log_s3_verified": log_s3_verified,
        "orphan_aws_resources": orphans,
    }
    if log_s3_key:
        checks["diagnostic_log_s3_key"] = log_s3_key

    body: dict[str, Any] = {
        "schema_version": "restoreproof.evidence.v1",
        "execution_mode": "aws_cleanroom",
        "evidence_provenance": evidence_provenance,
        "not_a_live_run": False,
        "run_id": run_id,
        "sequence_no": sequence_no,
        "prev_evidence_sha256": prev_evidence_sha256,
        "timestamp_ms": int(datetime.strptime(rto_completed_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000),
        "aws_region": aws_region,
        "snapshot_mode": snapshot_mode,
        "pg_major_version": 17,
        "rto_started_at": rto_started_at,
        "rto_completed_at": rto_completed_at,
        "rto_seconds": normalized_rto,
        "verdict": verdict,
        "failure_code": None if verdict == "PASS" else "INTEGRITY_OR_CLEANUP_FAILURE",
        "cleanup_status": normalized_cleanup_status,
        "checks": checks,
    }
    body["drill_status"] = verdict
    # The builder only assembles a local manifest. The write_evidence action
    # upgrades this to WRITTEN_IMMUTABLE only after S3 version/retention proof.
    body["evidence_status"] = "LOCAL_UNSIGNED"
    body["aws_origin_established"] = False
    body["phase_timings"] = {
        "clock_source": "utc_orchestrator_and_validator",
        "snapshot_completion_seconds": None,
        "cleanroom_provision_seconds": None,
        "pg_crash_recovery_seconds": None,
        "validation_scan_seconds": None,
        "cleanup_duration_seconds": None,
        "recovery_validation_duration_seconds": None,
        "total_drill_duration_seconds": round(float(rto_seconds), 2),
    }
    body["integrity_layers"] = {
        "semantic": "PASSED" if (
            recovered_watermark >= expected_watermark
            and contiguous_rows_verified is True
            and payload_hashes_verified is True
            and payload_hash_mismatch_count == 0
        ) else "FAILED",
        "structural_pg_amcheck": "PASSED" if (
            amcheck_status == "PASS" and amcheck_bt_errors == 0 and amcheck_heapam_rows == 0
        ) else "FAILED",
        "physical_pg_checksums": "PASSED" if (
            checksum_status == "PASS" and pg_checksums_exit_code == 0 and pg_checksums_bad_checksums == 0
        ) else "FAILED",
    }
    canonical = _canonical_json_bytes(body)
    digest = hashlib.sha256(canonical).hexdigest()
    body["evidence_sha256"] = digest
    body["manifest_sha256"] = digest
    return body


def extract_cleanup_targets(event: dict[str, Any]) -> dict[str, Any]:
    """Collect validator instance, root volume, restored pgdata/pgwal volumes, and drill snapshots (RP6-06)."""
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else event
    cleanroom = payload.get("cleanroom_result") or {}
    cleanroom_ready = payload.get("cleanroom_ready") or {}
    snapshots = payload.get("snapshot_result") or {}

    root_vol = cleanroom.get("validator_root_volume_id") or cleanroom_ready.get("validator_root_volume_id")
    volume_ids = [
        v
        for v in (
            root_vol,
            cleanroom.get("pgdata_volume_id"),
            cleanroom.get("pgwal_volume_id"),
            *(cleanroom.get("volume_ids") or []),
        )
        if v
    ]
    return {
        "run_id": payload.get("run_id") or event.get("run_id"),
        "validator_instance_id": cleanroom.get("validator_instance_id"),
        "validator_root_volume_id": root_vol,
        "volume_ids": list(dict.fromkeys(volume_ids)),
        "snapshot_ids": list(dict.fromkeys(snapshots.get("snapshot_ids") or [])),
        "reason": event.get("reason", "CLEANUP"),
    }


def dispatch_action(
    event: dict[str, Any],
    ec2_client: Any,
    ssm_client: Any,
    s3_client: Any,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Testable core action router supporting all async Step Functions actions."""
    cfg = env if env is not None else os.environ
    action = event.get("action")

    if action == "create_snapshots":
        run_id = event["run_id"]
        exec_arn = str(event.get("execution_arn") or "")
        _persist_run_lease(s3_client, cfg, run_id, "CREATED", execution_arn=exec_arn, require_durable=True)
        snap_res = reconcile_create_snapshots(
            ec2_client=ec2_client,
            source_instance_id=event["source_instance_id"],
            run_id=run_id,
            snapshot_mode=event.get("snapshot_mode", "CRASH_CONSISTENT"),
            s3_client=s3_client,
            journal_bucket=(cfg.get("LEASE_BUCKET") or cfg.get("EVIDENCE_BUCKET") or None),
            require_s3_journal=True,
        )
        _persist_run_lease(
            s3_client,
            cfg,
            run_id,
            "ACTIVE",
            execution_arn=exec_arn,
            resource_ids={"snapshot_ids": snap_res.get("snapshot_ids", [])},
            require_durable=True,
        )
        return snap_res

    if action == "check_snapshots":
        snap_ids = (event.get("snapshot_result") or {}).get("snapshot_ids") or []
        poll_count = _next_poll_count(event, "snapshot_poll")
        if not snap_ids:
            return {"state": "ERROR", "reason": "NO_SNAPSHOT_IDS_PROVIDED", "poll_count": poll_count}
        resp = ec2_client.describe_snapshots(SnapshotIds=snap_ids)
        out = evaluate_snapshot_poll(resp.get("Snapshots", []))
        out["poll_count"] = poll_count
        return out

    if action == "launch_cleanroom":
        run_id = event["run_id"]
        exec_arn = str(event.get("execution_arn") or "")
        _persist_run_lease(s3_client, cfg, run_id, "ACTIVE", execution_arn=exec_arn, require_durable=True)
        az = cfg["AVAILABILITY_ZONE"]
        snap_res = event["snapshot_result"]
        inst_req = build_validator_launch_request(
            ami_id=cfg["VALIDATOR_AMI_ID"],
            subnet_id=cfg["CLEANROOM_SUBNET_ID"],
            security_group_id=cfg["CLEANROOM_SG_ID"],
            instance_profile_name=cfg["VALIDATOR_PROFILE_NAME"],
            run_id=run_id,
            instance_type=cfg.get("VALIDATOR_INSTANCE_TYPE", "t4g.small"),
        )
        instance_id: str | None = None
        root_vol_id: str | None = None
        created_vols: list[str] = []
        try:
            inst_resp = ec2_client.run_instances(**inst_req)
            inst_obj = inst_resp["Instances"][0]
            instance_id = inst_obj["InstanceId"]
            root_vol_id = _extract_root_volume_id(inst_obj)
            pgdata_vol = ec2_client.create_volume(
                **build_create_volume_request(snap_res["pgdata_snapshot_id"], az, run_id, "pgdata")
            )["VolumeId"]
            created_vols.append(pgdata_vol)
            pgwal_vol = ec2_client.create_volume(
                **build_create_volume_request(snap_res["pgwal_snapshot_id"], az, run_id, "pgwal")
            )["VolumeId"]
            created_vols.append(pgwal_vol)
        except Exception:
            for vid in created_vols:
                try:
                    ec2_client.delete_volume(VolumeId=vid)
                except Exception:  # noqa: BLE001
                    pass
            if instance_id:
                try:
                    ec2_client.terminate_instances(InstanceIds=[instance_id])
                except Exception:  # noqa: BLE001
                    pass
            raise

        _persist_run_lease(
            s3_client,
            cfg,
            run_id,
            "ACTIVE",
            execution_arn=exec_arn,
            resource_ids={
                "validator_instance_id": instance_id,
                "validator_root_volume_id": root_vol_id,
                "volume_ids": [pgdata_vol, pgwal_vol],
            },
        )
        return {
            "validator_instance_id": instance_id,
            "validator_root_volume_id": root_vol_id,
            "pgdata_volume_id": pgdata_vol,
            "pgwal_volume_id": pgwal_vol,
            "volume_ids": [pgdata_vol, pgwal_vol],
        }

    if action == "poll_cleanroom_ready":
        cr = event["cleanroom_result"]
        poll_count = _next_poll_count(event, "cleanroom_ready")
        inst_resp = ec2_client.describe_instances(InstanceIds=[cr["validator_instance_id"]])
        inst_obj = (
            inst_resp["Reservations"][0]["Instances"][0]
            if inst_resp.get("Reservations") and inst_resp["Reservations"][0].get("Instances")
            else {}
        )
        inst_state = (inst_obj.get("State") or {}).get("Name", "unknown")
        root_vol_id = _extract_root_volume_id(inst_obj) or cr.get("validator_root_volume_id")
        vol_resp = ec2_client.describe_volumes(VolumeIds=cr["volume_ids"])
        vol_states = [v.get("State", "unknown") for v in vol_resp.get("Volumes", [])]
        failed = inst_state in {"terminated", "shutting-down", "stopped"} or any(
            vs in {"error", "deleted", "deleting"} for vs in vol_states
        )
        ready = inst_state == "running" and len(vol_states) == len(cr["volume_ids"]) and all(
            vs == "available" for vs in vol_states
        )
        return {
            "ready": ready,
            "failed": failed,
            "instance_state": inst_state,
            "validator_root_volume_id": root_vol_id,
            "volume_states": vol_states,
            "poll_count": poll_count,
        }

    if action == "attach_cleanroom_volumes":
        cr = event["cleanroom_result"]
        ec2_client.attach_volume(
            VolumeId=cr["pgdata_volume_id"], InstanceId=cr["validator_instance_id"], Device="/dev/sdf"
        )
        ec2_client.attach_volume(
            VolumeId=cr["pgwal_volume_id"], InstanceId=cr["validator_instance_id"], Device="/dev/sdg"
        )
        return {"attached_requested": True, "volume_ids": cr["volume_ids"]}

    if action == "poll_ssm_ready":
        cr = event["cleanroom_result"]
        poll_count = _next_poll_count(event, "ssm_ready")
        vol_resp = ec2_client.describe_volumes(VolumeIds=cr["volume_ids"])
        vols_in_use = len(vol_resp.get("Volumes", [])) == len(cr["volume_ids"]) and all(
            v.get("State") == "in-use" for v in vol_resp.get("Volumes", [])
        )
        ssm_info = ssm_client.describe_instance_information(
            Filters=[{"Key": "InstanceIds", "Values": [cr["validator_instance_id"]]}]
        )
        info_list = ssm_info.get("InstanceInformationList", [])
        ssm_online = any(i.get("PingStatus") == "Online" for i in info_list)
        return {
            "ready": bool(vols_in_use and ssm_online),
            "volumes_in_use": vols_in_use,
            "ssm_online": ssm_online,
            "poll_count": poll_count,
        }

    if action == "start_validation":
        cleanroom = event["cleanroom_result"]
        cmd = build_ssm_validation_command(
            instance_id=cleanroom["validator_instance_id"],
            run_id=event["run_id"],
            pgdata_volume_id=cleanroom["pgdata_volume_id"],
            pgwal_volume_id=cleanroom["pgwal_volume_id"],
            evidence_bucket=cfg["EVIDENCE_BUCKET"],
            expected_watermark=int(event["expected_watermark"]),
        )
        resp = ssm_client.send_command(**cmd)
        return {
            "command_id": resp["Command"]["CommandId"],
            "instance_id": cleanroom["validator_instance_id"],
        }

    if action == "poll_validation":
        dispatch = event["validation_dispatch"]
        poll_count = _next_poll_count(event, "validation_result")
        try:
            inv = ssm_client.get_command_invocation(
                CommandId=dispatch["command_id"],
                InstanceId=dispatch["instance_id"],
            )
        except Exception as exc:  # noqa: BLE001
            err_code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if err_code == "InvocationDoesNotExist" or "InvocationDoesNotExist" in str(exc):
                return {"invocation_status": "Pending", "stderr_preview": "", "poll_count": poll_count}
            raise
        status = inv.get("Status", "InProgress")
        if status == "Success":
            exp_wm = event.get("expected_watermark")
            compact = parse_ssm_compact_result(
                inv.get("StandardOutputContent", ""),
                inv.get("StandardErrorContent", ""),
                expected_run_id=event.get("run_id"),
                expected_watermark=exp_wm if _is_strict_int(exp_wm) else None,
            )
            # RP6-10: Verify diagnostic log object actually exists in S3 with ContentLength > 0
            log_verified = False
            bucket = cfg.get("EVIDENCE_BUCKET")
            if s3_client is not None and bucket:
                head = s3_client.head_object(Bucket=bucket, Key=compact["log_s3_key"])
                content_len = head.get("ContentLength", 0)
                if not _is_strict_int(content_len) or content_len <= 0:
                    raise ValueError(
                        f"Diagnostic log S3 object s3://{bucket}/{compact['log_s3_key']} is empty (ContentLength={content_len})"
                    )
                log_verified = True
            return {
                "invocation_status": "Success",
                "completed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "diagnostic_log_s3_verified": log_verified,
                "poll_count": poll_count,
                **compact,
            }
        return {
            "invocation_status": status,
            "stderr_preview": (inv.get("StandardErrorContent", ""))[:500],
            "poll_count": poll_count,
        }

    if action == "cleanup_cleanroom":
        targets = extract_cleanup_targets(event)
        if targets.get("run_id"):
            _persist_run_lease(
                s3_client,
                cfg,
                targets.get("run_id"),
                "CLEANUP_IN_PROGRESS",
                execution_arn=str(event.get("execution_arn") or ""),
                resource_ids=targets,
                require_durable=False,
            )
        deleted_instances: list[str] = []
        deleted_volumes: list[str] = []
        deleted_snapshots: list[str] = []
        errors: list[str] = []

        inst_id = targets["validator_instance_id"]
        root_vol_id = targets["validator_root_volume_id"]
        if inst_id and not root_vol_id:
            # Reconcile root volume ID from DescribeInstances before terminating if not already recorded
            try:
                resp = ec2_client.describe_instances(InstanceIds=[inst_id])
                for res in resp.get("Reservations", []):
                    for inst in res.get("Instances", []):
                        discovered_root = _extract_root_volume_id(inst)
                        if discovered_root:
                            root_vol_id = discovered_root
                            if discovered_root not in targets["volume_ids"]:
                                targets["volume_ids"].append(discovered_root)
            except Exception:  # noqa: BLE001
                pass

        if inst_id:
            try:
                ec2_client.terminate_instances(InstanceIds=[inst_id])
                deleted_instances.append(inst_id)
            except Exception as exc:  # noqa: BLE001
                if "InvalidInstanceID.NotFound" not in str(exc):
                    errors.append(f"instance:{inst_id}:{exc}")

        for vol_id in targets["volume_ids"]:
            if vol_id == root_vol_id:
                # Root volume is DeleteOnTermination=true on instance termination; attempt explicit delete only if still available later
                continue
            try:
                try:
                    ec2_client.detach_volume(VolumeId=vol_id, Force=True)
                except Exception:  # noqa: BLE001
                    pass
                ec2_client.delete_volume(VolumeId=vol_id)
                deleted_volumes.append(vol_id)
            except Exception as exc:  # noqa: BLE001
                if "InvalidVolume.NotFound" not in str(exc):
                    errors.append(f"volume:{vol_id}:{exc}")

        for snap_id in targets["snapshot_ids"]:
            try:
                ec2_client.delete_snapshot(SnapshotId=snap_id)
                deleted_snapshots.append(snap_id)
            except Exception as exc:  # noqa: BLE001
                if "InvalidSnapshot.NotFound" not in str(exc):
                    errors.append(f"snapshot:{snap_id}:{exc}")

        if errors:
            raise RuntimeError(f"Cleanroom cleanup encountered errors: {'; '.join(errors)}")

        return {
            "cleanup_reason": targets["reason"],
            "terminated_instances": deleted_instances,
            "validator_root_volume_id": root_vol_id,
            "deleted_volumes": deleted_volumes,
            "deleted_snapshots": deleted_snapshots,
            "errors": errors,
        }

    if action == "verify_cleanup":
        targets = extract_cleanup_targets(event)
        poll_count = _next_poll_count(event, "cleanup_verification")
        remaining: list[str] = []

        # Also pick up root volume discovered during cleanup_cleanroom
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        cleanup_res = payload.get("cleanup_result") or {}
        root_vol_id = targets["validator_root_volume_id"] or cleanup_res.get("validator_root_volume_id")
        tracked_volumes = list(dict.fromkeys([v for v in [root_vol_id, *targets["volume_ids"]] if v]))

        inst_id = targets["validator_instance_id"]
        if inst_id:
            try:
                resp = ec2_client.describe_instances(InstanceIds=[inst_id])
                for res in resp.get("Reservations", []):
                    for inst in res.get("Instances", []):
                        discovered_root = _extract_root_volume_id(inst)
                        if discovered_root and discovered_root not in tracked_volumes:
                            tracked_volumes.append(discovered_root)
                            root_vol_id = discovered_root
                        if inst.get("State", {}).get("Name") != "terminated":
                            remaining.append(inst_id)
            except Exception as exc:  # noqa: BLE001
                if "InvalidInstanceID.NotFound" not in str(exc):
                    raise

        for vol_id in tracked_volumes:
            try:
                resp = ec2_client.describe_volumes(VolumeIds=[vol_id])
                for vol in resp.get("Volumes", []):
                    if vol.get("State") not in {"deleted"}:
                        remaining.append(vol_id)
            except Exception as exc:  # noqa: BLE001
                if "InvalidVolume.NotFound" not in str(exc):
                    raise

        for snap_id in targets["snapshot_ids"]:
            try:
                resp = ec2_client.describe_snapshots(SnapshotIds=[snap_id])
                if resp.get("Snapshots"):
                    remaining.append(snap_id)
            except Exception as exc:  # noqa: BLE001
                if "InvalidSnapshot.NotFound" not in str(exc):
                    raise

        if len(remaining) == 0 and targets.get("run_id"):
            _persist_run_lease(
                s3_client,
                cfg,
                targets.get("run_id"),
                "CLEANUP_VERIFIED",
                execution_arn=str(event.get("execution_arn") or ""),
                resource_ids=targets,
                require_durable=False,
            )
        return {
            "verified_zero_orphans": len(remaining) == 0,
            "validator_root_volume_id": root_vol_id,
            "tracked_volume_ids": tracked_volumes,
            "remaining_resources": remaining,
            "cleanup_status": "VERIFIED_ZERO_ORPHANS" if not remaining else "CLEANUP_PENDING",
            "poll_count": poll_count,
        }

    if action == "write_evidence":
        val = event["validation_result"]
        snap = event["snapshot_result"]
        cv = event.get("cleanup_verification") or {}

        # RP6-03: Re-validate strict proof contract with ZERO favorable defaults
        required_val_fields = (
            "schema_version",
            "run_id",
            "expected_watermark",
            "recovered_watermark",
            "recovered_row_count",
            "contiguous_rows_verified",
            "payload_hashes_verified",
            "payload_hash_mismatch_count",
            "pg_is_in_recovery_final",
            "cluster_state_post_shutdown",
            "data_page_checksum_version",
            "pg_checksums_exit_code",
            "pg_checksums_bad_checksums",
            "checksum_status",
            "amcheck_status",
            "amcheck_bt_errors",
            "amcheck_heapam_rows",
            "log_s3_key",
            "evidence_provenance",
            "pg_crash_recovery_seconds",
            "validation_scan_seconds",
        )
        missing = [k for k in required_val_fields if k not in val]
        if missing:
            raise ValueError(f"Refusing to write evidence manifest: missing required validation_result fields {missing}")
        if val["schema_version"] != SSM_RESULT_SCHEMA_VERSION:
            raise ValueError(f"Unsupported validation_result schema_version: {val['schema_version']!r}")
        if val["run_id"] != event["run_id"]:
            raise ValueError(f"validation_result.run_id {val['run_id']!r} != event.run_id {event['run_id']!r}")
        if not _is_strict_int(event["expected_watermark"]) or val["expected_watermark"] != event["expected_watermark"]:
            raise ValueError("validation_result.expected_watermark does not match execution expected_watermark")

        started_iso = snap.get("rto_started_at") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        completed_iso = val.get("completed_at_utc") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        t0 = datetime.strptime(started_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        t1 = datetime.strptime(completed_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        rto_seconds = max(0.0, (t1 - t0).total_seconds())

        verified_clean = cv.get("verified_zero_orphans") is True
        remaining = list(cv.get("remaining_resources") or [])
        cleanup_status = "VERIFIED_ZERO_ORPHANS" if (verified_clean and not remaining) else "CLEANUP_UNVERIFIED"

        log_s3_verified = val.get("diagnostic_log_s3_verified") is True
        if not log_s3_verified and s3_client is not None and cfg.get("EVIDENCE_BUCKET"):
            head = s3_client.head_object(Bucket=cfg["EVIDENCE_BUCKET"], Key=val["log_s3_key"])
            log_s3_verified = _is_strict_int(head.get("ContentLength")) and head["ContentLength"] > 0

        manifest = build_evidence_manifest(
            run_id=event["run_id"],
            snapshot_mode=event.get("snapshot_mode", "CRASH_CONSISTENT"),
            rto_started_at=started_iso,
            rto_completed_at=completed_iso,
            rto_seconds=rto_seconds,
            expected_watermark=event["expected_watermark"],
            recovered_watermark=val["recovered_watermark"],
            checksum_status=val["checksum_status"],
            cleanup_status=cleanup_status,
            aws_region=cfg.get("AWS_REGION", "ap-south-1"),
            pg_is_in_recovery_final=val["pg_is_in_recovery_final"],
            cluster_state_post_shutdown=val["cluster_state_post_shutdown"],
            data_page_checksum_version=val["data_page_checksum_version"],
            pg_checksums_exit_code=val["pg_checksums_exit_code"],
            pg_checksums_bad_checksums=val["pg_checksums_bad_checksums"],
            amcheck_status=val["amcheck_status"],
            amcheck_bt_errors=val["amcheck_bt_errors"],
            amcheck_heapam_rows=val["amcheck_heapam_rows"],
            recovered_row_count=val["recovered_row_count"],
            contiguous_rows_verified=val["contiguous_rows_verified"],
            payload_hashes_verified=val["payload_hashes_verified"],
            payload_hash_mismatch_count=val["payload_hash_mismatch_count"],
            log_s3_key=val["log_s3_key"],
            log_s3_verified=log_s3_verified,
            evidence_provenance=val["evidence_provenance"],
            orphan_aws_resources=remaining,
        )
        # v6.2-Hardening-RC5: Independent phase timings (RC2-06 / RP-RC3-005) — NEVER substitute rto_seconds when validation timings are missing
        pg_rec_sec = val.get("pg_crash_recovery_seconds")
        val_scan_sec = val.get("validation_scan_seconds")
        cleanup_sec = cv.get("cleanup_duration_seconds")
        if not _is_valid_non_negative_number(pg_rec_sec) or not _is_valid_non_negative_number(val_scan_sec):
            raise ValueError(
                "Refusing to write evidence: pg_crash_recovery_seconds and validation_scan_seconds "
                "must both be finite non-negative numbers."
            )
        for timing_name, timing_val in (
            ("pg_crash_recovery_seconds", pg_rec_sec),
            ("validation_scan_seconds", val_scan_sec),
            ("cleanup_duration_seconds", cleanup_sec),
        ):
            if timing_val is not None and not _is_valid_non_negative_number(timing_val):
                raise ValueError(
                    f"Invalid phase timing {timing_name!r}: expected non-negative finite number (not bool), got {timing_val!r}"
                )
        if pg_rec_sec is not None and val_scan_sec is not None:
            recovery_val_sec: float | None = round(float(pg_rec_sec) + float(val_scan_sec), 2)
        else:
            recovery_val_sec = None
        total_drill_sec = round(float(rto_seconds) + (float(cleanup_sec) if cleanup_sec is not None else 0.0), 2)

        manifest["phase_timings"] = {
            "clock_source": "utc_orchestrator_and_validator",
            "snapshot_completion_seconds": snap.get("snapshot_completion_seconds"),
            "cleanroom_provision_seconds": (event.get("cleanroom_result") or {}).get("cleanroom_provision_seconds"),
            "pg_crash_recovery_seconds": pg_rec_sec,
            "validation_scan_seconds": val_scan_sec,
            "cleanup_duration_seconds": cleanup_sec,
            "recovery_validation_duration_seconds": recovery_val_sec,
            "total_drill_duration_seconds": total_drill_sec,
        }
        manifest["restore_validation_duration_seconds"] = recovery_val_sec
        manifest["generated_at_utc"] = completed_iso
        if "generated_at" in manifest:
            manifest["generated_at"] = completed_iso
        manifest["drill_status"] = "PASS" if manifest.get("verdict") == "PASS" else "FAIL"
        manifest["evidence_status"] = "WRITTEN_IMMUTABLE"
        manifest["cleanup_status"] = cleanup_status
        manifest["aws_origin_established"] = False
        manifest["integrity_layers"] = (
            val["integrity_layers"]
            if isinstance(val.get("integrity_layers"), dict)
            else {
                "semantic": "PASSED" if (val["contiguous_rows_verified"] and val["payload_hashes_verified"] and val["payload_hash_mismatch_count"] == 0) else "FAILED",
                "structural_pg_amcheck": "PASSED" if (val["amcheck_status"] == "PASS" and val["amcheck_bt_errors"] == 0) else "FAILED",
                "physical_pg_checksums": "PASSED" if (val["checksum_status"] == "PASS" and val["pg_checksums_exit_code"] == 0 and val["pg_checksums_bad_checksums"] == 0) else "FAILED",
            }
        )

        # Recompute canonical evidence_sha256 & manifest_sha256 over the complete deterministic payload
        manifest_for_hash = {k: v for k, v in manifest.items() if k not in {"evidence_sha256", "manifest_sha256", "signature"}}
        canonical_manifest_bytes = _canonical_json_bytes(manifest_for_hash)
        canonical_sha = hashlib.sha256(canonical_manifest_bytes).hexdigest()
        manifest["evidence_sha256"] = canonical_sha
        manifest["manifest_sha256"] = canonical_sha

        key = f"runs/{event['run_id']}/evidence_manifest.json"
        body_bytes = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")

        # True atomic write-once conditional PutObject with IfNoneMatch="*" (RC2-03)
        idempotent_existing = False
        version_id = None
        try:
            put_resp = s3_client.put_object(
                Bucket=cfg["EVIDENCE_BUCKET"],
                Key=key,
                Body=body_bytes,
                ContentType="application/json",
                ChecksumAlgorithm="SHA256",
                IfNoneMatch="*",
            )
            version_id = put_resp.get("VersionId") if isinstance(put_resp, dict) else None
        except Exception as exc:  # noqa: BLE001
            if _is_precondition_failed(exc):
                # 412 PreconditionFailed: object already exists — read & recompute canonical digest (never suppress AccessDenied!)
                existing_obj = s3_client.get_object(Bucket=cfg["EVIDENCE_BUCKET"], Key=key)
                existing_raw = existing_obj["Body"].read() if hasattr(existing_obj["Body"], "read") else bytes(existing_obj["Body"])
                existing_parsed = _strict_json_loads(existing_raw.decode("utf-8"))
                existing_for_hash = {k: v for k, v in existing_parsed.items() if k not in {"evidence_sha256", "manifest_sha256", "signature"}}
                existing_canonical_sha = hashlib.sha256(
                    _canonical_json_bytes(existing_for_hash)
                ).hexdigest()
                if existing_canonical_sha == canonical_sha:
                    idempotent_existing = True
                    version_id = existing_obj.get("VersionId")
                else:
                    raise EvidenceConflictError(
                        f"Evidence conflict at s3://{cfg['EVIDENCE_BUCKET']}/{key}: existing canonical digest "
                        f"{existing_canonical_sha} != {canonical_sha}; refusing overwrite."
                    ) from exc
            elif _is_conditional_conflict(exc):
                raise TransientS3Error(f"S3 409 ConditionalRequestConflict on {key}: {exc}") from exc
            else:
                raise _classify_aws_error(exc, s3=True) from exc

        # Operational post-write VersionId + Object Lock retention verification (RC2-04 / RP-RC3-003)
        if not _is_non_empty_str(version_id):
            raise EvidenceConflictError(
                f"Refusing WRITTEN_IMMUTABLE for s3://{cfg['EVIDENCE_BUCKET']}/{key}: "
                "S3 did not return a VersionId (bucket versioning/Object Lock unverified)."
            )
        if not hasattr(s3_client, "get_object"):
            raise EvidenceConflictError(
                f"Refusing WRITTEN_IMMUTABLE for s3://{cfg['EVIDENCE_BUCKET']}/{key}@{version_id}: "
                "S3 client cannot perform post-write version verification."
            )
        post_write_verification = verify_s3_evidence_version(
            s3_client, cfg["EVIDENCE_BUCKET"], key, version_id, canonical_sha, verify_retention=True
        )
        if not post_write_verification["digest_matches"]:
            raise EvidenceConflictError(
                f"Post-write version digest verification failed for s3://{cfg['EVIDENCE_BUCKET']}/{key}@{version_id}"
            )
        if post_write_verification.get("retention_verified") is not True:
            raise EvidenceConflictError(
                f"Post-write Object Lock retention verification failed for s3://{cfg['EVIDENCE_BUCKET']}/{key}@{version_id} "
                f"(mode={post_write_verification.get('retention_mode')!r}, "
                f"retain_until_utc={post_write_verification.get('retain_until_utc')!r}); refusing WRITTEN_IMMUTABLE."
            )

        # Persist terminal lease state (RC2-01 / RP-RC3-002)
        terminal_state = "TERMINAL_SUCCESS" if manifest["drill_status"] == "PASS" else "TERMINAL_FAILURE"
        _persist_run_lease(
            s3_client,
            cfg,
            event["run_id"],
            terminal_state,
            execution_arn=str(event.get("execution_arn") or ""),
            require_durable=True,
        )

        return {
            "s3_key": key,
            "s3_object_version_id": version_id,
            "idempotent_existing": idempotent_existing,
            "post_write_version_verified": True,
            "retention_verified": True,
            "retention_mode": post_write_verification.get("retention_mode"),
            "retain_until_utc": post_write_verification.get("retain_until_utc"),
            "verdict": manifest["verdict"],
            "drill_status": manifest["drill_status"],
            "evidence_status": "WRITTEN_IMMUTABLE",
            "cleanup_status": cleanup_status,
            "manifest_sha256": canonical_sha,
            "evidence_sha256": canonical_sha,
        }

    raise ValueError(f"Unsupported orchestrator action: {action}")


def lambda_handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    import boto3  # noqa: PLC0415

    return dispatch_action(
        event=event,
        ec2_client=boto3.client("ec2"),
        ssm_client=boto3.client("ssm"),
        s3_client=boto3.client("s3"),
    )
