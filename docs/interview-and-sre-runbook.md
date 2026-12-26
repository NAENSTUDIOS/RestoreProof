# RestoreProof — SRE Failure-Recovery & Principal Interview Runbook

This runbook documents the operational guarantees, 3-layer zero-orphan resilience design, and verification boundaries of RestoreProof (`v6.0-Principal`).

## 1. Three-Layer Zero-Orphan Guarantee

What happens if `CleanupCleanroomOnFailure` fails mid-execution (or Step Functions itself experiences a regional disruption)?

1. **Layer 1 — Synchronous Workflow Catch + Active Absence Polling (`statemachine/restoreproof_drill.asl.json`):**
   - Every Task state has `TimeoutSeconds <= 60` and routes failures via `Catch` to `CleanupCleanroomOnFailure`, which extracts targets defensively even if `cleanroom_result` was never created.
   - On the success path, `CleanupCleanroomOnSuccess` is followed by `VerifyCleanupComplete` (`verify_cleanup`), which actively queries `DescribeInstances`, `DescribeVolumes`, and `DescribeSnapshots` until every resource is absent (`VERIFIED_ZERO_ORPHANS`) before `WriteImmutableEvidence` executes.
2. **Layer 2 — Scheduled EventBridge Orphan Reaper with Step Functions Lease Protection (`lambdas/orphan_reaper.py`):**
   - Runs on an EventBridge schedule using a **dedicated least-privilege IAM role** (`aws_iam_role.reaper`) with zero `RunInstances`, `PassRole`, `SSM`, or `S3` permissions.
   - Before reaping any stale resource (`> 120` minutes old), it calls `states:ListExecutions(statusFilter="RUNNING")` (`discover_active_run_ids`) so active drills are never interrupted.
   - Hard-blocks protected roles (`SourceWorkload`, `SourceDatabase`, `EvidenceVault`, `EvidenceBucket`, `CleanroomValidatorAMI`) and explicitly classifies `CleanroomValidatorRoot` volumes as `validator_root_volume`.
3. **Layer 3 — Direct Service-API Teardown Audit (`scripts/teardown_audit.py`):**
   - Queries paginated direct EC2, EBS, Snapshot, VPC Endpoint, EIP, NAT Gateway, AMI, and **Network Interface (ENI)** APIs—never relying on the eventually consistent Resource Groups Tagging API.
   - Supports `--include-untagged` to surface untagged orphans and fails closed with exit code `2` on any unexpected resource.

## 2. Observability & Free-Tier CloudWatch Alarms (`infra/cleanroom/main.tf`)

Three standard CloudWatch Metric Alarms (covered by AWS Free Tier and destroyed with `infra/cleanroom`):
- `restoreproof-sfn-failed-<env>`: Alerts when `AWS/States` `ExecutionsFailed > 0`.
- `restoreproof-orchestrator-errors-<env>`: Alerts when `AWS/Lambda` `Errors > 0` for the orchestrator.
- `restoreproof-reaper-errors-<env>`: Alerts when `AWS/Lambda` `Errors > 0` for the orphan reaper.

Both Lambdas emit structured JSON logs (`run_id`, `action`, `status`) to 7-day-retention CloudWatch Log Groups.

## 3. PostgreSQL 17 Verification Coverage & Honest Limits

- **Contiguous Watermark & Payload Hash (`scripts/restoreproof_validate.sh`):** Verifies `COUNT(*)`, `MIN(seq) == 1`, `MAX(seq) >= expected_watermark`, zero gaps (`COUNT(*) == MAX(seq)`), and 100% valid 64-hex `payload_sha256` rows.
- **Online Logical Structure (`pg_amcheck --install-missing`):** Checks B-tree index structure and heapam tuples while PostgreSQL is online. *Known PG17 boundary:* `pg_amcheck` checks supported relation types (B-tree indexes and heap tables) and does not replace offline page-level checksum verification.
- **Offline Physical Page Checksums (`pg_checksums --check`):** Runs only *after* a clean PostgreSQL shutdown verified by `LC_ALL=C pg_controldata` (`Database cluster state: shut down`, `Data page checksum version: 1`).
- **RTO vs. RPO Honesty:** RTO is measured directly from snapshot creation start to cleanroom validation completion. RPO is **not** invented from a sequence number alone—measuring true RPO requires correlating the last acknowledged commit timestamp against the snapshot trigger timestamp.
