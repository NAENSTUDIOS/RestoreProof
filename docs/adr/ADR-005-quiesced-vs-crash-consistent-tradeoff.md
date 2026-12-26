# ADR-005: Fail-Closed `CRASH_CONSISTENT` Enforcement vs. Unimplemented `QUIESCED` Snapshots

- **Status:** Accepted (`v5.0-Principal` / `v6.0-Principal`)
- **Date:** 2026-12-24
- **Owner:** Pinjari Nasir Hussain (NAENSTUDIOS)

## Context

`EC2 CreateSnapshots` (crash-consistent multi-volume EBS snapshots) captures `PGDATA` and `PGWAL` simultaneously across volumes without pausing PostgreSQL or coordinating with the database engine. By contrast, a true `QUIESCED` (application-consistent) backup on PostgreSQL 17 requires calling `SELECT pg_backup_start('restoreproof', fast => true)`, holding the session open across the snapshot trigger, and calling `SELECT * FROM pg_backup_stop(wait_for_archive => true)` while archiving the returned `backup_label` file.

Allowing a caller to pass `snapshot_mode: "QUIESCED"` while executing plain `CreateSnapshots` would produce misleading compliance evidence claiming application consistency that never occurred.

## Decision

1. **Fail-Closed Rejection:** `lambdas/orchestrator.py` enforces `ALLOWED_SNAPSHOT_MODES = {"CRASH_CONSISTENT"}` and raises `ValueError` for any other mode.
2. **Real Crash-Recovery Proof:** Because PostgreSQL 17 uses Write-Ahead Logging (WAL) with full-page writes (`full_page_writes = on`), a multi-volume crash-consistent snapshot of `PGDATA` + `PGWAL` is a *harder* and more realistic DR test than a clean shutdown—it proves that crash replay succeeds, `pg_is_in_recovery()` transitions to `false`, contiguous committed rows + `payload_sha256` match the watermark, `pg_amcheck` finds zero index/heap corruption, and offline `pg_checksums --check` reports zero bad blocks.
3. **Future Extension Path:** If a future release adds `QUIESCED` mode, it must execute `pg_backup_start()` / `pg_backup_stop()` via SSM on the source node, capture and inject `backup_label` into the restored `PGDATA` directory, and record `backup_label_sha256` inside `restoreproof.evidence.v1`.

## Consequences

- Zero false claims in evidence manifests or audit trails.
- Every drill exercises real PostgreSQL WAL crash recovery rather than an idealized quiet-state copy.
