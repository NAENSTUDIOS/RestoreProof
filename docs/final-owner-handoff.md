# RestoreProof — Final Owner Handoff (Phase 1)

> For the complete afternoon sequence covering all seven remaining phases, start with [`afternoon-execution-pack.md`](afternoon-execution-pack.md). This file is the detailed Phase 1 workstation procedure only.

**Purpose:** one consolidated Windows workstation execution after repository-side engineering is complete.  
**Current implementation:** RC5 engineering branch `chatgpt/rc5-engineering`.  
**AWS region context:** `ap-south-1` (Mumbai).  
**AWS spend boundary:** ₹0 additional AWS spend.  
**Current Phase 1 state:** hosted CI is green; local Windows Gates A–E are still NOT RUN.

> **Timing:** This is the final operator procedure. No steps in this document need to be performed during the current engineering-preparation stage.

## 1. What this handoff does

The only owner-side action for Phase 1 is to prepare a clean Windows workstation, clone the dedicated engineering branch, and run the consolidated script once. The script:

- Verifies the working tree and requires the local commit to equal the fetched remote engineering-branch head.
- Creates isolated Python and Checkov environments. Both interpreters must be Python 3.12; an incomplete or wrong-version environment is preserved under ignored `.tools/preserved-environments/` and recreated.
- Sets `PACKER_PLUGIN_PATH` to ignored `.tools/packer-plugins/` while Packer initializes its template-pinned plugin, then restores the original process environment value.
- Downloads and verifies the pinned Terraform, Packer, ShellCheck and TFLint Windows tools into ignored repository-local folders.
- Runs Gates A–E in order: offline test/audit, Terraform, Packer static validation, linters/security scanning, and local PostgreSQL 17 recovery.
- Writes a JSON report, transcript and scenario evidence beneath a unique run folder.
- Performs only local Docker operations, scoped to a unique generated project and API-image tag.

It does **not** call AWS, read AWS credentials, run AWS CLI, access SSM/EC2/S3/STS, create AWS resources, run Terraform plan/apply/destroy, build a Packer AMI, or create EBS snapshots.

## 2. Windows prerequisites

Install these before the final run:

| Requirement | Minimum / mode | Source |
|---|---|---|
| Windows | Windows 10/11 x64 | Existing workstation |
| PowerShell | Windows PowerShell 5.1 or newer | Included with supported Windows |
| Git | Git for Windows, including Git Bash | https://git-scm.com/download/win |
| Python | Python Launcher with Python 3.12 installed | https://www.python.org/downloads/windows/ |
| Docker | Docker Desktop, Linux containers, Compose v2 | https://www.docker.com/products/docker-desktop/ |
| Internet | Access to GitHub, HashiCorp Releases, Python package index and Docker Hub | Required only for pinned downloads |

No global installation of Terraform, Packer, ShellCheck, TFLint or Checkov is required. The runner downloads pinned copies into ignored `.tools/` folders. No administrator shell is required for the documented Phase 1 operations, although Docker Desktop itself must be installed and started according to its installer.

Before the run, start Docker Desktop and confirm it is using Linux containers. The runner rejects remote Docker endpoints and Windows-container mode. Ensure local ports 8000 and 8001 are not occupied. Do not stop unrelated services automatically; the runner will fail closed if either port is already listening.

## 3. Clone the exact engineering branch

Use a new folder so existing local changes are not overwritten. Open PowerShell and run:

```powershell
git clone --branch chatgpt/rc5-engineering --single-branch https://github.com/NAENSTUDIOS/RestoreProof.git RestoreProof
Set-Location .\RestoreProof
git status --short --branch
```

The status must show the `chatgpt/rc5-engineering` branch with a clean working tree. Do not copy an existing `.venv`, `.tools`, Terraform state or local artifacts into this clean clone. The runner fetches the remote branch and performs a fast-forward-only update itself.

## 4. Run Phase 1 once

From the repository root, run this single command:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_phase1_windows.ps1
```

The script stops at the first failure. A nonzero exit code means Phase 1 is not complete. Do not bypass a failed gate or manually edit its report. Preserve the full transcript and JSON report for engineering remediation.

## 5. Keep these outputs

The runner creates a unique UTC-timestamped directory:

```text
artifacts/
└── phase-1-windows/
    └── run-<UTC timestamp>/
        ├── phase1-report.json
        ├── phase1-transcript.txt
        ├── scenario-results/
        │   ├── graceful-scenario-result.json
        │   ├── crash-scenario-result.json
        │   ├── graceful-rows.tsv
        │   ├── crash-rows.tsv
        │   ├── copied-cluster-state.json
        │   └── crash-writer-ack.json
        ├── prior-artifacts/
        └── ...
```

Some files appear only when the corresponding scenario reaches that stage. The script preserves pre-existing root scenario artifacts and restores them after the run. The new report/transcript and scenario copies are ignored by Git and are not auto-committed.

The final review needs the JSON report, the transcript, and generated scenario evidence. Inspect the transcript for accidental sensitive values before sharing it. The test passwords are random local throwaways; do not add AWS keys, personal credentials or account secrets to the repository or transcript.

## 6. Phase 1 acceptance

Phase 1 closes only when all of the following are true:

1. The report records exactly one PASS for each local Gate A, B, C, D and E.
2. Gate E reports verified cleanup for this run's unique containers, networks, named volumes and API image tag.
3. The runner JSON says all local Gates A–E passed.
4. The recorded `commit_sha` and `remote_head_sha` match.
5. GitHub Actions Gate F passes on that exact report commit.
6. The transcript and JSON report have been reviewed and linked in the phase evidence record.

Hosted Linux CI is supporting evidence and cannot substitute for a Windows workstation run. Until this acceptance is met, Phase 1 remains IN PROGRESS and its 5 points are not awarded.

## 7. What is deliberately not included

Phase 1 uses a synthetic AMI ID only for static Packer validation. It does not look up a real Mumbai AMI. The following are later, separately gated activities:

- Phase 2: explicit approval for the AWS Systems Manager public-parameter and EC2 image reads required to identify and pin a real AL2023 ARM64 AMI in `ap-south-1`.
- Phase 3: six independent human Scorecard A reviewers and owner Design Freeze approval.
- Phases 4–7: a separate cost/security review and explicit approval before any AWS resource changes or live EBS restore drill.

Do not run `aws configure`, set AWS credentials for this Phase 1 procedure, execute AWS CLI commands, or deploy anything. The final handoff does not authorize live AWS activity.
