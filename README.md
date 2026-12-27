# RestoreProof — RC5 engineering candidate

**Purpose:** PostgreSQL 17 crash-consistent, multi-volume EBS backup and private cleanroom restore assurance for AWS `ap-south-1` (Mumbai).  
**Lineage:** RC5 engineering candidate; the preserved RC4 baseline identifier is `v6.2-Hardening-RC4`.  
**Target milestone:** January 30, 2027 (planning target, subject to external gates and owner authorization).

RestoreProof is designed to prove recoverability—not merely that a snapshot exists. It validates separate PGDATA/PGWAL volume roles, WAL crash recovery, row-stream continuity and hashes, PostgreSQL integrity checks, immutable evidence, and cleanup controls.

**Repository workflow:** RC5 work is on `chatgpt/rc5-engineering`; PR #2 targets `integration/rc5` and remains open, draft and unmerged. The authoritative phase/approval record is [`docs/PROJECT_MASTER_STATUS.md`](docs/PROJECT_MASTER_STATUS.md).

**Owner boundary:** Additional AWS spend remains **₹0**. Phase 2 is blocked on a narrowly scoped read permission arranged by the owner with an AWS administrator. Design Freeze is deferred; Phase 4 cost authorization is not approved; Phases 5–7 are not authorized. Local engineering and offline validation may continue.

**Last successful exact-head hosted CI:** [Run #279](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52133637186) passed all three jobs on branch head `f6adbb8d5568814dbf23c53581e94ca24791a007`: 182 offline tests, policy-as-code 24/24, strict lockfiles, Packer 1.16.3 static validation, Terraform format/backend-free validation of all three roots, Checkov 219 passed / 0 failed / 27 skipped, TFLint, Windows PowerShell 5.1 parsing of both scripts, and PostgreSQL 17 graceful/forced-crash recovery. Later status/PR description synchronization changes require their own exact-head run; do not claim the resulting branch tip is green until it passes. No result here is a live AWS EBS restore.

## What the project proves offline

- PostgreSQL 17 graceful and forced-crash / WAL recovery in the local harness.
- Separate data and WAL volume identity checks in the validator.
- Contiguous row sequence and canonical SHA-256 payload verification.
- Online `pg_amcheck` and offline `pg_checksums --check`.
- Strict evidence schemas, canonical digest verification, and tamper detection.
- Durable S3 lease/journal logic and fail-closed orphan-reaper behavior in tests.
- Terraform/Packer static configuration checks on previously verified commits.

**New zero-spend hardening:** `scripts/verify_phase2_ami.ps1` is an explicit-opt-in read-only STS/SSM/EC2 verifier; the minimum policy template is `docs/phase2/phase2-read-only-iam-policy.json`. `scripts/teardown_audit.py` supports full-scope baseline comparison for untagged inventory; new IDs require manual ownership verification, and the auditor never deletes resources. Run #272 passed the implementation and synchronized documentation on the then-current branch head. Current master-status/PR synchronization is being checked in the next exact-head run.

**Cost basis:** historical v1.1 numeric estimates have been withdrawn; use only a current dated AWS Pricing Calculator estimate and verified funding evidence. Additional AWS spend remains ₹0.

**Not yet proven in AWS:** real Mumbai AMI provenance, actual EC2 multi-volume snapshots, Nitro NVMe device mapping, live SSM connectivity, Object Lock behavior against a live bucket, measured AWS RTO/RPO, zero-orphan teardown, or production billing.

## Phase and approval status

| Phase | Current disposition | Gate |
|---|---|---|
| 1 — Workstation/offline verification | **Owner-accepted CLOSED (5/5)** | The owner-accepted alternate Linux-container path and two Windows WinError 1314 symlink skips remain disclosed; Run #272 passed the hosted Windows PowerShell 5.1 parsing gate. |
| 2 — Regional AMI identity | **BLOCKED (0/5)** | SSM public-parameter lookup returned AccessDenied; administrator must arrange minimum read permissions. |
| 3 — Independent Scorecard A | **BLOCKED (0/10)** | Six genuine human reviews above 9.2/10 and owner Design Freeze required. AI role reviews are internal only. |
| 4 — Design/cost/security approval | **NOT APPROVED (0/2)** | Cost worksheet is unsigned; additional spend budget is ₹0. |
| 5 — Infrastructure provisioning | **NOT AUTHORIZED (0/3)** | No approved Terraform plan/apply. |
| 6 — Packer build and live restore | **NOT AUTHORIZED (0/6)** | No AMI build, deployment or EBS restore. |
| 7 — Immutable evidence, teardown and release | **DEFERRED (0/4)** | Requires separate approvals and live evidence. |

The current weighted owner-accepted project baseline remains **70/100**. The review and additional readiness hardening do not award phase points or change approval gates.

## Six-role AI review

The six-role internal engineering review and its findings are recorded in [`docs/phase3-ai-specialist-review-2026-12-27.md`](docs/phase3-ai-specialist-review-2026-12-27.md). It identified two Medium and two Low findings, added code/regression-test remediations, and remains explicitly separate from the six human Scorecard A submissions.

## Owner execution and approval pack


- [Afternoon execution pack — Phases 1–7](docs/afternoon-execution-pack.md)
- [Phase 1 Windows owner handoff](docs/final-owner-handoff.md)
- [Six-role independent reviewer brief](docs/scorecard-a-reviewer-brief.md)
- [Phase 4 cost, funding and change authorization worksheet](docs/phase4-cost-authorization-worksheet.md)
- [Phased execution plan](docs/phased-execution-plan.md)
- [Principal Engineering Review Board scorecards](docs/principal-review-board-scorecards.md)

## Repository layout

```text
RestoreProof/
├── app/                         # FastAPI workload and deterministic watermark API
├── db/init/                     # PostgreSQL 17 roles and schema
├── schemas/                     # Strict SSM Stage 1 and orchestration-evidence Stage 2 schemas
├── scripts/                     # Harness, baseline-aware teardown auditor, Phase 2 read-only verifier, Windows runner
├── fixtures/synthetic_scenarios/# Offline valid, honest-failure, and tampered evidence fixtures
├── infra/
│   ├── bootstrap-oidc/          # GitHub OIDC provider, split Plan/Apply roles, S3 remote state
│   ├── evidence/                # Long-lived S3 Object Lock evidence vault
│   └── cleanroom/               # Ephemeral isolated VPC, endpoints, Step Functions, Lambdas, reaper
├── statemachine/                # Async Step Functions Standard workflows
├── lambdas/                     # Durable-lease orchestrator and orphan reaper
├── packer/                      # AL2023 ARM64 validator AMI template
├── .github/workflows/           # SHA-pinned CI and explicitly gated AWS operations workflow
├── web/index.html               # Offline evidence console with schema, SHA-256 and Ed25519 checks
├── docs/                        # Architecture, threat model, ADRs, release ledger and runbooks
└── tests/                       # 182 tests in Run #265 code-validation baseline
```

## Run offline checks

```powershell
py -m compileall -q app scripts lambdas tests
py scripts/structural_audit.py
py scripts/iac_policy_audit.py
py -m unittest discover -s tests -p "test_*.py" -v
py scripts/verify_evidence.py fixtures/synthetic_scenarios/01_synthetic_pass.json fixtures/synthetic_scenarios/02_synthetic_watermark_regression.json fixtures/synthetic_scenarios/03_synthetic_checksum_corruption.json
```

The tampered forged-PASS fixture is expected to exit `3` with `HASH_MISMATCH`:

```powershell
py scripts/verify_evidence.py fixtures/synthetic_scenarios/04_synthetic_tampered_forged_pass.json
```

## Phase 1 — one-command Windows workstation verification

The hosted Linux workflow (Run #241) passed. The designated Windows workstation has **not** yet run the complete native Gates A–E via this one-command route; Phase 1 was owner-accepted CLOSED using the documented alternate Linux-container path and recorded Windows symlink skips. At a later workstation handoff, use the consolidated runner from the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_phase1_windows.ps1
```

Machine prerequisites: Git for Windows (including Bash), Python Launcher with Python 3.12, Docker Desktop using Linux containers, and network access to download the pinned packages and container image. The runner provisions Terraform 1.10.5, Packer 1.16.3, ShellCheck 0.10.0, TFLint 0.66.0 and Checkov 3.2.389 into ignored repository-local environments; it does not install global tools or call AWS.

The script executes the local checks in order, saves a JSON report and transcript beneath `artifacts/phase-1-windows/run-<UTC timestamp>/`, and stops at the first failure. It uses a unique local Compose project and only cleans that project after proving its containers, volumes, networks and unique API-image tag were absent before start. It never runs the AWS CLI; the AWS CLI installer archive is downloaded only to verify its SHA-256.

The PostgreSQL 17 exercise proves local Docker-volume graceful and forced-crash/WAL recovery. It does **not** simulate or prove AWS EBS multi-volume snapshot recovery, Nitro NVMe mapping, AWS Object Lock retention, or live teardown.

## Remaining human and owner gates

1. Arrange the minimum read-only `ssm:GetParameter` and `ec2:DescribeImages` permissions with an AWS administrator, then resume the already-defined Phase 2 AMI identity check. This review did not edit IAM or call AWS.
2. Obtain six genuine independent signed Scorecard A submissions, each strictly above 9.2/10, and resolve their findings. The six internal AI role perspectives do not satisfy this requirement.
3. Review and sign the cost/security worksheet only after the full cost model and funding source are verified. The current additional AWS spend limit remains ₹0.
4. Separately authorize each future stage before Terraform plan/apply, Packer build, live EBS restore, destructive teardown or release. No such authorization is active.

## Documentation

- [`docs/phased-execution-plan.md`](docs/phased-execution-plan.md) — authoritative phase sequence, acceptance criteria, weighted completion and safety gates
- [`docs/windows-phase1-toolchain.md`](docs/windows-phase1-toolchain.md) — one-command Windows runner, pinned toolchain and local safety contract
- [`docs/final-owner-handoff.md`](docs/final-owner-handoff.md) — final clean-clone procedure, workstation prerequisites, single run command and required outputs

- [`BUILD_REPORT.md`](BUILD_REPORT.md) — latest exact-head checks, gate status and safety boundary
- [`docs/rc5-defect-ledger.md`](docs/rc5-defect-ledger.md) — RC4/RC5 findings, fixes and regression tests
- [`docs/jan20-execution-playbook.md`](docs/jan20-execution-playbook.md) — connected workstation checks and gated operator runbook
- [`docs/principal-review-board-scorecards.md`](docs/principal-review-board-scorecards.md) — independent six-role Scorecard A and Scorecard B template
- [`docs/phase2/phase2-read-only-iam-policy.json`](docs/phase2/phase2-read-only-iam-policy.json) — exact Phase 2 least-privilege policy for an AWS administrator
- [`scripts/verify_phase2_ami.ps1`](scripts/verify_phase2_ami.ps1) — opt-in read-only AMI identity verifier (do not execute until IAM/admin and owner confirmation)
- [`docs/runbook-teardown.md`](docs/runbook-teardown.md) — baseline-diff and separately approved teardown procedure
- [`docs/architecture.md`](docs/architecture.md), [`docs/threat-model.md`](docs/threat-model.md), [`docs/cost-model.md`](docs/cost-model.md)
- [`docs/console-guide.md`](docs/console-guide.md), [`docs/runbook-teardown.md`](docs/runbook-teardown.md), and [`docs/adr/`](docs/adr/)