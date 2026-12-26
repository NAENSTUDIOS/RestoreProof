# RestoreProof — RC5 Workstation & Gated AWS Execution Playbook

**Target completion:** January 30, 2027  
**Region:** `ap-south-1` (Mumbai)  
**Preserved baseline:** `v6.2-Hardening-RC4`  
**Candidate:** `v6.2-Hardening-RC5` on `chatgpt/rc5-engineering`  
**Safety:** ₹0 additional AWS spend during engineering. No AWS API operations, deploy, Terraform apply/destroy, Packer build or live EBS drill without explicit human approval.

## Current status — 27 December 2026

- **Hosted Gate A — PASS:** `requirements.lock` and all three Terraform `.terraform.lock.hcl` files are committed. `python3 scripts/generate_lockfiles.py --strict` reports `all_present: true`, `all_valid: true`, including Packer artifact pins. The Packer template pins AWS CLI v2.44.5 ARM64 ZIP SHA-256 `6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b` and immutable PostgreSQL 17 digest `postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85`. Packer plugin is pinned using `required_plugins` and verified by `packer init`; Packer does not use `.packer.lock.hcl`.
- **Hosted Gate B — PASS:** Terraform format, `init -backend=false` and validation pass in all three roots.
- **Hosted Gate C — STATIC PASS:** Packer 1.16.3, Amazon plugin 1.3.3, `packer init`, `packer fmt -check`, and `packer validate` pass. CI downloads the official AWS CLI 2.44.5 ARM64 ZIP and confirms its SHA-256 matches the committed Packer default; the PostgreSQL image digest also matches its Packer default. The hosted check used a syntax-valid synthetic AMI ID and does not establish that a real AMI exists in `ap-south-1`; the real pinned source AMI ID remains an operator input. No build.
- **Hosted Gate D — PASS:** Bash syntax and ShellCheck on all four `.sh` files; Checkov 219 passed / 0 failed / 27 documented skips; TFLint 0.66.0 across all three roots.
- **Hosted Gate E — PASS (Ubuntu):** PostgreSQL 17 graceful and forced-crash/WAL recovery both passed with watermark 200/200, integrity `INTEGRITY_OK`, online `pg_amcheck`, row stream 1..200 and payload SHA-256 all verified, `pg_checksums` zero bad checksums, and containers/network/volumes removed.
- **Hosted Gate F — PASS:** GitHub Actions run `51998580813`, exact source/workflow commit `d6c1f98596e7ff3175ea08c5f138e61bb5ed8bc7`; 156 tests, 0 failures, 0 errors, 0 skipped.
- **Gate G — NOT APPROVED:** No six-role independent signed reviews or Design Freeze approval exist. Scorecard A and Scorecard B remain separate.
- **Windows workstation parity — NOT RUN HERE:** Hosted Linux evidence is not represented as execution on the user's PC. Follow Phase 1 below for workstation checks.
- **Live AWS — NOT RUN:** No live EBS snapshot/restore, Nitro NVMe mapping, S3 Object Lock write/retention verification against AWS, or live teardown audit has been executed.

## Phase 1 — designated Windows workstation checks (₹0; do not deploy)

Open PowerShell in the repository root and use the already committed locks:

### Gate A — verify supply-chain lockfiles

```powershell
py -m pip install --upgrade pip pip-tools
py scripts/generate_lockfiles.py --strict
```

Expected: exit `0`, `all_present: true`, `all_valid: true`. The files should already exist. Do not regenerate them unless strict validation finds a defect.

### Gate B — Terraform validate, without remote state or AWS

```powershell
$roots = @(
  "infra/bootstrap-oidc",
  "infra/evidence",
  "infra/cleanroom"
)
foreach ($root in $roots) {
  terraform -chdir=$root init -backend=false -input=false
  if ($LASTEXITCODE -ne 0) { throw "terraform init failed in $root" }
  terraform -chdir=$root validate
  if ($LASTEXITCODE -ne 0) { throw "terraform validate failed in $root" }
}
```

### Gate C — Packer init/validate only

First resolve and record a real AL2023 ARM64 AMI ID for `ap-south-1`, owner `137112412989`. AWS publishes `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64` as a regional latest-image parameter. Resolving it with AWS CLI is an AWS Systems Manager API read; do not perform that read until explicitly approved. Pin the returned AMI ID in the validation command rather than leaving a dynamic reference.

Download the pinned AWS CLI installer for the version defined in `packer/validator-ami.pkr.hcl`, calculate its SHA-256, and pass the real value:

```powershell
$awsCliVersion = "2.44.5"
$pinnedAwsCliSha256 = "6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b"
$postgresImage = "postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85"
$zip = Join-Path $env:TEMP "awscli-exe-linux-aarch64-$awsCliVersion.zip"
Invoke-WebRequest "https://awscli.amazonaws.com/awscli-exe-linux-aarch64-$awsCliVersion.zip" -OutFile $zip
$awsCliSha256 = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLowerInvariant()
if ($awsCliSha256 -ne $pinnedAwsCliSha256) { throw "AWS CLI archive digest differs from the committed Packer pin" }

packer init packer/validator-ami.pkr.hcl
packer fmt -check packer/validator-ami.pkr.hcl
packer validate `
  -var="source_ami_id=<pinned-ap-south-1-al2023-arm64-ami-id>" `
  -var="source_ami_owner=137112412989" `
  -var="aws_cli_version=$awsCliVersion" `
  -var="aws_cli_zip_sha256=$pinnedAwsCliSha256" `
  -var="postgres_image=$postgresImage" `
  packer/validator-ami.pkr.hcl
```

Acceptance: Packer validation succeeds with the real region-specific AMI ID, official owner, actual downloaded AWS CLI ZIP digest, and the immutable PostgreSQL digest. **Do not run `packer build`.**

### Gate D — Bash, ShellCheck, TFLint and Checkov

```powershell
Get-ChildItem -Recurse -Filter *.sh | ForEach-Object {
  bash -n $_.FullName
  if ($LASTEXITCODE -ne 0) { throw "bash -n failed: $($_.FullName)" }
  shellcheck -S warning $_.FullName
  if ($LASTEXITCODE -ne 0) { throw "ShellCheck failed: $($_.FullName)" }
}
tflint --chdir=infra/bootstrap-oidc
if ($LASTEXITCODE -ne 0) { throw "TFLint bootstrap failed" }
tflint --chdir=infra/evidence
if ($LASTEXITCODE -ne 0) { throw "TFLint evidence failed" }
tflint --chdir=infra/cleanroom
if ($LASTEXITCODE -ne 0) { throw "TFLint cleanroom failed" }
checkov -d infra/ --framework terraform --compact --quiet --soft-fail-on LOW
if ($LASTEXITCODE -ne 0) { throw "Checkov failed" }
```

### Gate E — Windows Docker Desktop PostgreSQL 17 recovery harness

Use Linux containers in Docker Desktop. This duplicates the already-green hosted Ubuntu integration on the designated Windows workstation:

```powershell
py scripts/preflight.py
docker compose up -d --build --wait db api
docker compose exec -T db bash /usr/local/bin/check_restoreproof_mounts.sh
py scripts/run_scenario.py graceful
py scripts/run_scenario.py crash --crash-after-seconds 3
py scripts/pg_checksums.py restored-db
docker compose --profile restore --profile tools down -v --remove-orphans
```

Acceptance for both scenarios: `INTEGRITY_OK`, expected/recovered watermark equal, `pg_amcheck_status=PASS`, `contiguous_rows_verified=true`, `payload_hashes_verified=true`, `payload_hash_mismatch_count=0`; offline checksum output `Bad checksums: 0`; cleanup removes local containers, network and volumes.

### Gate F — GitHub CI

Push the feature branch and verify the exact latest commit has both jobs green: `offline-verification` and `PostgreSQL 17 Graceful + Forced-Crash Recovery (Zero AWS)`. Keep PR #2 draft and unmerged until the owner explicitly decides otherwise.

## Phase 2 — six-role Principal Engineering Review Board (Gate G)

Do not invent or average scores. Obtain six independent written assessments of **Scorecard A — Design & Implementation Readiness**. Each role must score strictly above 9.2/10:

1. Senior AWS Cloud Engineer
2. Senior Solutions Architect
3. Senior DevOps Engineer
4. Senior SRE
5. Chief Cloud Security Lead
6. Technical Hiring Manager

Scorecard B — Live AWS Operational Readiness must be recorded separately and cannot be passed using local Docker recovery or static IaC checks. It needs the single authorized live drill, its evidence and teardown proof. Design Freeze requires every Scorecard A reviewer above 9.2 and Gates A–F genuinely passed; Board approval and owner approval must be recorded.

## Phase 3 — gated AWS execution runbook (human approval only)

> **Do not start this phase now.** It requires Design Freeze plus explicit owner authorization for AWS API calls and spend. No command below has been executed by this engineering agent.

1. Bootstrap GitHub OIDC and the dedicated S3 state bucket in `ap-south-1`; use local state for the one-time bootstrap root, then migrate to S3 with `use_lockfile=true`. Preserve separate state keys for bootstrap, evidence and cleanroom.
2. Create the `aws-ephemeral-plan` and `aws-ephemeral-drill` GitHub environments. Use separate read-only Plan and approval-gated Apply IAM roles. Require owner approval for the drill environment.
3. Create the S3 Object Lock evidence vault with governance retention and VPCE-only write access. Verify bucket versioning, Object Lock configuration and retention policy.
4. Build the AL2023 ARM64 validator AMI with the pinned source AMI ID/owner, AWS CLI version/ZIP SHA-256, PostgreSQL immutable digest and committed Git SHA. Do this only after a bounded cost estimate and explicit approval.
5. Run exactly one Step Functions Standard cleanroom drill. Capture snapshot IDs, restore assertions, independent timings, S3 object VersionId, canonical digest and future Object Lock retention.
6. Verify the evidence JSON and detached signature; export the PDF audit dossier.
7. Immediately destroy only the ephemeral cleanroom Terraform stack. Preserve the OIDC/evidence vault state.
8. Run `py scripts/teardown_audit.py --live --include-untagged --region ap-south-1 --project RestoreProof`. Accept a zero-orphan claim only if every resource class was successfully inventoried and `teardown_clean: true`.
9. Retain the signed evidence dossier, teardown output and cost report; then close the operational review.

### Cost controls

- Keep the drill single-run and time-bounded; no always-on NAT Gateway, EKS, OpenSearch, RDS or ARC.
- Use the private VPC with no NAT/IGW; allow only required SSM interface endpoints and the S3 Gateway endpoint.
- Confirm budgets, resource retention exceptions, EBS/snapshot volume counts, S3 object retention and AMI teardown behavior before approval.
- Destroy ephemeral resources immediately after evidence verification; do not destroy the long-lived evidence vault or its state.

## Current safety state

At the last exact-head green run, no AWS credentials/APIs, Terraform apply/destroy, Packer build, live EBS snapshot/restore or AWS spend were used. Design Freeze and live operational readiness remain not approved.