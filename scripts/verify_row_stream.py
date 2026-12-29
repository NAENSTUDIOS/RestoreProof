#!/usr/bin/env python3
"""Standalone PostgreSQL recovered row-stream verifier for RestoreProof (RP-RC3-001).

Reads tab-delimited `sequence\\tpayload_json\\tpayload_sha256` rows from an explicit --input file
or stdin (never colliding with a shell heredoc), enforces strict JSON parsing, verifies 1..N
sequence contiguity, and independently recomputes canonical SHA-256 for every recovered row.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Iterable


def _strict_loads(raw: str) -> Any:
    def _reject_dups(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"Duplicate JSON key: {k!r}")
            out[k] = v
        return out

    def _reject_const(tok: str) -> Any:
        raise ValueError(f"Non-finite JSON constant: {tok!r}")

    return json.loads(raw, object_pairs_hook=_reject_dups, parse_constant=_reject_const)


def verify_row_lines(lines: Iterable[str], expected_watermark: int) -> dict[str, Any]:
    row_count = 0
    min_seq: int | None = None
    max_seq = 0
    contiguous_ok = True
    prev_seq = 0
    mismatch_count = 0
    verified_count = 0
    parse_error_count = 0

    for raw_line in lines:
        line = raw_line.rstrip("\r\n")
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            parse_error_count += 1
            mismatch_count += 1
            contiguous_ok = False
            continue
        try:
            seq = int(parts[0])
            payload_obj = _strict_loads(parts[1])
        except Exception:  # noqa: BLE001
            parse_error_count += 1
            mismatch_count += 1
            contiguous_ok = False
            continue

        stored_sha = parts[2].strip().lower()
        canonical = json.dumps(
            payload_obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode("utf-8")
        recomputed = hashlib.sha256(canonical).hexdigest()

        row_count += 1
        if min_seq is None:
            min_seq = seq
        if seq != prev_seq + 1:
            contiguous_ok = False
        prev_seq = seq
        if seq > max_seq:
            max_seq = seq

        if recomputed == stored_sha:
            verified_count += 1
        else:
            mismatch_count += 1

    if row_count == 0:
        contiguous_ok = (expected_watermark == 0 and parse_error_count == 0)
    elif min_seq != 1 or row_count != max_seq or max_seq < expected_watermark:
        contiguous_ok = False

    payload_hashes_verified = (
        parse_error_count == 0
        and mismatch_count == 0
        and verified_count == row_count
        and (row_count > 0 or expected_watermark == 0)
    )
    return {
        "recovered_row_count": row_count,
        "recovered_watermark": max_seq,
        "min_sequence": min_seq,
        "contiguous_rows_verified": contiguous_ok,
        "payload_hashes_verified": payload_hashes_verified,
        "payload_hash_mismatch_count": mismatch_count,
        "parse_error_count": parse_error_count,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify tab-delimited recovered PostgreSQL rows and payload SHA-256 digests.")
    parser.add_argument("expected_watermark", type=int, help="Minimum expected contiguous watermark sequence.")
    parser.add_argument("--input", dest="input_path", default=None, help="Path to tab-delimited row file (defaults to stdin).")
    args = parser.parse_args(argv)

    if args.expected_watermark < 0:
        parser.error("expected_watermark must be a non-negative integer")

    try:
        if args.input_path:
            with Path(args.input_path).open("r", encoding="utf-8") as fh:
                summary = verify_row_lines(fh, args.expected_watermark)
        else:
            summary = verify_row_lines(sys.stdin, args.expected_watermark)
    except (OSError, UnicodeError) as exc:
        print(f"ERROR: unable to read row stream: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary, sort_keys=True))
    # A machine-readable summary is always emitted, but an invalid sequence or
    # any malformed/mismatched row must never be represented by exit status 0.
    if summary["contiguous_rows_verified"] is not True or summary["payload_hashes_verified"] is not True:
        print("ERROR: row-stream verification failed; see summary for details", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
