# RestoreProof Architecture (`v0.3` Gate 2 Contract)

RestoreProof is a **PostgreSQL 17 crash-consistent multi-volume EBS backup and private, internet-isolated cleanroom restore verification system** engineered for AWS `ap-south-1` (Mumbai). It proves that backups are actually recoverable—measuring real RTO, verifying WAL crash-recovery integrity, checking offline data checksums (`pg_checksums --check`), and storing immutable SHA-256 evidence manifests in S3 Object Lock (`GOVERNANCE` mode).

## 1. Two-Plane Isolation Model

RestoreProof separates long-lived immutable evidence storage from ephemeral compute/networking using **two isolated Terraform states** with native S3 state locking (`use_lockfile = true`):

| Terraform Root | Lifecycle | Resources | Destruction Policy |
| :--- | :--- | :--- | :--- |
| `infra/evidence/` | Long-lived | S3 Evidence Bucket with Object Lock (`GOVERNANCE`, 7-day (configurable via `object_lock_retention_days`) default retention), SSE-S3 encryption, bucket policy restricting cleanroom writes via `aws:SourceVpce`, public-access block. | Protected from ephemeral teardown; no automation role receives `s3:BypassGovernanceRetention`. |
| `infra/cleanroom/` | Ephemeral (1-hour drill window) | private, internet-isolated cleanroom VPC (0 NAT Gateways, 0 IGWs), ephemeral `ssm` + `ssmmessages` VPC Interface Endpoints, free S3 Gateway Endpoint, allow-only Security Groups, `t4g.small` (`cpu_credits = "standard"`), Orchestrator & Orphan Reaper Lambdas, Step Functions Standard state machine, 7-day CloudWatch Log Groups, AWS Budgets (`$1/$3/$5`). | Destroyed immediately after every drill via Step Functions `CleanupCleanroom` / `CleanupCleanroomOnFailure` + `terraform destroy` + direct-API teardown audit. |

## 2. Storage & PostgreSQL 17 Integrity Contract

- **Separate EBS volumes** for `PGDATA` (`/pgdata-volume/cluster`, mode `0700`) and `PGWAL` (`/pgwal-volume/wal`, mode `0700`). Child directories avoid `ext4` root `lost+found` collisions during `initdb`.
- **Runtime UID/GID verification**: Debian Bookworm PostgreSQL 17 images default to `999:999`, verified dynamically at runtime rather than hardcoded blindly across base images.
- **Data checksums**: Initialized with `initdb --data-checksums` (`POSTGRES_INITDB_ARGS=--data-checksums`), enabling offline block-level verification via `pg_checksums --check` after clean PostgreSQL shutdown.
- **Crash-consistent multi-volume snapshots**: Taken via `ec2:CreateSnapshots` with `ExcludeBootVolume = true` (never passing the root volume ID inside `ExcludeDataVolumeIds`, which fails the API). All snapshots in the set share an identical `StartTime`; if one volume fails, the entire set enters `error` and fails closed.
- **Nitro NVMe device resolution**: Deterministic mapping from AWS EBS volume IDs (`vol-` / `vol` normalized) to `/dev/nvme*n1` devices using `lsblk -ndo NAME,SERIAL`, `ebsnvme-id` (AL2023), or `nvme id-ctrl -V` (Ubuntu). Missing, duplicated, or mismatched devices fail closed before mount.

## 3. Orchestration & Air-Gapped Verification Flow

1. **Snapshot Phase (`statemachine/restoreproof_drill.asl.json` + `lambdas/orchestrator.py`)**: Triggers `ec2:CreateSnapshots` across the source PostgreSQL `PGDATA` and `PGWAL` volumes and polls until all snapshots reach `completed`.
2. **Cleanroom Provisioning**: Restores both snapshots into fresh `gp3` volumes, attaches them to an isolated `t4g.small` validator instance booted from the pre-baked Packer AMI (`packer/validator-ami.pkr.hcl`, AL2023 arm64, PostgreSQL 17, `nvme-cli`, SSM Agent `>= 3.3.40.0`).
3. **SSM Run Command Verification (Zero SSH / Zero Internet)**:
   - Resolves Nitro NVMe serials, mounts volumes, verifies `PGDATA/pg_wal` symlink and `0700` permissions.
   - Starts PostgreSQL 17 in recovery mode, confirms WAL replay completes cleanly, queries deterministic workload watermarks and table checksums, stops PostgreSQL cleanly, and runs `pg_checksums --check`.
   - Offloads full diagnostic logs directly to the S3 Evidence Bucket through the free S3 Gateway Endpoint so SSM `GetCommandInvocation` stays well under its **24,000-character stdout / 8,000-character stderr** truncation limits.
4. **Immutable Evidence Commit**: Writes a canonical SHA-256 evidence manifest (`evidence_manifest.json`) to S3 Object Lock (`GOVERNANCE`).
5. **Guaranteed Cleanup & Orphan Reaper**:
   - Every failure state in `statemachine/restoreproof_drill.asl.json` routes via `Catch: ["States.ALL"]` to `CleanupCleanroomOnFailure`.
   - `lambdas/orphan_reaper.py` runs on a 6-hour EventBridge schedule to terminate any tagged cleanroom instances, unattached volumes, or temporary snapshots older than the TTL (`max_age_minutes`), never touching protected evidence or long-lived state.
   - `scripts/teardown_audit.py` verifies zero billable leftovers directly against EC2, VPC, EBS, and SSM APIs (never relying solely on AWS Resource Explorer, which can lag up to 36 hours for initial indexing).
