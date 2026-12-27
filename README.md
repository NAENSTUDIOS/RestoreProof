# RestoreProof (`v6.2-Hardening-RC5` engineering candidate)

**RC4 baseline preserved:** `v6.2-Hardening-RC4`. **PostgreSQL 17 crash-consistent multi-volume EBS backup and private cleanroom restore assurance** for AWS `ap-south-1` (Mumbai). RC4 remains the preserved baseline; RC5 is maintained on the separate `chatgpt/rc5-engineering` branch.

 > **Release status:** The RC5 source candidate closes 17 tracked RC4/RC5 findings. The Windows runner implementation revision is `f3e29a00f85e80a1c123b8708c29727d744d0281`; exact-code [Run #181](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52063392345) passed both jobs. The latest completed exact-head baseline before the expanded owner execution pack was `af48763e669f9464f5dd9ef2eb7c1789783f7722`; [Run #186](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52064842083) passed both jobs. The new afternoon pack and companion worksheets require the current exact-head check.  The offline suite passed **173 tests with zero failures/errors/skips**; all 3 Terraform roots validated; strict lockfiles report `all_present: true` and `all_valid: true`; Checkov reported 219 passed / 0 failed / 27 documented skips; TFLint 0.66.0; ShellCheck covered all 4 tracked shell scripts; Packer 1.16.3 static init/fmt/validate passed; the pinned AWS CLI 2.44.5 ARM64 archive digest matched; hosted PostgreSQL 17 graceful and forced-crash recovery passed. The one-command Windows runner also passed hosted PowerShell parsing and its runner safety-contract tests. **Windows workstation Gates A–E have not been run**, and Phase 1 remains open. Real Mumbai AMI verification, independent Scorecard A reviews, Design Freeze and live AWS readiness remain pending. No AWS APIs, credentials, live snapshots, Terraform apply/destroy, Packer build or AWS spend were used. Target completion: **January 30, 2027**.

RestoreProof tests recoverability, not just backup existence. It verifies separated `PGDATA`/`PGWAL` storage boundaries, Nitro NVMe device resolution, contiguous row sequences and canonical SHA-256 payload integrity, online `pg_amcheck`, `pg_is_in_recovery()`, offline `pg_checksums --check`, strict Stage 1 and Stage 2 evidence schemas, Object Lock retention, immutable S3 evidence versions, durable S3 leases, two-factor orphan cleanup, and paginated regional/global teardown inventory.

## Verified hosted gate summary

| Gate | Hosted result | Boundary |
|---|---|---|
| A — Lockfiles | PASS | `requirements.lock` and all 3 Terraform provider lockfiles committed; strict checker reports `all_present: true`, `all_valid: true`, including `packer_artifact_pins: true`. Packer uses exact `required_plugins` + `packer init`, not `.packer.lock.hcl`. |
| B — Terraform | PASS | All three roots pass `terraform fmt -check`, `init -backend=false`, and `validate`. No remote backend access. |
| C — Packer | PASS (static) | Packer 1.16.3, Amazon plugin 1.3.3, `packer init`, `fmt -check`, `validate`. Hosted validate used a syntax-valid synthetic AMI ID; it does not assert that the AMI exists in AWS. No build. |
| D — Static analysis | PASS | ShellCheck and `bash -n` across all 4 shell files; TFLint 0.66.0; Checkov 219 passed / 0 failed / 27 documented skips. |
| E — PG17 integration | PASS (hosted Linux) | Graceful and SIGKILL/WAL-recovery scenarios, online `pg_amcheck`, standalone row-stream SHA/sequence verification, offline `pg_checksums` (0 bad checksums), container/network/volume teardown. |
| F — GitHub CI | PASS at the last completed baseline `af48763e669f9464f5dd9ef2eb7c1789783f7722` in [Run #186](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52064842083). The expanded afternoon owner pack and companion worksheets were added afterward and are subject to exact-head CI. |
| G — Principal Review Board | NOT APPROVED | Six independent reviewers have not submitted signed Scorecard A grades; Scorecard B requires live AWS evidence. |

Hosted runner results are not represented as execution on the user's Windows workstation. No live AWS operational claim (RTO, RPO, or zero orphans) is made.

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
├── scripts/                     # Harness, audit/teardown tooling, and one-command Windows Phase 1 runner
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
└── tests/                       # 173 offline unit, integration, security and cross-runtime tests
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

The hosted Linux workflow has passed, but the designated Windows workstation has **not** yet run Gates A–E. At final handoff, use the consolidated runner from the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_phase1_windows.ps1
```

Machine prerequisites: Git for Windows (including Bash), Python Launcher with Python 3.12, Docker Desktop using Linux containers, and network access to download the pinned packages and container image. The runner provisions Terraform 1.10.5, Packer 1.16.3, ShellCheck 0.10.0, TFLint 0.66.0 and Checkov 3.2.389 into ignored repository-local environments; it does not install global tools or call AWS.

The script executes the local checks in order, saves a JSON report and transcript beneath `artifacts/phase-1-windows/run-<UTC timestamp>/`, and stops at the first failure. It uses a unique local Compose project and only cleans that project after proving its containers, volumes, networks and unique API-image tag were absent before start. It never runs the AWS CLI; the AWS CLI installer archive is downloaded only to verify its SHA-256.

The PostgreSQL 17 exercise proves local Docker-volume graceful and forced-crash/WAL recovery. It does **not** simulate or prove AWS EBS multi-volume snapshot recovery, Nitro NVMe mapping, AWS Object Lock retention, or live teardown.

## Remaining human gates

1. Run the one-command Windows Phase 1 procedure above at the final implementation handoff. Gates A–E remain NOT RUN on the workstation until the generated report is reviewed; hosted Linux CI is not a substitute.
2. Resolve and pin a real AL2023 ARM64 source AMI ID for `ap-south-1` only after explicit approval for the required AWS Systems Manager/EC2 reads. Hosted Packer validation uses a synthetic AMI ID and does not verify regional AMI existence.
3. Obtain six independent signed Scorecard A reviews; each actual reviewer must score above 9.2/10. Scorecard B remains separate and requires a separately authorized live AWS drill.
4. Do not deploy, build an AMI, call AWS control-plane APIs or run a live EBS drill until Design Freeze, cost/security review and separate explicit owner authorization.

## Documentation

- [`docs/phased-execution-plan.md`](docs/phased-execution-plan.md) — authoritative phase sequence, acceptance criteria, weighted completion and safety gates
- [`docs/windows-phase1-toolchain.md`](docs/windows-phase1-toolchain.md) — one-command Windows runner, pinned toolchain and local safety contract
- [`docs/final-owner-handoff.md`](docs/final-owner-handoff.md) — final clean-clone procedure, workstation prerequisites, single run command and required outputs

- [`BUILD_REPORT.md`](BUILD_REPORT.md) — latest exact-head checks, gate status and safety boundary
- [`docs/rc5-defect-ledger.md`](docs/rc5-defect-ledger.md) — RC4/RC5 findings, fixes and regression tests
- [`docs/jan20-execution-playbook.md`](docs/jan20-execution-playbook.md) — connected workstation checks and gated operator runbook
- [`docs/principal-review-board-scorecards.md`](docs/principal-review-board-scorecards.md) — independent six-role Scorecard A and Scorecard B template
- [`docs/architecture.md`](docs/architecture.md), [`docs/threat-model.md`](docs/threat-model.md), [`docs/cost-model.md`](docs/cost-model.md)
- [`docs/console-guide.md`](docs/console-guide.md), [`docs/runbook-teardown.md`](docs/runbook-teardown.md), and [`docs/adr/`](docs/adr/)