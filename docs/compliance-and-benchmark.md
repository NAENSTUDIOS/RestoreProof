# RestoreProof Compliance Mapping, Industry Benchmark & Practitioner Traps

## 1. RestoreProof vs. Native AWS Backup Restore Testing

| Verification Dimension | Native AWS Backup Restore Testing | RestoreProof (`v2.0-Flagship` Cleanroom) |
| :--- | :--- | :--- |
| **Multi-volume PG17 (`PGDATA` + `PGWAL`)** | Restores single recovery points; does not coordinate PostgreSQL mount ordering or `pg_wal` replay across split volumes | Pairs `ec2:CreateSnapshots` multi-volume set (`PGDATA` + `PGWAL`), resolves Nitro NVMe serials, validates mounts & `pg_wal` symlink |
| **Crash-consistency & WAL replay proof** | Confirms `StartRestoreJob` API completion only | Boots PG17, polls `pg_is_in_recovery()` until `false`, proves real WAL crash recovery |
| **Offline block-level integrity** | None (cannot inspect inside block devices) | Performs clean shutdown (`LC_ALL=C pg_controldata == "shut down"`), verifies `Data page checksum version == 1`, runs `pg_checksums --check` |
| **Logical / semantic proof** | Requires custom EventBridge → Lambda → VPC runner anyway | Executes deterministic watermark + chain SHA-256 verification and supports `amcheck` (`bt_index_check` / `verify_heapam`) |
| **private, internet-isolated cleanroom network** | Customer must engineer isolated restore VPC/account | Enforced zero-IGW, zero-NAT cleanroom VPC (`ssm` + `ssmmessages` + free S3 Gateway EP) |
| **Per-drill evaluation fee (`us-east-1` ref)** | `$1.50` per recovery point (**`$3.00`/test** for 2 EBS volumes) before EC2/EBS runtime | **`$0` evaluation fee** — `~$0.056`/1-hr drill (`~₹5.20` pre-GST / `~₹6.14` incl. 18% AISPL GST) |

**Revisit Triggers (When to adopt AWS Backup Restore Testing alongside RestoreProof):**
1. Migrating from self-managed EC2 PostgreSQL 17 to managed **Amazon RDS / Aurora PostgreSQL**.
2. Managing `> 30` heterogeneous AWS resource types (EFS, FSx, DynamoDB, S3, EBS) where maintaining per-service custom cleanrooms exceeds `$1.50`/recovery point.
3. Adopting **AWS Backup Logically Air-Gapped Vaults** with Multi-Party Approval for cross-account ransomware recovery.

---

## 2. Enterprise Compliance & MITRE ATT&CK Mapping

| Framework / Control | Requirement | RestoreProof Control Mapping | Auditor Caveat / Production Upgrade |
| :--- | :--- | :--- | :--- |
| **SOC 2 — CC9.1** | Risk mitigation activities for business disruptions | Isolated ephemeral cleanroom VPC + automated multi-volume snapshot recovery | Tie drill scenarios to ransomware/loss disruption to also evidence CC7.5 |
| **SOC 2 — A1.3** | Test recovery plan procedures to meet availability objectives | Automated WAL replay + `pg_checksums` + deterministic watermark + measured `rto_seconds` | Tabletop drills fail technical A1.3 controls; run live drill inside the Type 2 audit window |
| **ISO/IEC 27001:2022 — A.8.13** | Maintain & regularly test backup copies with reporting & retention | Scheduled/gated PG17 drills + S3 Object Lock WORM evidence vault | `GOVERNANCE` mode can be bypassed by `s3:BypassGovernanceRetention` (mitigated here via explicit bucket Deny; move production evidence to **`COMPLIANCE`** mode + separate AWS account) |
| **ISO/IEC 27001:2022 — A.5.30** | ICT readiness for business continuity (RPO/RTO targets) | Reproducible Terraform cleanroom IaC + Packer golden AMI + measured RTO | Proves compute, network, and IAM recovery readiness—not just data copy existence |
| **NIST CSF 2.0 — PR.DS-11 & RC.RP-03** | Test backups (`PR.DS-11`) & verify restoration asset integrity **before** use (`RC.RP-03`) | Offline `pg_checksums --check`, `pg_controldata`, watermark verification, `verify_evidence.py` | Directly aligns with NIST SP 800-34 7-step contingency planning |
| **MITRE ATT&CK — T1490** | Inhibit System Recovery (deleting snapshots/backups/versions) | Separate Terraform states (`infra/evidence` vs `infra/cleanroom`), Object Lock WORM, explicit Deny on `BypassGovernanceRetention` / `PutObjectRetention` | Add AWS Organizations SCP denying `ec2:DeleteSnapshot` & `s3:BypassGovernanceRetention` in multi-account production |
| **India RBI Master Direction (`id=12562`)** | Clause 21 (RTO/RPO metrics), Clauses 27–29 (Cyber Recovery & DR Management) | Reproducible cleanroom RTO/watermark evidence & zero-orphan teardown audit | Confirm entity-tier drill cadence (SCB/NBFC/AIFI) directly against latest RBI circular |

---

## 3. Six Verified EC2 Nitro + EBS + PostgreSQL 17 Practitioner Traps

1. **XFS Duplicate UUID Mount Failures:** Cloning an XFS snapshot onto a host that already has the source volume mounted fails with `Filesystems has duplicate UUID` (misleadingly shown as `bad superblock`). Use `mount -t xfs -o nouuid` in ephemeral cleanrooms or `xfs_admin -U generate` for persistent clones.
2. **EBS Lazy-Loading + `t4g.small` Bandwidth Exhaustion:** Restored EBS blocks fetch lazily from S3 on first read. `pg_checksums --check` reads 100% of allocated pages, exhausting `t4g.small`'s `2,085 Mbps` burst down to **`174 Mbps` (`21.75 MB/s`) / `1,000` IOPS** baseline. For large production volumes, use EBS `VolumeInitializationRate` (`100–300 MiB/s`) or `fio` pre-warming.
3. **`ext4` `lost+found` Breaking `PGDATA`:** Mounting `ext4` directly as `PGDATA` leaves a root-owned `lost+found` directory that breaks `initdb`. Always use child subdirectories (`/pgdata-volume/cluster`, `/pgwal-volume/wal`) owned by `postgres:postgres` (`0700`).
4. **Crash-Consistent `CreateSnapshots` vs. `fsfreeze` Hang Risk:** `ec2:CreateSnapshots` is crash-consistent (not application-consistent); restored volumes boot with `pg_controldata` state `in production` and **must** undergo PostgreSQL WAL recovery and a clean shutdown before offline `pg_checksums --check` will succeed. Unchecked `fsfreeze` scripts on CPU-starved `t4g.small` hosts risk indefinite DB hangs if thaw fails.
5. **SSM Agent `>= 3.3.40.0` Endpoint Precedence:** Starting in `3.3.40.0`, SSM Agent prefers `ssmmessages:*` over legacy `ec2messages:*`. Packer enforces `SSM Agent >= 3.3.40.0` so the cleanroom needs only `ssm` + `ssmmessages` Interface Endpoints (eliminating a 3rd billable `ec2messages` endpoint).
6. **private, internet-isolated cleanroom NTP, DNS & Packages:** Without IGW/NAT, public NTP and `dnf` repos hang. Use Amazon Time Sync Service (`169.254.169.123`), VPC Private DNS (`enableDnsSupport` + `enableDnsHostnames`), and pre-baked Packer AMIs.
