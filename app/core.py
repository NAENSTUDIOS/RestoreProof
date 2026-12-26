from __future__ import annotations

import hashlib
import json
import re
from typing import Iterable

_HEX = re.compile(r"^[0-9a-fA-F]+$")


def canonical_json(value: object) -> str:
    """Version 1 canonical JSON: UTF-8, sorted keys, compact separators."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(value: str | bytes) -> str:
    data = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(data).hexdigest()


def make_payload(run_id: str, sequence: int, seed: str) -> dict[str, object]:
    source = f"restoreproof:v1:{seed}:{run_id}:{sequence}".encode("utf-8")
    return {
        "schema_version": 1,
        "run_id": run_id,
        "sequence": sequence,
        "value": hashlib.sha256(source).hexdigest(),
    }


def payload_digest(payload: object) -> str:
    return sha256_hex(canonical_json(payload))


def chain_digest(records: Iterable[tuple[int, str]]) -> str:
    """Return a deterministic hash-chain root over ordered (sequence, row hash)."""
    current = "0" * 64
    for sequence, digest in records:
        current = sha256_hex(f"{current}:{sequence}:{digest}")
    return current


def normalize_ebs_volume_id(volume_id: str) -> str:
    """Normalize vol-abc... and Nitro serial volabc... to volabc...."""
    value = volume_id.strip().lower()
    if value.startswith("vol-"):
        value = "vol" + value[4:]
    if not value.startswith("vol") or len(value) <= 3 or not _HEX.fullmatch(value[3:]):
        raise ValueError(f"Invalid EBS volume identifier/serial: {volume_id!r}")
    return value


def resolve_nvme_device(expected_volume_id: str, devices: Iterable[tuple[str, str]]) -> str:
    """Resolve one device by lsblk NAME,SERIAL pairs; fail closed on ambiguity."""
    expected = normalize_ebs_volume_id(expected_volume_id)
    matches: list[str] = []
    for name, serial in devices:
        try:
            normalized = normalize_ebs_volume_id(serial)
        except ValueError:
            continue
        if normalized == expected:
            matches.append(name if name.startswith("/dev/") else f"/dev/{name}")
    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one device for {expected_volume_id}; found {len(matches)}"
        )
    return matches[0]


def validate_mount_contract(
    *,
    pgdata: str,
    pgwal: str,
    pg_wal_symlink_target: str,
    data_uid: int,
    data_gid: int,
    wal_uid: int,
    wal_gid: int,
    expected_uid: int,
    expected_gid: int,
    data_mode: int,
    wal_mode: int,
) -> None:
    """Fail-closed validation of the child-directory and ownership contract."""
    if pgdata != "/pgdata-volume/cluster":
        raise ValueError("PGDATA mount path violates the RestoreProof contract")
    if pgwal != "/pgwal-volume/wal":
        raise ValueError("PGWAL mount path violates the RestoreProof contract")
    if pg_wal_symlink_target != pgwal:
        raise ValueError("PGDATA/pg_wal symlink does not resolve to the expected PGWAL path")
    if (data_uid, data_gid) != (expected_uid, expected_gid):
        raise ValueError("PGDATA ownership does not match the pinned image runtime user")
    if (wal_uid, wal_gid) != (expected_uid, expected_gid):
        raise ValueError("PGWAL ownership does not match the pinned image runtime user")
    if data_mode != 0o700 or wal_mode != 0o700:
        raise ValueError("PGDATA and PGWAL child directories must both have mode 0700")
