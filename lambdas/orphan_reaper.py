"""RestoreProof Orphan Reaper Lambda (v6.2-Hardening-RC4).

Protects source DB, long-lived evidence vault, any resource owned by an active Step Functions
execution (`active_run_ids` resolved via `describe_execution()["input"]["run_id"]`, RP6-16),
and enforces a mandatory, fail-closed durable S3 Run Lease Registry (`leases/<run_id>.json`, RC2-01).
- Never accepts caller-supplied `lease_bucket` overrides (reads trusted `LEASE_BUCKET` env var only).
- Fails closed (`cleanup_status="UNKNOWN"`, `reaped=[]`) if `LEASE_BUCKET` is unconfigured,
  if S3/SFN pagination is incomplete, if `DescribeExecution` fails, or if a candidate resource
  has no corresponding durable lease record.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

_LOGGER = logging.getLogger(__name__)
if not _LOGGER.handlers:
    logging.basicConfig(level=logging.INFO)


def _log_json(event_name: str, **fields: Any) -> None:
    """Emit structured JSON log line for CloudWatch Logs Insights."""
    _LOGGER.info(json.dumps({"component": __name__, "event": event_name, **fields}, sort_keys=True, default=str))


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate keys in Step Functions execution input before ownership parsing."""
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"Duplicate JSON key in execution input: {key!r}")
        value[key] = item
    return value


def _reject_non_finite_json_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON constant in execution input: {value}")


def _strict_json_loads(raw: str) -> Any:
    return json.loads(
        raw,
        object_pairs_hook=_reject_duplicate_json_keys,
        parse_constant=_reject_non_finite_json_constant,
    )


PROTECTED_ROLES = {"SourceWorkload", "SourceDatabase", "EvidenceVault", "EvidenceBucket", "CleanroomValidatorAMI"}
REAPABLE_TYPES = {
    "cleanroom_validator_instance",
    "restored_ebs_volume",
    "validator_root_volume",
    "ephemeral_drill_snapshot",
}
IDEMPOTENT_NOT_FOUND_CODES = (
    "InvalidInstanceID.NotFound",
    "InvalidVolume.NotFound",
    "InvalidSnapshot.NotFound",
)

# Durable S3 Run Lease Registry states (v6.2-Hardening-RC3, zero extra AWS services)
LEASE_STATES = {
    "CREATED",
    "ACTIVE",
    "CLEANUP_IN_PROGRESS",
    "CLEANUP_VERIFIED",
    "TERMINAL_SUCCESS",
    "TERMINAL_FAILURE",
    "OWNERSHIP_UNKNOWN",
}
LEASE_SCHEMA_VERSION = "restoreproof.run_lease.v1"
REAPER_ELIGIBLE_LEASE_STATES = {"CLEANUP_VERIFIED", "TERMINAL_SUCCESS", "TERMINAL_FAILURE"}
TERMINAL_SFN_STATUSES = {"SUCCEEDED", "FAILED", "TIMED_OUT", "ABORTED"}


def _parse_utc_iso(value: Any) -> datetime | None:
    """Parse timezone-aware ISO-8601 UTC timestamp string; return None if missing/malformed/naive."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def discover_terminal_execution_arns(
    sfn_client: Any | None,
    run_leases: dict[str, dict[str, Any]],
    now_utc: datetime | None = None,
) -> set[str]:
    """Resolve terminal Step Functions executions for every expired, well-formed run lease.

    Reaper eligibility metadata is advisory only. Every candidate must satisfy both factors:
    lease_expires_utc <= now_utc AND DescribeExecution conclusively reports a terminal status.
    """
    if not sfn_client or not hasattr(sfn_client, "describe_execution"):
        raise ReaperOwnershipUncertaintyError(
            "Step Functions DescribeExecution is unavailable; refusing destructive orphan sweep."
        )
    now = now_utc or datetime.now(timezone.utc)
    terminal_arns: set[str] = set()
    for run_id, lease in run_leases.items():
        if not isinstance(lease, dict):
            raise ReaperOwnershipUncertaintyError(f"Malformed durable lease for run_id={run_id!r}")
        lstate = lease.get("state")
        if lstate not in LEASE_STATES:
            raise ReaperOwnershipUncertaintyError(
                f"Unsupported durable lease state for run_id={run_id!r}: {lstate!r}"
            )
        if lstate == "OWNERSHIP_UNKNOWN":
            continue
        expires_dt = _parse_utc_iso(lease.get("lease_expires_utc"))
        if expires_dt is None or expires_dt > now:
            continue
        exec_arn = lease.get("execution_arn")
        if not isinstance(exec_arn, str) or not exec_arn.strip():
            continue
        try:
            desc = sfn_client.describe_execution(executionArn=exec_arn.strip())
        except Exception as exc:  # noqa: BLE001
            _log_json(
                "expired_lease_sfn_verify_failed_fail_closed",
                run_id=run_id,
                execution_arn=exec_arn,
                error=str(exc),
            )
            raise ReaperOwnershipUncertaintyError(
                f"Unable to verify terminal Step Functions status for run_id={run_id!r}, "
                f"execution_arn={exec_arn!r}: {exc}; aborting destructive sweep."
            ) from exc
        status = str(desc.get("status") or "").upper()
        if status in TERMINAL_SFN_STATUSES:
            terminal_arns.add(exec_arn.strip())
    return terminal_arns


class ReaperOwnershipUncertaintyError(RuntimeError):
    """Raised when active execution or durable lease ownership cannot be verified completely."""


def build_run_lease_record(
    run_id: str,
    state: str,
    *,
    execution_arn: str = "",
    resource_ids: dict[str, Any] | None = None,
    lease_ttl_seconds: int = 3600,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Build a durable run ownership lease record for S3 `leases/<run_id>.json`."""
    if state not in LEASE_STATES:
        raise ValueError(f"Unsupported lease state {state!r}; expected one of {sorted(LEASE_STATES)}")
    now = now_utc or datetime.now(timezone.utc)
    expires = now + timedelta(seconds=lease_ttl_seconds)
    reaper_eligible = state in REAPER_ELIGIBLE_LEASE_STATES
    return {
        "schema_version": LEASE_SCHEMA_VERSION,
        "run_id": run_id,
        "state": state,
        "execution_arn": execution_arn,
        "resource_ids": resource_ids or {},
        "heartbeat_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lease_expires_utc": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reaper_eligible": reaper_eligible,
    }


def write_run_lease(
    s3_client: Any,
    bucket: str,
    lease_record: dict[str, Any],
    *,
    if_none_match: str | None = None,
) -> str:
    """Persist durable run lease record to `leases/<run_id>.json`."""
    key = f"leases/{lease_record['run_id']}.json"
    body = json.dumps(lease_record, sort_keys=True).encode("utf-8")
    kwargs: dict[str, Any] = {
        "Bucket": bucket,
        "Key": key,
        "Body": body,
        "ContentType": "application/json",
    }
    if if_none_match is not None:
        kwargs["IfNoneMatch"] = if_none_match
    s3_client.put_object(**kwargs)
    return key


def discover_run_leases(s3_client: Any | None, bucket: str | None) -> dict[str, dict[str, Any]]:
    """Load durable S3 run leases and bind every record to its exact object-key identity.

    A key/payload mismatch, duplicate run ID, unsupported schema, or unreadable record makes
    the affected run ownership unknown. It must never grant the reaper deletion authority.
    """
    if not s3_client or not bucket:
        raise ReaperOwnershipUncertaintyError(
            "Trusted LEASE_BUCKET or S3 client is missing; refusing destructive sweep without durable lease registry."
        )
    leases: dict[str, dict[str, Any]] = {}
    seen_run_ids: set[str] = set()
    ownership_unknown_ids: set[str] = set()

    def mark_ownership_unknown(run_id: str, reason: str) -> None:
        if not run_id:
            return
        ownership_unknown_ids.add(run_id)
        leases[run_id] = {
            "run_id": run_id,
            "schema_version": LEASE_SCHEMA_VERSION,
            "state": "OWNERSHIP_UNKNOWN",
            "reaper_eligible": False,
            "error": reason,
        }

    if hasattr(s3_client, "get_paginator"):
        pages = list(s3_client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="leases/"))
    else:
        page = s3_client.list_objects_v2(Bucket=bucket, Prefix="leases/")
        if page.get("IsTruncated"):
            raise ReaperOwnershipUncertaintyError(
                "Incomplete S3 ListObjectsV2 pagination on leases/; aborting destructive sweep."
            )
        pages = [page]

    for page in pages:
        for obj in page.get("Contents") or []:
            key = str(obj.get("Key", ""))
            if not key.endswith(".json"):
                continue
            fallback_run_id = key.rsplit("/", 1)[-1].removesuffix(".json")
            parsed: Any = None
            try:
                if not fallback_run_id or key != f"leases/{fallback_run_id}.json":
                    raise ValueError(f"Malformed run lease object key: {key!r}")

                resp = s3_client.get_object(Bucket=bucket, Key=key)
                raw = resp["Body"].read() if hasattr(resp["Body"], "read") else bytes(resp["Body"])
                parsed = _strict_json_loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise ValueError(f"Malformed lease record at {key}: expected a JSON object")
                if parsed.get("schema_version") != LEASE_SCHEMA_VERSION:
                    raise ValueError(
                        f"Unsupported lease schema at {key}: {parsed.get('schema_version')!r}; "
                        f"expected {LEASE_SCHEMA_VERSION!r}"
                    )

                rid = parsed.get("run_id")
                if not isinstance(rid, str) or not rid or rid != rid.strip():
                    raise ValueError(f"Malformed lease run_id at {key}: expected a non-empty canonical string")
                if rid != fallback_run_id:
                    reason = (
                        f"Lease identity mismatch: object key identifies run_id={fallback_run_id!r}, "
                        f"record identifies run_id={rid!r}"
                    )
                    _log_json("lease_key_payload_run_id_mismatch_fail_closed", key=key, run_id=rid)
                    mark_ownership_unknown(fallback_run_id, reason)
                    mark_ownership_unknown(rid, reason)
                    continue
                if parsed.get("state") not in LEASE_STATES:
                    raise ValueError(f"Malformed lease state at {key}: {parsed.get('state')!r}")

                # Once any record makes an ID ambiguous, a later duplicate/valid record
                # must not silently restore deletion authority for that ID.
                if rid in ownership_unknown_ids:
                    continue
                if rid in seen_run_ids:
                    reason = f"Duplicate durable lease records discovered for run_id={rid!r}"
                    _log_json("duplicate_run_lease_identity_fail_closed", key=key, run_id=rid)
                    mark_ownership_unknown(rid, reason)
                    continue

                seen_run_ids.add(rid)
                leases[rid] = parsed
            except Exception as exc:  # noqa: BLE001
                _log_json("lease_read_failed_fail_closed", key=key, error=str(exc))
                if "AccessDenied" in str(exc) or "Unauthorized" in str(exc):
                    raise PermissionError(f"Reaper lease registry read denied: {exc}") from exc

                mark_ownership_unknown(fallback_run_id, str(exc))
                # If a malformed record still exposes another run ID, protect that identity too.
                if isinstance(parsed, dict):
                    parsed_run_id = parsed.get("run_id")
                    if (
                        isinstance(parsed_run_id, str)
                        and parsed_run_id
                        and parsed_run_id == parsed_run_id.strip()
                        and parsed_run_id != fallback_run_id
                    ):
                        mark_ownership_unknown(parsed_run_id, str(exc))
    return leases


def _check_lease_protection(
    lease: dict[str, Any],
    now: datetime,
    verified_non_running_execution_arns: set[str] | None,
) -> tuple[bool, str]:
    """Require BOTH an expired durable lease and a terminal Step Functions execution."""
    lstate = lease.get("state", "OWNERSHIP_UNKNOWN")
    if lstate not in LEASE_STATES or lstate == "OWNERSHIP_UNKNOWN":
        return False, "durable_lease_ownership_unknown"

    expires_dt = _parse_utc_iso(lease.get("lease_expires_utc"))
    if expires_dt is None:
        return False, f"durable_lease_expiry_invalid_{str(lstate).lower()}"
    if expires_dt > now:
        return False, f"durable_lease_{str(lstate).lower()}"

    exec_arn = lease.get("execution_arn")
    if not isinstance(exec_arn, str) or not exec_arn.strip():
        return False, "expired_lease_missing_execution_arn"
    if verified_non_running_execution_arns is None or exec_arn.strip() not in verified_non_running_execution_arns:
        return False, f"expired_lease_unverified_sfn_{str(lstate).lower()}"

    return True, "eligible_orphan_expired_lease_terminal_sfn"


def is_reapable_candidate(
    candidate: dict[str, Any],
    stale_threshold_minutes: float = 120.0,
    active_run_ids: set[str] | None = None,
    run_leases: dict[str, dict[str, Any]] | None = None,
    *,
    require_lease: bool = True,
    now_utc: datetime | None = None,
    verified_non_running_execution_arns: set[str] | None = None,
) -> tuple[bool, str]:
    tags = candidate.get("tags") or {}
    rtype = candidate.get("resource_type", "")
    age_min = float(candidate.get("age_minutes", 0.0))
    run_id = tags.get("RunId")
    now = now_utc or datetime.now(timezone.utc)

    if tags.get("Project") != "RestoreProof":
        return False, "wrong_project_tag"
    if tags.get("OwnerLayer") != "RestoreProofWorkflow":
        return False, "not_workflow_owned"
    if tags.get("Role") in PROTECTED_ROLES:
        return False, "protected_role"
    if active_run_ids and run_id in active_run_ids:
        return False, "active_execution_lease"

    eligible_reason = "eligible_orphan"
    if require_lease:
        if run_leases is None or not run_id or run_id not in run_leases:
            return False, "missing_durable_lease_fail_closed"
        allowed, reason = _check_lease_protection(
            run_leases[run_id], now, verified_non_running_execution_arns
        )
        if not allowed:
            return False, reason
        eligible_reason = reason
    elif run_leases and run_id in run_leases:
        allowed, reason = _check_lease_protection(
            run_leases[run_id], now, verified_non_running_execution_arns
        )
        if not allowed:
            return False, reason
        eligible_reason = reason

    if rtype not in REAPABLE_TYPES:
        return False, "unsupported_resource_type"
    if age_min < stale_threshold_minutes:
        return False, "not_stale"
    return True, eligible_reason


def evaluate_candidates(
    candidates: list[dict[str, Any]],
    stale_threshold_minutes: float = 120.0,
    active_run_ids: set[str] | None = None,
    run_leases: dict[str, dict[str, Any]] | None = None,
    *,
    require_lease: bool = True,
    now_utc: datetime | None = None,
    verified_non_running_execution_arns: set[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    to_delete: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for item in candidates:
        eligible, reason = is_reapable_candidate(
            item,
            stale_threshold_minutes=stale_threshold_minutes,
            active_run_ids=active_run_ids,
            run_leases=run_leases,
            require_lease=require_lease,
            now_utc=now_utc,
            verified_non_running_execution_arns=verified_non_running_execution_arns,
        )
        entry = {**item, "reason": reason}
        if eligible:
            to_delete.append(entry)
        else:
            skipped.append(entry)
    return {"to_delete": to_delete, "skipped": skipped}


def _tags_dict(tags: list[dict[str, str]] | None) -> dict[str, str]:
    return {t["Key"]: t["Value"] for t in (tags or []) if "Key" in t and "Value" in t}


def discover_active_run_ids(sfn_client: Any | None, state_machine_arn: str | None) -> set[str]:
    """Discover every RUNNING execution and resolve its exact run_id from strict execution input.

    Missing SFN configuration, incomplete pagination, malformed/duplicate execution input, and
    DescribeExecution errors abort the sweep. Execution names are never guessed to be run IDs.
    """
    if not sfn_client or not state_machine_arn:
        raise ReaperOwnershipUncertaintyError(
            "STATE_MACHINE_ARN and a Step Functions client are required for active-execution protection."
        )
    if not hasattr(sfn_client, "describe_execution"):
        raise ReaperOwnershipUncertaintyError("Step Functions DescribeExecution is unavailable.")
    if hasattr(sfn_client, "get_paginator"):
        pages = list(
            sfn_client.get_paginator("list_executions").paginate(
                stateMachineArn=state_machine_arn, statusFilter="RUNNING"
            )
        )
    else:
        first_page = sfn_client.list_executions(stateMachineArn=state_machine_arn, statusFilter="RUNNING")
        if first_page.get("nextToken"):
            raise ReaperOwnershipUncertaintyError(
                "Incomplete Step Functions ListExecutions pagination (nextToken present without paginator); "
                "aborting destructive sweep."
            )
        pages = [first_page]

    active: set[str] = set()
    for page in pages:
        for execution in page.get("executions", []):
            exec_arn = execution.get("executionArn")
            if not isinstance(exec_arn, str) or not exec_arn.strip():
                raise ReaperOwnershipUncertaintyError(
                    f"RUNNING Step Functions execution has no executionArn: {execution!r}"
                )
            try:
                desc = sfn_client.describe_execution(executionArn=exec_arn.strip())
                raw_input = desc.get("input")
                if not isinstance(raw_input, str) or not raw_input.strip():
                    raise ValueError("DescribeExecution returned empty or non-string execution input")
                parsed = _strict_json_loads(raw_input)
                if not isinstance(parsed, dict) or not isinstance(parsed.get("run_id"), str) or not parsed["run_id"].strip():
                    raise ValueError("Execution input does not contain a non-empty string run_id")
                active.add(parsed["run_id"].strip())
            except Exception as exc:  # noqa: BLE001
                _log_json("describe_execution_error", execution_arn=exec_arn, error=str(exc))
                raise ReaperOwnershipUncertaintyError(
                    f"Unable to resolve exact run_id for RUNNING execution {exec_arn!r}: {exc}; "
                    "aborting destructive sweep."
                ) from exc
    return active


def discover_live_candidates(ec2_client: Any, now_utc: datetime | None = None) -> list[dict[str, Any]]:
    now = now_utc or datetime.now(timezone.utc)
    tag_filters = [
        {"Name": "tag:Project", "Values": ["RestoreProof"]},
        {"Name": "tag:OwnerLayer", "Values": ["RestoreProofWorkflow"]},
    ]
    candidates: list[dict[str, Any]] = []

    def _paginate(op_name: str, **kwargs: Any) -> list[dict[str, Any]]:
        if hasattr(ec2_client, "get_paginator"):
            return list(ec2_client.get_paginator(op_name).paginate(**kwargs))
        return [getattr(ec2_client, op_name)(**kwargs)]

    for page in _paginate(
        "describe_instances",
        Filters=[
            *tag_filters,
            {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]},
        ],
    ):
        for res in page.get("Reservations", []):
            for inst in res.get("Instances", []):
                age_min = (now - inst["LaunchTime"]).total_seconds() / 60.0
                candidates.append(
                    {
                        "id": inst["InstanceId"],
                        "resource_type": "cleanroom_validator_instance",
                        "tags": _tags_dict(inst.get("Tags")),
                        "age_minutes": age_min,
                    }
                )

    for page in _paginate("describe_volumes", Filters=tag_filters):
        for vol in page.get("Volumes", []):
            if vol.get("State") in {"deleting", "deleted"}:
                continue
            tags = _tags_dict(vol.get("Tags"))
            rtype = "validator_root_volume" if tags.get("Role") == "CleanroomValidatorRoot" else "restored_ebs_volume"
            age_min = (now - vol["CreateTime"]).total_seconds() / 60.0
            candidates.append(
                {
                    "id": vol["VolumeId"],
                    "resource_type": rtype,
                    "tags": tags,
                    "age_minutes": age_min,
                }
            )

    for page in _paginate("describe_snapshots", OwnerIds=["self"], Filters=tag_filters):
        for snap in page.get("Snapshots", []):
            if snap.get("State") == "pending":
                continue
            age_min = (now - snap["StartTime"]).total_seconds() / 60.0
            candidates.append(
                {
                    "id": snap["SnapshotId"],
                    "resource_type": "ephemeral_drill_snapshot",
                    "tags": _tags_dict(snap.get("Tags")),
                    "age_minutes": age_min,
                }
            )

    return candidates


def _is_not_found_error(exc: Exception) -> bool:
    code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
    msg = str(exc)
    return any(nf in code or nf in msg for nf in IDEMPOTENT_NOT_FOUND_CODES)


def execute_reap_plan(ec2_client: Any, plan: dict[str, list[dict[str, Any]]], dry_run: bool = False) -> dict[str, Any]:
    reaped: list[str] = []
    already_gone: list[str] = []
    errors: list[str] = []
    for item in plan["to_delete"]:
        rid = item["id"]
        rtype = item["resource_type"]
        if dry_run:
            reaped.append(f"dry_run:{rtype}:{rid}")
            continue
        try:
            if rtype == "cleanroom_validator_instance":
                ec2_client.terminate_instances(InstanceIds=[rid])
            elif rtype in {"restored_ebs_volume", "validator_root_volume"}:
                try:
                    ec2_client.detach_volume(VolumeId=rid, Force=True)
                except Exception:  # noqa: BLE001
                    pass
                ec2_client.delete_volume(VolumeId=rid)
            elif rtype == "ephemeral_drill_snapshot":
                ec2_client.delete_snapshot(SnapshotId=rid)
            reaped.append(rid)
        except Exception as exc:  # noqa: BLE001
            if _is_not_found_error(exc):
                already_gone.append(rid)
            else:
                errors.append(f"{rtype}:{rid}:{exc}")
    return {"reaped": reaped, "already_gone": already_gone, "errors": errors}


def lambda_handler(
    event: dict[str, Any],
    _context: Any,
    ec2_client: Any | None = None,
    sfn_client: Any | None = None,
    s3_client: Any | None = None,
) -> dict[str, Any]:
    # RP6-16 / RC2-01: Reject caller-nominated candidate injection and caller-supplied lease_bucket overrides
    if "candidates" in (event or {}):
        raise ValueError("Caller-nominated 'candidates' payload is rejected; orphan reaper only operates on live AWS discovery.")
    if "lease_bucket" in (event or {}):
        raise ValueError("Caller-supplied 'lease_bucket' override is rejected; orphan reaper only trusts configured LEASE_BUCKET env var.")

    stale_min = float((event or {}).get("stale_threshold_minutes", os.environ.get("STALE_AGE_MINUTES", "120")))
    dry_run = bool((event or {}).get("dry_run", False))
    active_run_ids = set((event or {}).get("active_run_ids") or [])

    # Trusted configured lease bucket ONLY (RC2-01)
    lease_bucket = (os.environ.get("LEASE_BUCKET") or "").strip()
    if not lease_bucket:
        _log_json("reaper_lease_bucket_missing_fail_closed")
        return {
            "cleanup_status": "UNKNOWN",
            "status": "FAILED",
            "reason": "LEASE_BUCKET_NOT_CONFIGURED",
            "error": "LEASE_BUCKET environment variable is not configured; aborting destructive sweep.",
            "reaped": [],
            "already_gone": [],
            "errors": ["LEASE_BUCKET environment variable is not configured"],
            "to_delete_count": 0,
            "skipped_count": 0,
        }

    region = os.environ.get("AWS_REGION", os.environ.get("AWS_REGION_NAME", "ap-south-1"))
    if ec2_client is None:
        import boto3  # noqa: PLC0415

        ec2_client = boto3.client("ec2", region_name=region)
    sfn_arn = (os.environ.get("STATE_MACHINE_ARN") or "").strip()
    if not sfn_arn:
        message = "STATE_MACHINE_ARN is not configured; refusing orphan reaping without active-execution and terminal-status protection."
        _log_json("reaper_state_machine_arn_missing_fail_closed")
        return {
            "cleanup_status": "UNKNOWN",
            "status": "FAILED",
            "reason": "STATE_MACHINE_ARN_NOT_CONFIGURED",
            "error": message,
            "reaped": [],
            "already_gone": [],
            "errors": [message],
            "to_delete_count": 0,
            "skipped_count": 0,
        }
    if sfn_client is None:
        import boto3  # noqa: PLC0415

        sfn_client = boto3.client("stepfunctions", region_name=region)
    if s3_client is None:
        import boto3  # noqa: PLC0415

        s3_client = boto3.client("s3", region_name=region)

    now_utc = datetime.now(timezone.utc)
    try:
        active_run_ids |= discover_active_run_ids(sfn_client, sfn_arn)
        run_leases = discover_run_leases(s3_client, lease_bucket)
        terminal_exec_arns = discover_terminal_execution_arns(sfn_client, run_leases, now_utc=now_utc)
        candidates = discover_live_candidates(ec2_client, now_utc=now_utc)
    except ReaperOwnershipUncertaintyError as exc:
        _log_json("reaper_ownership_uncertainty_abort", error=str(exc))
        return {
            "cleanup_status": "UNKNOWN",
            "status": "FAILED",
            "reason": "OWNERSHIP_UNCERTAINTY_ABORT",
            "error": str(exc),
            "reaped": [],
            "already_gone": [],
            "errors": [str(exc)],
            "to_delete_count": 0,
            "skipped_count": 0,
        }
    except Exception as exc:  # noqa: BLE001
        if "AccessDenied" in str(exc) or "Unauthorized" in str(exc) or isinstance(exc, PermissionError):
            _log_json("reaper_inventory_access_denied", error=str(exc))
            return {
                "cleanup_status": "UNKNOWN",
                "status": "FAILED",
                "reason": "API_INVENTORY_ACCESS_DENIED",
                "error": str(exc),
                "reaped": [],
                "already_gone": [],
                "errors": [str(exc)],
                "to_delete_count": 0,
                "skipped_count": 0,
            }
        raise

    plan = evaluate_candidates(
        candidates,
        stale_threshold_minutes=stale_min,
        active_run_ids=active_run_ids,
        run_leases=run_leases,
        require_lease=True,
        now_utc=now_utc,
        verified_non_running_execution_arns=terminal_exec_arns,
    )
    execution = execute_reap_plan(ec2_client, plan, dry_run=dry_run)

    return {
        "evaluated": len(candidates),
        "active_run_ids_protected": sorted(active_run_ids),
        "durable_leases_checked": len(run_leases),
        "to_delete_count": len(plan["to_delete"]),
        "skipped_count": len(plan["skipped"]),
        "reaped": execution["reaped"],
        "already_gone": execution["already_gone"],
        "errors": execution["errors"],
    }
