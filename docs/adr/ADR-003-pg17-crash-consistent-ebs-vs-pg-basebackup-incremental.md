# ADR-003: PostgreSQL 17 Crash-Consistent Multi-Volume EBS Snapshots vs. Incremental `pg_basebackup`

- **Status:** Accepted
- **Date:** 2026-12-24

## Context
PostgreSQL 17 introduces native incremental backups (`pg_basebackup --incremental` + `pg_combinebackup` + `pg_verifybackup` with `summarize_wal = on`), while EC2 workloads also support block-level multi-volume `ec2:CreateSnapshots`.

## Options Considered
1. **PostgreSQL 17 `pg_basebackup --incremental` + `pg_verifybackup`** — Portable, built-in `backup_manifest` SHA-256 verification, ideal for S3-native physical backups, but requires `pg_combinebackup` before boot and scales slower on multi-TB clusters.
2. **Crash-Consistent Multi-Volume `ec2:CreateSnapshots`** — Instantaneous block-level snapshot set across `PGDATA` + `PGWAL` volumes with zero `fsfreeze` hang risk, paired with cleanroom WAL replay + clean shutdown + offline `pg_checksums --check`.

## Decision
Use **Option 2 (`ec2:CreateSnapshots`)** for AWS EC2 cleanroom drills because it directly tests crash-recovery semantics (`Database cluster state: in production` → WAL replay → `shut down` → `pg_checksums --check`) without risking `fsfreeze` database hangs on burstable `t4g.small` hosts. Document `ext4` child-directory layout (`/pgdata-volume/cluster`, `/pgwal-volume/wal`) to avoid `lost+found` failures and `t4g.small` `174 Mbps` baseline EBS burst limits.

## Residual Risk & Revisit Triggers
- **Residual Risk:** Lazy-loading cold EBS blocks during `pg_checksums --check` increases RTO on large volumes unless `VolumeInitializationRate` (`100–300 MiB/s`) is provisioned.
- **Revisit Triggers:** Adopt PG 17 `pg_basebackup --incremental` + `pg_verifybackup` for cross-cloud portability or when database size is small enough that S3 streaming meets RTO.
