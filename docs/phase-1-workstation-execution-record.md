# RestoreProof — Phase 1 Workstation Execution Record

**Phase:** 1 — Designated Windows workstation parity  
**Status:** IN PROGRESS — owner execution deferred until the final consolidated handoff; workstation evidence pending  
**Opened:** 27 December 2026  
**Region context:** ap-south-1 (Mumbai); no AWS operations in this phase  
**Repository:** NAENSTUDIOS/RestoreProof  
**Branch:** `chatgpt/rc5-engineering`  
**Source-code candidate:** `833aa4317ee247a6ef2fa310952c06f18f9be362`  
**Runner implementation revision:** `f3e29a00f85e80a1c123b8708c29727d744d0281`  
**Runner code CI:** Run [#181](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52063392345) — SUCCESS; both jobs passed, including the 173-test suite and PostgreSQL 17 recovery.  
**Latest completed exact-head CI before the expanded owner package:** Run [#186](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52064842083) — SUCCESS on `af48763e669f9464f5dd9ef2eb7c1789783f7722`; both jobs passed. The new owner-package documents require their own exact-head CI result.

## Owner execution timing

The owner has asked that no workstation commands or intermediate evidence submissions be requested during engineering preparation. All owner-side execution is deferred until one consolidated final handoff. The script below is being prepared for that single final session.

This scheduling change does not waive any acceptance criterion. **Gates A–E remain NOT RUN on the designated Windows workstation.** Hosted Linux results cannot be substituted for Windows evidence.

## One-command Phase 1 runner

The complete Phases 1–7 afternoon owner sequence is maintained in [`docs/afternoon-execution-pack.md`](afternoon-execution-pack.md). The Phase 1 Windows-only procedure remains in [`docs/final-owner-handoff.md`](final-owner-handoff.md). The detailed tool versions and local cleanup guarantees are in [`docs/windows-phase1-toolchain.md`](windows-phase1-toolchain.md).

At final handoff, from the RestoreProof repository on the Windows workstation, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_phase1_windows.ps1
```

The runner first verifies the repository and clean working tree, safely fetches and fast-forwards the dedicated engineering branch, and captures the exact commit. It then creates or reuses the repository-local `.venv` and separate `.tools/checkov-venv`, verifies that both use Python 3.12, installs project dependencies, and downloads checksum-pinned Terraform 1.10.5, Packer 1.16.3, ShellCheck 0.10.0 and TFLint 0.66.0 under ignored `.tools/`. It revalidates cached archives and re-extracts the executables before use. Incomplete environments and a mismatched Python minor version are preserved under ignored `.tools/preserved-environments/` before recreation. Packer plugin initialization is isolated to `.tools/packer-plugins/` and the environment is restored afterward. Git, the Python 3.12 launcher and Docker Desktop with Linux containers are the machine prerequisites.

The runner stops at the first failed gate. It uses a 48-bit random Compose project name, refuses remote Docker endpoints, and only authorizes project cleanup after positively verifying that the newly generated project has no pre-existing containers, volumes or networks. It creates:
- `artifacts/phase-1-windows/run-<UTC timestamp>/phase1-report.json`
- `artifacts/phase-1-windows/run-<UTC timestamp>/phase1-transcript.txt`
- Scenario JSON/TSV summaries in the same run directory under `scenario-results/`

Scenario-level JSON evidence is also written beneath `artifacts/`. These outputs are ignored by Git and are not committed automatically.

## Gate checklist and acceptance

| Gate | Scope | Current workstation status | Acceptance |
|---|---|---|---|
| A | Python compilation, 173 offline tests, structural/IaC audits, synthetic evidence/tamper checks, strict lock inventory | NOT RUN | Every command exits zero; tampered forged-PASS fixture returns the expected nonzero status 3; lock report says `all_present: true` and `all_valid: true`. |
| B | Terraform fmt and backend-free init/validate of all three roots | NOT RUN | `infra/bootstrap-oidc`, `infra/evidence`, and `infra/cleanroom` all validate with `-backend=false`. |
| C | Packer 1.16.3 init/fmt/static validate, official AWS CLI ARM64 ZIP digest | NOT RUN | Official installer digest matches `6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b`; Packer static validation passes with a synthetic AMI ID only. |
| D | Bash syntax, ShellCheck, TFLint x3, Checkov | NOT RUN | All commands exit zero; Checkov 3.2.389, TFLint 0.66.0. |
| E | Docker Desktop PG17 graceful + forced-crash/WAL recovery, row parity, pg_amcheck, pg_checksums and cleanup | NOT RUN | Both scenarios report `INTEGRITY_OK`, a recovered watermark at or above the highest acknowledged write watermark, pg_amcheck PASS, contiguous rows, payload hash pass and zero mismatches; `pg_checksums` says `Bad checksums: 0`; unique Compose containers, network and named volumes are absent after cleanup. |
| F | Exact-head GitHub Actions | PASS — Run #186 on `af48763e669f9464f5dd9ef2eb7c1789783f7722` before the expanded owner-package additions | Both hosted jobs passed on that exact commit. The newest branch head must have its own green exact-head run. |

## Toolchain and local side effects

Machine prerequisites: Git for Windows (including Git Bash), Python Launcher with Python 3.12, Docker Desktop using Linux containers with Compose v2, PowerShell and network access to download pinned tool archives, Python packages, Terraform providers, the Packer Amazon plugin, and the immutable PostgreSQL image.

The runner installs project dependencies in the ignored repository-local `.venv`, Checkov 3.2.389 in a separate ignored `.tools/checkov-venv`, and checksum-pinned Terraform 1.10.5, Packer 1.16.3, ShellCheck 0.10.0 and TFLint 0.66.0 under `.tools/bin`. Downloaded archives are cached in `.tools/cache`, hash-checked on every run and re-extracted before use. No global tools or system PATH entries are modified.

It downloads the official AWS CLI ARM64 installer ZIP solely to verify its pinned SHA-256; it does not execute the AWS CLI. Terraform initialization is backend-free and lockfile-readonly; it downloads providers only. Packer does `init`, `fmt -check` and static `validate` with a synthetic AMI ID only; no image build. Docker uses a local endpoint and an internal Compose network. It does not run a global Docker prune; the base PostgreSQL image and build cache may remain locally to avoid deleting shared caches.

For Docker, the runner generates a unique Compose project name and throwaway local passwords, inventories that project's containers/volumes/networks before startup, and removes only that exact project in `finally`. It restores its process environment variables afterward. It does not use the default `restoreproof` Compose project and will not delete another checkout's named volumes.

## Strict no-AWS boundary

- No AWS CLI command, AWS SDK request, AWS credential lookup, SSM/EC2/S3/STS API call, or live AWS operation.
- No Terraform plan, apply, or destroy.
- No Packer build or AMI creation.
- No EBS snapshot/restore and no cloud spend.
- The synthetic AMI ID used for static Packer validation is not a real AMI lookup or existence check.

## Phase closure

Phase 1 remains IN PROGRESS until Gates A–E have passed on the designated Windows workstation and the report/transcript have been reviewed. Gate F must pass on the exact commit recorded in `phase1-report.json`. Any workstation-driven source change requires the relevant local gates and exact-head CI to run again.

**Credited Phase 1 points:** 0/5 until all exit criteria are satisfied.
