#!/usr/bin/env python3
"""Offline cryptographic & semantic evidence verifier for RestoreProof (v6.1-RC1).

Exit codes:
  0 - VERIFIED_PASS or VERIFIED_HONEST_FAIL (hash valid & verdict matches checks)
  2 - FORGED_VERDICT (declared verdict contradicts embedded check evidence)
  3 - HASH_MISMATCH or CHAIN_BROKEN (tampering, cycle, fork, duplicate run_id, or bool seq detected)
  4 - SCHEMA_OR_PARSE_ERROR (duplicate keys, NaN/Infinity, invalid schema)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator
from typing import Any

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
GENESIS_HASH = "0" * 64
CLEAN_STATUSES = {"CLEAN", "CLEANUP_COMPLETE", "CLEANUP_SUCCESS", "VERIFIED_ZERO_ORPHANS", "VERIFIED_CLEAN"}


class EvidenceFormatError(ValueError):
    """Raised on malformed JSON, duplicate keys, NaN/Infinity, or schema drift."""


@lru_cache(maxsize=1)
def _stage2_schema_validator() -> Draft202012Validator:
    """Load and validate the normative Stage 2 JSON Schema once per process."""
    schema_path = Path(__file__).resolve().parents[1] / "schemas" / "evidence.v1.schema.json"
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
    except Exception as exc:  # noqa: BLE001
        raise EvidenceFormatError(f"Unable to load valid Stage 2 evidence schema at {schema_path}: {exc}") from exc
    return Draft202012Validator(schema)


def validate_stage2_manifest(data: dict[str, Any]) -> None:
    """Enforce the complete Draft 2020-12 Stage 2 contract before semantic/hash checks."""
    errors = sorted(_stage2_schema_validator().iter_errors(data), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    if errors:
        first = errors[0]
        location = "$" + "".join(
            f"[{part}]" if isinstance(part, int) else f".{part}" for part in first.absolute_path
        )
        raise EvidenceFormatError(f"Stage 2 schema validation failed at {location}: {first.message}")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise EvidenceFormatError(f"Duplicate JSON key detected: {k!r}")
        obj[k] = v
    return obj


def _reject_non_finite(token: str) -> Any:
    raise EvidenceFormatError(f"Non-RFC8785 numeric constant rejected: {token!r}")


def parse_strict_json(raw_text: str) -> dict[str, Any]:
    try:
        data = json.loads(
            raw_text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except EvidenceFormatError:
        raise
    except Exception as exc:
        raise EvidenceFormatError(f"Invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise EvidenceFormatError("Top-level JSON value must be an object.")
    return data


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
    """Serialize the JSON value using sorted UTF-16 keys and ECMAScript number spelling."""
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


def canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    """Deterministic canonical JSON serialization (sorted keys, compact separators, UTF-8)."""
    return _canonical_json_text(payload).encode("utf-8")


def compute_evidence_sha256(
    data: dict[str, Any],
    *,
    exclude_keys: tuple[str, ...] = ("evidence_sha256", "manifest_sha256", "signature"),
) -> str:
    stripped = {k: v for k, v in data.items() if k not in exclude_keys}
    return hashlib.sha256(canonical_json_bytes(stripped)).hexdigest()


def _is_strict_int(value: Any) -> bool:
    return type(value) is int


def evaluate_v1_manifest(data: dict[str, Any]) -> tuple[str, list[str]]:
    """Recompute expected verdict for `restoreproof.evidence.v1` schema."""
    reasons: list[str] = []
    checks = data.get("checks")
    if not isinstance(checks, dict):
        raise EvidenceFormatError("Missing or non-object 'checks' field.")

    if checks.get("pg_is_in_recovery_final") is not False:
        reasons.append("pg_is_in_recovery_final must be false")
    if checks.get("cluster_state_post_shutdown") != "shut down":
        reasons.append("cluster_state_post_shutdown must be 'shut down'")
    cs_ver = checks.get("data_page_checksum_version")
    if not _is_strict_int(cs_ver) or cs_ver != 1:
        reasons.append("data_page_checksum_version must be 1")
    cs_exit = checks.get("pg_checksums_exit_code")
    cs_bad = checks.get("pg_checksums_bad_checksums")
    if not _is_strict_int(cs_exit) or cs_exit != 0 or not _is_strict_int(cs_bad) or cs_bad != 0:
        reasons.append("pg_checksums reported non-zero exit or bad checksums")
    am_bt = checks.get("amcheck_bt_errors")
    am_heap = checks.get("amcheck_heapam_rows")
    if not _is_strict_int(am_bt) or am_bt != 0 or not _is_strict_int(am_heap) or am_heap != 0:
        reasons.append("amcheck reported logical B-Tree or heap corruption")

    exp_wm = checks.get("watermark_expected_seq")
    rec_wm = checks.get("watermark_recovered_seq")
    if not _is_strict_int(exp_wm) or not _is_strict_int(rec_wm) or rec_wm < exp_wm:
        reasons.append(f"watermark regression ({rec_wm} < {exp_wm})")

    if "payload_hashes_verified" in checks and checks.get("payload_hashes_verified") is not True:
        reasons.append("payload_hashes_verified must be true")
    if "payload_hash_mismatch_count" in checks:
        mm = checks.get("payload_hash_mismatch_count")
        if not _is_strict_int(mm) or mm != 0:
            reasons.append(f"payload_hash_mismatch_count must be 0, got {mm}")
    if "contiguous_rows_verified" in checks and checks.get("contiguous_rows_verified") is not True:
        reasons.append("contiguous_rows_verified must be true")
    if "diagnostic_log_s3_verified" in checks and checks.get("diagnostic_log_s3_verified") is not True:
        reasons.append("diagnostic_log_s3_verified must be true")

    expected_layers = {
        "semantic": "PASSED" if (
            rec_wm >= exp_wm
            and checks.get("contiguous_rows_verified") is True
            and checks.get("payload_hashes_verified") is True
            and checks.get("payload_hash_mismatch_count") == 0
        ) else "FAILED",
        "structural_pg_amcheck": "PASSED" if (
            checks.get("amcheck_status") == "PASS"
            and am_bt == 0 and am_heap == 0
        ) else "FAILED",
        "physical_pg_checksums": "PASSED" if (
            checks.get("pg_checksums_exit_code") == 0
            and checks.get("pg_checksums_bad_checksums") == 0
        ) else "FAILED",
    }
    if data.get("integrity_layers") != expected_layers:
        reasons.append("integrity_layers does not match the embedded semantic, pg_amcheck, and pg_checksums results")
    if data.get("drill_status") != data.get("verdict"):
        reasons.append("drill_status must match the computed evidence verdict")
    if data.get("cleanup_status") != "VERIFIED_ZERO_ORPHANS":
        reasons.append(f"cleanup_status is not verified clean: {data.get('cleanup_status')!r}")
    if data.get("not_a_live_run") is True and data.get("aws_origin_established") is True:
        reasons.append("synthetic/not_a_live_run evidence cannot claim established AWS origin")

    orphans = checks.get("orphan_aws_resources")
    if not isinstance(orphans, list) or len(orphans) > 0:
        reasons.append(f"orphan AWS resources present: {orphans}")

    expected_verdict = "PASS" if not reasons else "FAIL"
    return expected_verdict, reasons


def evaluate_legacy_manifest(data: dict[str, Any]) -> tuple[str, list[str]]:
    """Recompute expected verdict for `restoreproof-evidence/1.0` schema."""
    reasons: list[str] = []
    exp_wm = data.get("expected_watermark")
    rec_wm = data.get("recovered_watermark")
    if not _is_strict_int(exp_wm) or not _is_strict_int(rec_wm) or rec_wm < exp_wm:
        reasons.append(f"watermark regression ({rec_wm} < {exp_wm})")

    cs = str(data.get("checksum_status", "")).upper()
    if cs != "PASS":
        reasons.append(f"checksum_status is {cs or 'missing'}")

    cleanup = str(data.get("cleanup_status", "")).upper()
    if not isinstance(cleanup, str) or cleanup not in CLEAN_STATUSES:
        reasons.append(f"cleanup_status is {cleanup}")

    expected_verdict = "PASS" if not reasons else "FAIL"
    return expected_verdict, reasons


def verify_manifest_dict(data: dict[str, Any]) -> dict[str, Any]:
    schema = str(data.get("schema_version", ""))
    if schema == "restoreproof.evidence.v1":
        validate_stage2_manifest(data)
        if data.get("manifest_sha256") != data.get("evidence_sha256"):
            raise EvidenceFormatError("manifest_sha256 must equal evidence_sha256 for Stage 2 v1 manifests.")
        hash_field = "evidence_sha256"
        expected_verdict, failure_reasons = evaluate_v1_manifest(data)
    elif schema.startswith("restoreproof-evidence/"):
        hash_field = "manifest_sha256"
        expected_verdict, failure_reasons = evaluate_legacy_manifest(data)
    else:
        raise EvidenceFormatError(f"Unsupported schema_version: {schema!r}")

    declared_hash = data.get(hash_field)
    if not isinstance(declared_hash, str) or not HEX64_RE.match(declared_hash):
        raise EvidenceFormatError(f"Missing or invalid 64-hex {hash_field}.")

    computed_hash = compute_evidence_sha256(data)
    if computed_hash != declared_hash:
        return {
            "status": "HASH_MISMATCH",
            "exit_code": 3,
            "schema_version": schema,
            "declared_hash": declared_hash,
            "computed_hash": computed_hash,
            "declared_verdict": data.get("verdict"),
            "expected_verdict": expected_verdict,
            "reasons": ["Canonical SHA-256 digest mismatch (tampering detected)"] + failure_reasons,
        }

    declared_verdict = str(data.get("verdict", "")).upper()
    normalized_declared = "PASS" if declared_verdict == "PASS" else "FAIL"
    if normalized_declared != expected_verdict:
        return {
            "status": "FORGED_VERDICT",
            "exit_code": 2,
            "schema_version": schema,
            "declared_hash": declared_hash,
            "computed_hash": computed_hash,
            "declared_verdict": declared_verdict,
            "expected_verdict": expected_verdict,
            "reasons": [f"Declared verdict '{declared_verdict}' contradicts computed '{expected_verdict}'"]
            + failure_reasons,
        }

    status = "VERIFIED_PASS" if expected_verdict == "PASS" else "VERIFIED_HONEST_FAIL"
    return {
        "status": status,
        "exit_code": 0,
        "schema_version": schema,
        "execution_mode": data.get("execution_mode", "unspecified"),
        "declared_hash": declared_hash,
        "computed_hash": computed_hash,
        "declared_verdict": declared_verdict,
        "expected_verdict": expected_verdict,
        "reasons": failure_reasons,
    }


def validate_v1_linear_chain(manifests: list[dict[str, Any]]) -> dict[str, Any]:
    """Normative linear hash-chain validator (shared semantics with web/index.html, RP6-13).

    Rejects:
    - Non-strict-int sequence_no (including bool True/False) or sequence_no < 1
    - Duplicate sequence_no, duplicate run_id, or duplicate evidence_sha256
    - Cycles, forks (two nodes referencing same prev_evidence_sha256), or disconnected islands
    - Missing or multiple genesis roots (prev_evidence_sha256 == '0'*64)
    """
    errors: list[str] = []
    if len(manifests) < 2:
        return {"intact": True, "linked": 0, "total": len(manifests), "errors": []}

    seen_run_ids: set[str] = set()
    seen_hashes: set[str] = set()
    seen_seqs: set[int] = set()
    parent_usage: dict[str, str] = {}
    nodes: list[tuple[int, str, str, str]] = []

    for idx, data in enumerate(manifests):
        run_id = data.get("run_id")
        seq = data.get("sequence_no")
        ev_hash = data.get("evidence_sha256")
        prev_hash = data.get("prev_evidence_sha256")
        label = str(run_id or f"index-{idx}")

        if not isinstance(run_id, str) or not run_id.strip():
            errors.append(f"{label}: missing or invalid run_id")
        elif run_id in seen_run_ids:
            errors.append(f"Duplicate run_id detected in chain: {run_id!r}")
        else:
            seen_run_ids.add(run_id)

        if not _is_strict_int(seq) or seq < 1:
            errors.append(f"{label}: sequence_no must be strict positive int (not bool), got {seq!r}")
        elif seq in seen_seqs:
            errors.append(f"Duplicate sequence_no detected in chain: {seq}")
        else:
            seen_seqs.add(seq)

        if not isinstance(ev_hash, str) or not HEX64_RE.match(ev_hash):
            errors.append(f"{label}: missing or invalid evidence_sha256")
        elif ev_hash in seen_hashes:
            errors.append(f"Duplicate evidence_sha256 detected in chain: {ev_hash[:12]}..")
        else:
            seen_hashes.add(ev_hash)

        if not isinstance(prev_hash, str) or not HEX64_RE.match(prev_hash):
            errors.append(f"{label}: missing or invalid prev_evidence_sha256")
        else:
            if prev_hash == ev_hash:
                errors.append(f"Self-cycle detected at {label}: prev_evidence_sha256 equals evidence_sha256")
            if prev_hash in parent_usage:
                errors.append(
                    f"Fork detected: {label} and {parent_usage[prev_hash]} both reference parent {prev_hash[:12]}.."
                )
            else:
                parent_usage[prev_hash] = label

        if _is_strict_int(seq) and isinstance(ev_hash, str) and isinstance(prev_hash, str):
            nodes.append((seq, label, ev_hash, prev_hash))

    if errors:
        return {"intact": False, "linked": 0, "total": len(manifests), "errors": errors}

    # Sort by strictly increasing sequence_no and verify unbroken linear chain from genesis
    nodes.sort(key=lambda item: item[0])
    expected_prev = GENESIS_HASH
    expected_seq = 0
    linked = 0
    visited_hashes: set[str] = set()

    for pos, (seq, label, ev_hash, prev_hash) in enumerate(nodes):
        if seq <= expected_seq:
            errors.append(f"{label}: sequence_no {seq} is not strictly greater than {expected_seq}")
        if pos == 0 and prev_hash != GENESIS_HASH:
            errors.append(f"{label}: genesis manifest must reference {GENESIS_HASH[:12]}.., got {prev_hash[:12]}..")
        elif pos > 0 and prev_hash != expected_prev:
            errors.append(
                f"{label}: broken chain link (expected prev={expected_prev[:12]}.., got {prev_hash[:12]}..)"
            )
        if ev_hash in visited_hashes:
            errors.append(f"Cycle detected at {label}")
        visited_hashes.add(ev_hash)
        if pos > 0 and prev_hash == expected_prev:
            linked += 1
        expected_prev = ev_hash
        expected_seq = seq

    return {
        "intact": len(errors) == 0 and linked == len(manifests) - 1,
        "linked": linked,
        "total": len(manifests),
        "errors": errors,
    }


def verify_chain(paths: list[Path]) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    v1_manifests: list[dict[str, Any]] = []
    v1_indices: list[int] = []
    worst_exit = 0

    for idx, path in enumerate(paths):
        raw = path.read_text(encoding="utf-8")
        data = parse_strict_json(raw)
        res = verify_manifest_dict(data)
        res["file"] = path.name
        if res["exit_code"] != 0:
            worst_exit = max(worst_exit, res["exit_code"])
        if data.get("schema_version") == "restoreproof.evidence.v1":
            v1_manifests.append(data)
            v1_indices.append(idx)
        results.append(res)

    chain_report: dict[str, Any] | None = None
    if len(v1_manifests) > 1:
        chain_report = validate_v1_linear_chain(v1_manifests)
        if not chain_report["intact"]:
            worst_exit = max(worst_exit, 3)
            for idx in v1_indices:
                if results[idx]["exit_code"] == 0:
                    results[idx]["status"] = "CHAIN_BROKEN"
                    results[idx]["exit_code"] = 3
                results[idx]["reasons"].extend(chain_report["errors"])

    out: dict[str, Any] = {"exit_code": worst_exit, "files_checked": len(results), "results": results}
    if chain_report is not None:
        out["chain"] = chain_report
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify RestoreProof JSON evidence manifests offline (tamper & forged-verdict detection)."
    )
    parser.add_argument("files", nargs="+", type=Path, help="One or more evidence JSON files (ordered if chained).")
    args = parser.parse_args(argv)

    try:
        report = verify_chain(args.files)
    except (EvidenceFormatError, OSError) as exc:
        print(json.dumps({"status": "SCHEMA_OR_PARSE_ERROR", "exit_code": 4, "error": str(exc)}, indent=2))
        return 4

    print(json.dumps(report, indent=2))
    return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
