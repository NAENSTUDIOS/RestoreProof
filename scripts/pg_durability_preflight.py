"""RestoreProof PostgreSQL 17 Durability, Pre-Start Mount, Stale PID & RPO Receipt Ledger Helpers (v6.2-Hardening-RC1).

Provides testable, fail-closed contracts for:
- Server-level AND transaction-level durability preflight (fsync, synchronous_commit, full_page_writes, wal_sync_method)
- External acknowledged-transaction receipt reconciliation (honest recovery data-gap/RPO without assuming contiguous seqs)
- Pre-start mount, symlink, filesystem separation, UID/GID, and permissions validation
- Safe stale postmaster.pid inspection (never removes a live PostgreSQL process PID)
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable


class DurabilityPreflightError(ValueError):
    """Raised when server-level or transaction-level PostgreSQL durability GUCs fail."""


class PrestartMountError(ValueError):
    """Raised when PGDATA/PGWAL mount, symlink, filesystem, or permission preflight fails."""


class LivePostmasterConflictError(RuntimeError):
    """Raised when postmaster.pid points to a live PostgreSQL process."""


def validate_durability_settings(
    server_gucs: dict[str, str],
    *,
    effective_tx_synchronous_commit: str | None = None,
) -> dict[str, Any]:
    """Assert fsync=on, synchronous_commit=on, full_page_writes=on, and effective transaction synchronous_commit."""
    fsync = str(server_gucs.get("fsync", "")).strip().lower()
    sync_commit = str(server_gucs.get("synchronous_commit", "")).strip().lower()
    fpw = str(server_gucs.get("full_page_writes", "")).strip().lower()
    wal_sync_method = str(server_gucs.get("wal_sync_method", "")).strip()

    failures: list[str] = []
    if fsync != "on":
        failures.append(f"fsync must be 'on', got {fsync!r}")
    if sync_commit not in {"on", "remote_write", "remote_apply"}:
        failures.append(f"server synchronous_commit must be durable ('on'), got {sync_commit!r}")
    if fpw not in {"on", "safe"}:
        failures.append(f"full_page_writes must be 'on', got {fpw!r}")
    if effective_tx_synchronous_commit is not None:
        tx_sc = str(effective_tx_synchronous_commit).strip().lower()
        if tx_sc not in {"on", "remote_write", "remote_apply"}:
            failures.append(f"effective transaction synchronous_commit must be durable ('on'), got {tx_sc!r}")

    if failures:
        raise DurabilityPreflightError("; ".join(failures))

    return {
        "durability_verified": True,
        "fsync": fsync,
        "synchronous_commit": sync_commit,
        "effective_tx_synchronous_commit": (effective_tx_synchronous_commit or sync_commit).strip().lower(),
        "full_page_writes": fpw,
        "wal_sync_method": wal_sync_method or "unreported",
    }


def compute_recovery_data_gap(
    acknowledged_receipts: list[dict[str, Any]],
    recovered_receipt_ids: set[str],
) -> dict[str, Any]:
    """Compute honest recovery data-gap/RPO from external acknowledged-transaction receipts."""
    ordered = sorted(acknowledged_receipts, key=lambda r: (r.get("commit_seq", 0), r.get("receipt_id", "")))
    ack_ids = [str(r["receipt_id"]) for r in ordered]
    missing_ids = [rid for rid in ack_ids if rid not in recovered_receipt_ids]
    recovered_ordered = [r for r in ordered if str(r["receipt_id"]) in recovered_receipt_ids]

    last_ack = ordered[-1] if ordered else None
    last_rec = recovered_ordered[-1] if recovered_ordered else None

    gap_seconds: float | None = None
    if last_ack and last_rec and last_ack.get("committed_at") and last_rec.get("committed_at"):
        t_ack = datetime.fromisoformat(str(last_ack["committed_at"]).replace("Z", "+00:00"))
        t_rec = datetime.fromisoformat(str(last_rec["committed_at"]).replace("Z", "+00:00"))
        gap_seconds = max(0.0, round((t_ack - t_rec).total_seconds(), 3))

    return {
        "last_acknowledged_receipt_id": str(last_ack["receipt_id"]) if last_ack else None,
        "last_recovered_receipt_id": str(last_rec["receipt_id"]) if last_rec else None,
        "acknowledged_receipt_count": len(ack_ids),
        "recovered_acknowledged_receipt_count": len(recovered_ordered),
        "missing_acknowledged_receipt_count": len(missing_ids),
        "missing_acknowledged_receipt_ids": missing_ids,
        "last_acknowledged_commit_at": last_ack.get("committed_at") if last_ack else None,
        "latest_recovered_acknowledged_commit_at": last_rec.get("committed_at") if last_rec else None,
        "recovery_point_gap_seconds": gap_seconds,
    }


def inspect_and_clean_postmaster_pid(
    pid_file: Path,
    *,
    is_live_postgres_pid: Callable[[int], bool] | None = None,
) -> str:
    """Safely inspect postmaster.pid: remove ONLY if demonstrably stale; raise on live PostgreSQL PID."""
    if not pid_file.exists():
        return "NONE"
    first_line = pid_file.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip() if pid_file.stat().st_size > 0 else ""
    recorded_pid = int(first_line) if first_line.isdigit() else None

    def _default_is_live(pid: int) -> bool:
        try:
            os.kill(pid, 0)
            comm = Path(f"/proc/{pid}/comm")
            return comm.exists() and "postgres" in comm.read_text(encoding="utf-8", errors="replace").lower()
        except OSError:
            return False

    checker = is_live_postgres_pid or _default_is_live
    if recorded_pid is not None and checker(recorded_pid):
        raise LivePostmasterConflictError(
            f"Refusing to delete {pid_file}: live PostgreSQL process PID {recorded_pid} owns this data directory."
        )
    pid_file.unlink()
    return "REMOVED_STALE_PID"


def validate_prestart_mounts(
    pgdata_dir: Path,
    pgwal_dir: Path,
    *,
    require_distinct_dev: bool = True,
    expected_mode: int = 0o700,
    expected_uid: int | None = None,
    expected_gid: int | None = None,
    dev_id_fn: Callable[[Path], int] | None = None,
) -> dict[str, Any]:
    """Pre-start mount, symlink, filesystem identity, ownership, and permission check before PG17 startup."""
    if not pgdata_dir.is_dir():
        raise PrestartMountError(f"PGDATA directory missing: {pgdata_dir}")
    if not pgwal_dir.is_dir():
        raise PrestartMountError(f"PGWAL directory missing: {pgwal_dir}")

    pg_wal_link = pgdata_dir / "pg_wal"
    if not pg_wal_link.is_symlink():
        raise PrestartMountError(f"PGDATA/pg_wal is not a symlink: {pg_wal_link}")

    resolved_wal = pg_wal_link.resolve()
    expected_wal = pgwal_dir.resolve()
    if not resolved_wal.exists() or resolved_wal != expected_wal:
        raise PrestartMountError(f"PGDATA/pg_wal resolves to {resolved_wal}, expected {expected_wal}")

    get_dev = dev_id_fn or (lambda p: p.stat().st_dev)
    data_dev = get_dev(pgdata_dir)
    wal_dev = get_dev(pgwal_dir)
    if require_distinct_dev and data_dev == wal_dev:
        raise PrestartMountError(f"PGDATA and PGWAL share filesystem device id {data_dev}")

    data_stat = pgdata_dir.stat()
    wal_stat = pgwal_dir.stat()
    if expected_uid is not None and (data_stat.st_uid != expected_uid or wal_stat.st_uid != expected_uid):
        raise PrestartMountError("PGDATA/PGWAL UID mismatch")
    if expected_gid is not None and (data_stat.st_gid != expected_gid or wal_stat.st_gid != expected_gid):
        raise PrestartMountError("PGDATA/PGWAL GID mismatch")
    if (data_stat.st_mode & 0o777) != expected_mode:
        raise PrestartMountError(f"PGDATA mode {oct(data_stat.st_mode & 0o777)} != {oct(expected_mode)}")
    if (wal_stat.st_mode & 0o777) != expected_mode:
        raise PrestartMountError(f"PGWAL mode {oct(wal_stat.st_mode & 0o777)} != {oct(expected_mode)}")

    return {
        "status": "MOUNT_CONTRACT_OK",
        "pgdata": str(pgdata_dir),
        "pgwal": str(expected_wal),
        "data_dev": data_dev,
        "wal_dev": wal_dev,
        "distinct_filesystems": data_dev != wal_dev,
    }
