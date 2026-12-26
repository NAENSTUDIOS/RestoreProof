# RestoreProof — Connected Workstation & Gated AWS Execution Playbook (`v6.2-Hardening-RC5` candidate; RC4 preserved baseline)

This playbook takes `RestoreProof-v6.2-Hardening-RC4.zip` from an offline-verified release candidate through **Connected Workstation Gates A–G**, **Design Freeze**, and (only after explicit authorization) the gated `ap-south-1` AWS drill. Target portfolio completion date: **January 30, 2027**.

## Current gate status (December 26, 2026)

- **Hosted Gate F — PASS:** GitHub Actions run `51981933263` passed the 141-test suite, structural and custom IaC audits, ShellCheck, Terraform format/validation across three roots, Checkov (219 passed, 0 failed, 27 documented skips), and TFLint 0.66.0 across all three roots.
- **Connected workstation Gates A–E — OPEN:** Generate and commit strict Python/Terraform lockfiles; run local Terraform/Packer validation and linters; perform the Docker Compose PostgreSQL 17 graceful/crash-recovery drill with evidence.
- **Gate G — NOT APPROVED:** No Design Freeze or AWS deployment authorization has been granted.
- **Safety:** No AWS API calls, credentials, apply/destroy, Packer build, or live recovery drill were performed during hosted CI.


## Phase 1: Connected Workstation Validation (Gates A–E — ₹0, Zero AWS)

1. **Extract & Install Local Python Dependencies:**
   ```powershell
   Expand-Archive RestoreProof-v6.2-Hardening-RC4.zip -DestinationPath .
   cd RestoreProof
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt pip-tools reportlab
   ```
2. **Gate A — Generate & Verify Supply-Chain Lockfiles:**
   ```powershell
   py scripts/generate_lockfiles.py --apply
   py scripts/generate_lockfiles.py --strict
   ```
   Confirm exit `0` with `"all_present": true` and `"all_valid": true` (`requirements.lock` with `--hash=sha256:`, all 3 `.terraform.lock.hcl` files with AWS provider hashes, and the exact Amazon plugin `source` and `version` pin in `packer/validator-ami.pkr.hcl` (Packer plugin initialization is checked with `packer init`; no Terraform-style `.packer.lock.hcl` is used)).
3. **Gates B–D — Real IaC, Packer & Shell Tooling Validation:**
   ```powershell
   for d in infra/bootstrap-oidc infra/evidence infra/cleanroom; do
     (cd "$d" && terraform init -backend=false && terraform validate)
   done
   packer init packer/validator-ami.pkr.hcl
   shellcheck scripts/restoreproof_validate.sh scripts/check_mounts.sh db/init/010_roles_and_schema.sh
   tflint --recursive
   checkov -d infra/
   ```
4. **Offline Suite Parity Check:**
   ```powershell
   py -m compileall -q app scripts lambdas tests
   py scripts/structural_audit.py
   py scripts/iac_policy_audit.py
   py -m unittest discover -s tests -p "test_*.py" -v
   ```
   Confirm **29/29** ASL states reachable, **24/24** IaC policy checks passing, and **141/141** unit/regression tests passing.
5. **Gate E — Local Docker Compose PostgreSQL 17 Crash-Recovery Harness:**
   ```powershell
   .\scripts\run_local_demo.ps1
   ```
   Confirm graceful and forced-crash recovery pass, `pg_checksums` exits `0`, and `docker compose --profile restore --profile tools down -v` cleans local volumes.

## Phase 2: GitHub CI Verification (Gate F — ₹0, Zero AWS)

1. Push the repository with `requirements.lock`, all 3 `.terraform.lock.hcl` files, and the exact Amazon plugin `source` and `version` pin in `packer/validator-ami.pkr.hcl` to GitHub.
2. Verify `.github/workflows/ci.yml` passes all automated gates: **141+ tests**, **24/24 Policy-as-Code**, **29/29 Structural ASL Graph**, **ShellCheck**, **Terraform Validate**, **Checkov**, and **TFLint**.

## Phase 3: Gated AWS Drill (`ap-south-1` Mumbai — Only After Design Freeze Approval)

> **Authorization Gate:** Do NOT run Phase 3 until Connected Workstation Gates A–G pass and the six-role Principal Engineering Review Board approves Design Freeze.

1. **One-Time OIDC & Remote State Bootstrap (`infra/bootstrap-oidc/`):**
   ```powershell
   cd infra/bootstrap-oidc
   terraform init
   terraform apply -var="github_repo=<your-github-user>/RestoreProof" -var="tf_state_bucket_name=<unique-state-bucket>"
   ```
   Copy `tf_state_bucket`, `aws_terraform_plan_role_arn`, and `aws_terraform_apply_role_arn` into GitHub Repository Variables.
2. **Create Two GitHub Environments:**
   - `aws-ephemeral-plan` (read-only Plan role)
   - `aws-ephemeral-drill` (**Required Reviewers: yourself**; gated Apply/Destroy role)
3. **Build the Validator AMI with Pinned Source AMI, Owner, AWS CLI SHA-256 & PG17 Digest:**
   ```powershell
   docker buildx imagetools inspect postgres:17-bookworm --format "{{.Manifest.Digest}}"
   packer init packer/validator-ami.pkr.hcl
   packer build `
     -var="source_ami_id=ami-<pinned-al2023-arm64>" `
     -var="source_ami_owner=137112412989" `
     -var="aws_cli_zip_sha256=<verified-64-hex>" `
     -var="postgres_image=postgres:17-bookworm@sha256:<64-hex-digest>" `
     packer/validator-ami.pkr.hcl
   ```
4. **Run the Gated Drill via `ephemeral-ops.yml` & Verify Zero-Orphan Teardown:**
   - Trigger `plan` → review diff → trigger `apply` (approve in `aws-ephemeral-drill`) → execute Step Functions drill → download `restoreproof.evidence.v1` JSON from S3 Object Lock.
   - Verify evidence and immediately destroy the ephemeral cleanroom stack, then confirm zero orphans:
     ```powershell
     py scripts/verify_evidence.py artifacts/live_run.json
     py scripts/teardown_audit.py --live --include-untagged --region ap-south-1 --project RestoreProof
     ```
     Confirm exit code `0` (`"teardown_clean": true`).
