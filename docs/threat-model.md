# RestoreProof Threat Model & Security Controls

RestoreProof is designed around **fail-closed recovery integrity** and **strict blast-radius containment** between production-like source workloads, private, internet-isolated restore verification, and immutable audit evidence.

## 1. Threat Matrix & Mitigations

| Threat / Failure Mode | Risk | Enforced Control |
| :--- | :--- | :--- |
| **Evidence tampering or accidental deletion** | Attacker or faulty cleanup script deletes or overwrites restore proof manifests. | Separate Terraform state (`infra/evidence/main.tf`); S3 Object Lock in `GOVERNANCE` mode (7-day (configurable via `object_lock_retention_days`) default retention); IAM policies explicitly omit `s3:BypassGovernanceRetention` for Orchestrator, Validator, and Orphan Reaper roles. |
| **Cleanroom lateral movement or data exfiltration** | Restored database contains sensitive data; compromised validator tries to call external endpoints. | private, internet-isolated cleanroom VPC with **zero IGW** and **zero NAT Gateways**; allow-only Security Groups restricted to VPC CIDR TCP `443` for `ssm` + `ssmmessages` endpoints and AWS S3 prefix list; S3 bucket policy enforces `aws:SourceVpce`. |
| **SSH / bastion credential exposure** | Open port 22 or static SSH keys create unnecessary attack surface. | Zero SSH keys, zero bastion hosts, zero inbound security group rules on the validator instance; all commands run via AWS Systems Manager (`ssm` + `ssmmessages`, SSM Agent `>= 3.3.40.0`). |
| **Silent NVMe device mis-mapping** | On AWS Nitro, `/dev/xvdf` / `/dev/nvme*n1` numbering is non-deterministic; mounting `PGWAL` as `PGDATA` corrupts recovery. | `scripts/resolve_ebs_device.py` matches NVMe controller serials to exact EBS volume IDs (`vol-` ↔ `vol` normalized) and fails closed on missing, duplicate, or unexpected devices. |
| **False-positive backup proof (silent corruption)** | PostgreSQL starts without checking page checksums or skips `pg_wal` symlink verification. | `initdb --data-checksums`, mandatory `PGDATA/pg_wal` symlink and `0700` permission check (`scripts/check_mounts.sh`), deterministic transaction watermark verification (`scripts/verify_workload.py`), and offline `pg_checksums --check` (`scripts/pg_checksums.py`) after clean shutdown. |
| **GitHub Actions OIDC trust-policy spoofing** | Broad `repo:org/*` trust policy allows unauthorized branches/forks to assume AWS deploy role. | `.github/workflows/ephemeral-ops.yml` requires explicit GitHub Environment approval (`aws-ephemeral-drill`); trust policy pins exact repository and environment claims, checking actual OIDC `sub` format (post-July-15-2026 immutable `repo:OWNER@OWNER-ID/REPO@REPO-ID:environment:<env>` vs legacy repos). |
| **Runaway cloud spend / zombie resources** | Failed drill leaves EC2 instances, VPC interface endpoints, or EBS volumes running indefinitely. | Step Functions `Catch: ["States.ALL"]` → `CleanupCleanroomOnFailure`; 6-hour `lambdas/orphan_reaper.py` TTL sweep; direct-API `scripts/teardown_audit.py`; `cpu_credits = "standard"` on `t4g.small`; AWS Budgets alerts at `$1`, `$3`, and `$5`. |

## 2. IAM Least-Privilege Boundaries

- **Orchestrator Lambda**: Scoped to `RestoreProof`-tagged EC2/EBS/SSM actions and `s3:PutObject` on the evidence bucket prefix. No `s3:DeleteObject`, no `s3:BypassGovernanceRetention`, no `iam:*`.
- **Validator EC2 Instance Profile**: Managed SSM core policy + `s3:PutObject` strictly to `s3://<evidence-bucket>/runs/*` via VPC endpoint. No read/delete permissions on prior runs.
- **Orphan Reaper Lambda**: Tag-conditioned termination/deletion (`Project=RestoreProof`, `OwnerLayer=RestoreProofWorkflow`) for EC2 instances, unattached EBS volumes, and temporary drill snapshots older than TTL. Explicitly denied access to `infra/evidence/` resources.
