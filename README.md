# RestoreProof (`v6.2-Hardening-RC5` engineering candidate)

**RC4 baseline preserved:** `v6.2-Hardening-RC4`. **PostgreSQL 17 crash-consistent multi-volume EBS backup and private cleanroom restore assurance** for AWS `ap-south-1` (Mumbai). RC4 remains the preserved baseline; RC5 is maintained on the separate `chatgpt/rc5-engineering` branch.

> **Release status:** RC5 source hardening and the automatable hosted gates pass. The tested source-code candidate is `833aa4317ee247a6ef2fa310952c06f18f9be362`; its [Run #142](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52003518182) passed **158 tests with 0 failures/errors/skips; 29/29 ASL states reachable; 24/24 custom IaC policies; Checkov 219 passed / 0 failed / 27 documented skips; TFLint 0.66.0; ShellCheck all 4 shell scripts; Terraform fmt/validate all 3 roots; Packer 1.16.3 plugin init/fmt/static validate; the official AWS CLI 2.44.5 ARM64 ZIP SHA-256 pin; strict lockfiles; and hosted PostgreSQL 17 graceful/forced-crash recovery.** The current branch head is documentation-only commit `8c5a67ba3b50378e673ee3d772099d7d940b852f`; its [exact-head Run #145](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52004270352) also passed both jobs. Gate G remains NOT APPROVED. Windows workstation parity and the real pinned `ap-south-1` AMI input remain outstanding. No AWS APIs, credentials, live snapshots, Terraform apply/destroy, Packer build, or AWS spend were used. Target completion: **January 30, 2027**.

RestoreProof tests recoverability, not just backup existence. It verifies separated `PGDATA`/`PGWAL` storage boundaries, Nitro NVMe device resolution, contiguous row sequences and canonical SHA-256 payload integrity, online `pg_amcheck`, `pg_is_in_recovery()`, offline `pg_checksums --check`, strict Stage 1 and Stage 2 evidence schemas, Object Lock retention, immutable S3 evidence versions, durable S3 leases, two-factor orphan cleanup, and paginated regional/global teardown inventory.

## Verified hosted gate summary

| Gate | Hosted result | Boundary |
|---|---|---|
| A — Lockfiles | PASS | `requirements.lock` and all 3 Terraform provider lockfiles committed; strict checker reports `all_present: true`, `all_valid: true`, including `packer_artifact_pins: true`. Packer uses exact `required_plugins` + `packer init`, not `.packer.lock.hcl`. |
| B — Terraform | PASS | All three roots pass `terraform fmt -check`, `init -backend=false`, and `validate`. No remote backend access. |
| C — Packer | PASS (static) | Packer 1.16.3, Amazon plugin 1.3.3, `packer init`, `fmt -check`, `validate`. Hosted validate used a syntax-valid synthetic AMI ID; it does not assert that the AMI exists in AWS. No build. |
| D — Static analysis | PASS | ShellCheck and `bash -n` across all 4 shell files; TFLint 0.66.0; Checkov 219 passed / 0 failed / 27 documented skips. |
| E — PG17 integration | PASS (hosted Linux) | Graceful and SIGKILL/WAL-recovery scenarios, online `pg_amcheck`, standalone row-stream SHA/sequence verification, offline `pg_checksums` (0 bad checksums), container/network/volume teardown. |
| F — GitHub CI | PASS | Latest exact branch-head two-job workflow [Run #145](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52004270352); both jobs passed on `8c5a67ba3b50378e673ee3d772099d7d940b852f`. |
| G — Principal Review Board | NOT APPROVED | Six independent reviewers have not submitted signed Scorecard A grades; Scorecard B requires live AWS evidence. |

Hosted runner results are not represented as execution on the user's Windows workstation. No live AWS operational claim (RTO, RPO, or zero orphans) is made.

## Repository layout

```text
RestoreProof/
├── app/                         # FastAPI workload and deterministic watermark API
├── db/init/                     # PostgreSQL 17 roles and schema
├── schemas/                     # Strict SSM Stage 1 and orchestration-evidence Stage 2 schemas
├── scripts/                     # Local harness, row/evidence verifiers, lockfile, audit, teardown tooling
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
└── tests/                       # 158 offline unit, integration, security and cross-runtime tests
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

## Local PostgreSQL 17 recovery harness

The hosted CI has already run these scenarios successfully on Ubuntu. To repeat on your Windows workstation (requires Docker Desktop and Linux containers):

```powershell
py scripts/preflight.py
docker compose up -d --build --wait db api
docker compose exec -T db bash /usr/local/bin/check_restoreproof_mounts.sh
py scripts/run_scenario.py graceful
py scripts/run_scenario.py crash --crash-after-seconds 3
py scripts/pg_checksums.py restored-db
docker compose --profile restore --profile tools down -v --remove-orphans
```

The hosted test used the immutable image `postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85`; its results prove local Docker-volume crash/WAL recovery, not AWS EBS multi-volume snapshot recovery.

## Remaining human gates

1. Repeat hosted-passed Terraform, Packer and static checks on the designated Windows workstation.
2. Supply a real pinned AL2023 ARM64 source AMI ID for `ap-south-1` for operator-side Packer validation. The AWS CLI 2.44.5 SHA-256 and PostgreSQL 17 image digest are already pinned and checked by hosted CI. The CI Packer check is static and does not call EC2/SSM to discover or verify the AMI.
3. Obtain independent signed Scorecard A reviews from all six specified roles; each must score above 9.2/10. Scorecard B remains separate and cannot be completed without a separately authorized live AWS drill.
4. Do not deploy, build an AMI, call AWS control-plane APIs, or run a live EBS drill until explicit human authorization and Design Freeze approval.

## Documentation

- [`docs/phased-execution-plan.md`](docs/phased-execution-plan.md) — authoritative phase sequence, acceptance criteria, weighted completion and safety gates

- [`BUILD_REPORT.md`](BUILD_REPORT.md) — latest exact-head checks, gate status and safety boundary
- [`docs/rc5-defect-ledger.md`](docs/rc5-defect-ledger.md) — RC4/RC5 findings, fixes and regression tests
- [`docs/jan20-execution-playbook.md`](docs/jan20-execution-playbook.md) — connected workstation checks and gated operator runbook
- [`docs/principal-review-board-scorecards.md`](docs/principal-review-board-scorecards.md) — independent six-role Scorecard A and Scorecard B template
- [`docs/architecture.md`](docs/architecture.md), [`docs/threat-model.md`](docs/threat-model.md), [`docs/cost-model.md`](docs/cost-model.md)
- [`docs/console-guide.md`](docs/console-guide.md), [`docs/runbook-teardown.md`](docs/runbook-teardown.md), and [`docs/adr/`](docs/adr/)