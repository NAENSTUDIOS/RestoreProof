# RestoreProof — Phase 1 Workstation Execution Record

**Phase:** 1 — Designated Windows workstation parity  
**Status:** IN PROGRESS — owner execution deferred until final consolidated handoff; workstation evidence pending  
**Opened:** 27 December 2026  
**Region context:** ap-south-1 (Mumbai); no AWS operations in this phase  
**Repository:** NAENSTUDIOS/RestoreProof  
**Branch:** `chatgpt/rc5-engineering`  
**Baseline code candidate:** `833aa4317ee247a6ef2fa310952c06f18f9be362`  
**Current branch head when Phase 1 opened:** `8c5a67ba3b50378e673ee3d772099d7d940b852f`  
**Hosted CI prerequisite:** [Run #145](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52004270352) — SUCCESS on the exact branch head at phase opening (`8c5a67ba3b50378e673ee3d772099d7d940b852f`); both jobs passed.

## Scope and safety boundary

This phase validates repository reproducibility on the designated Windows workstation. It is restricted to local tooling, offline Terraform initialization/validation, Packer static validation, local Docker PostgreSQL recovery, and GitHub-hosted CI.

- No AWS CLI identity, SSM, EC2, S3, STS or other AWS control-plane API calls.
- No Terraform apply or destroy.
- No Packer build or AMI creation.
- No AWS deployment, EBS snapshots, live restore or AWS spending.
- Packer's AWS CLI installer ZIP download is a vendor software download only; it does not invoke AWS APIs.
- Docker cleanup removes only RestoreProof Compose project containers, network and named volumes. Confirm the Compose project is the RestoreProof checkout before running the cleanup command.

## Gate checklist

A blank result is NOT RUN. Hosted Linux evidence must not be copied into a workstation result.

| Gate | Workstation scope | Status | Evidence |
|---|---|---|---|
| A | Strict Python/Terraform/Packer lock inventory | NOT RUN | Pending terminal output |
| B | Terraform fmt and init-backend=false/validate for all 3 roots | NOT RUN | Pending terminal output |
| C | Packer 1.16.3 init/fmt/static validate; pinned AWS CLI ZIP SHA-256; immutable PostgreSQL image digest | NOT RUN | Pending terminal output |
| D | Bash syntax, ShellCheck, TFLint x3, Checkov | NOT RUN | Pending terminal output |
| E | Docker Desktop PostgreSQL 17 graceful + forced-crash recovery, row parity, pg_amcheck, pg_checksums, cleanup | NOT RUN | Pending terminal output |
| F | Exact-head GitHub CI on the branch after any workstation-driven fixes | PASS AT PHASE OPENING — Run #145 on `8c5a67ba3b50378e673ee3d772099d7d940b852f`; re-check after any new commit | [Run #145](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52004270352) |

## Owner execution timing

The owner has explicitly requested that no workstation commands be run during this engineering-preparation stage. All local execution is deferred until the final consolidated implementation handoff. ChatGPT will complete repository-side work and hosted verification first.

This does not change the gate criteria: Gates A–E remain **NOT RUN on the designated Windows workstation**. Hosted Linux results are supporting evidence only and must not be copied into the workstation evidence fields.

## Execution order

The PowerShell procedure below is retained for the final owner execution window; it is not an instruction to run the gates now. At handoff, run from the repository root on the designated Windows machine. Record tool versions first, then execute A → B → C → D → E. Stop at the first failed gate and preserve its full error output; do not skip ahead or hide failures.

### Initial identity and environment capture

```powershell
git status --short --branch
git rev-parse HEAD
git branch --show-current
py --version
terraform version
packer version
docker version
docker compose version
```

Expected branch: `chatgpt/rc5-engineering`. Record the actual HEAD. Do not switch branches or pull during an active test run.

### Gate A — strict lock inventory

```powershell
py scripts/generate_lockfiles.py --strict
if ($LASTEXITCODE -ne 0) { throw "Gate A failed" }
```

Acceptance: exit code 0, `all_present: true`, `all_valid: true`. Do not regenerate locks merely to remove a warning.

### Gate B — Terraform, offline only

```powershell
terraform fmt -check -recursive infra/
if ($LASTEXITCODE -ne 0) { throw "Terraform fmt check failed" }

$roots = @("infra/bootstrap-oidc", "infra/evidence", "infra/cleanroom")
foreach ($root in $roots) {
  terraform -chdir=$root init -backend=false -input=false
  if ($LASTEXITCODE -ne 0) { throw "Terraform init failed in $root" }
  terraform -chdir=$root validate
  if ($LASTEXITCODE -ne 0) { throw "Terraform validate failed in $root" }
}
```

Acceptance: all three roots validate. The `-backend=false` flag must remain present; do not run `terraform plan`, `apply` or `destroy`.

### Gate C — Packer static validation only

Use the placeholder AMI input below. It tests template syntax and variable contracts only; it does not establish that the AMI exists.

```powershell
$awsCliVersion = "2.44.5"
$pinnedAwsCliSha256 = "6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b"
$postgresImage = "postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85"
$zip = Join-Path $env:TEMP "awscli-exe-linux-aarch64-$awsCliVersion.zip"
Invoke-WebRequest "https://awscli.amazonaws.com/awscli-exe-linux-aarch64-$awsCliVersion.zip" -OutFile $zip
if ($LASTEXITCODE -ne 0) { throw "AWS CLI archive download failed" }
$awsCliSha256 = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLowerInvariant()
if ($awsCliSha256 -ne $pinnedAwsCliSha256) { throw "AWS CLI archive SHA-256 mismatch" }

packer init packer/validator-ami.pkr.hcl
if ($LASTEXITCODE -ne 0) { throw "Packer init failed" }
packer fmt -check packer/validator-ami.pkr.hcl
if ($LASTEXITCODE -ne 0) { throw "Packer fmt check failed" }
packer validate `
  -var="source_ami_id=ami-0123456789abcdef0" `
  -var="source_ami_owner=137112412989" `
  -var="aws_cli_version=$awsCliVersion" `
  -var="aws_cli_zip_sha256=$pinnedAwsCliSha256" `
  -var="postgres_image=$postgresImage" `
  packer/validator-ami.pkr.hcl
if ($LASTEXITCODE -ne 0) { throw "Packer validation failed" }
```

Acceptance: installer digest matches, plugin initializes, formatting and static validation pass. Do not run `packer build` or AWS CLI commands.

### Gate D — shell, security and lint checks

```powershell
$shFiles = Get-ChildItem -Recurse -Filter *.sh
foreach ($file in $shFiles) {
  bash -n $file.FullName
  if ($LASTEXITCODE -ne 0) { throw "bash -n failed: $($file.FullName)" }
  shellcheck -S warning $file.FullName
  if ($LASTEXITCODE -ne 0) { throw "ShellCheck failed: $($file.FullName)" }
}

foreach ($root in @("infra/bootstrap-oidc", "infra/evidence", "infra/cleanroom")) {
  tflint --chdir=$root
  if ($LASTEXITCODE -ne 0) { throw "TFLint failed: $root" }
}
checkov -d infra/ --framework terraform --compact --quiet --soft-fail-on LOW
if ($LASTEXITCODE -ne 0) { throw "Checkov failed" }
```

Acceptance: every command exits zero. Record Checkov skips and warnings; do not suppress new failures.

### Gate E — Docker Desktop PostgreSQL 17 recovery

First confirm Docker Desktop is running Linux containers and this checkout is the intended RestoreProof project. Then run:

```powershell
py scripts/preflight.py
if ($LASTEXITCODE -ne 0) { throw "Preflight failed" }

docker compose up -d --build --wait db api
if ($LASTEXITCODE -ne 0) { throw "Compose startup failed" }

docker compose exec -T db bash /usr/local/bin/check_restoreproof_mounts.sh
if ($LASTEXITCODE -ne 0) { throw "Mount validation failed" }

py scripts/run_scenario.py graceful
if ($LASTEXITCODE -ne 0) { throw "Graceful recovery scenario failed" }

py scripts/run_scenario.py crash --crash-after-seconds 3
if ($LASTEXITCODE -ne 0) { throw "Crash recovery scenario failed" }

py scripts/pg_checksums.py restored-db
if ($LASTEXITCODE -ne 0) { throw "Offline checksum verification failed" }

docker compose --profile restore --profile tools down -v --remove-orphans
if ($LASTEXITCODE -ne 0) { throw "RestoreProof Docker cleanup failed" }
```

Acceptance for both scenarios:
- `integrity = INTEGRITY_OK`
- Expected watermark equals recovered watermark
- `pg_amcheck_status = PASS`
- `contiguous_rows_verified = true`
- `payload_hashes_verified = true`
- `payload_hash_mismatch_count = 0`
- Offline checksum output: `Bad checksums: 0`
- RestoreProof containers, network and named volumes removed

If a scenario fails, capture diagnostics before cleanup, then preserve the failure output. Do not claim the gate passed.

### Evidence return format

Return the following items after execution:
1. Initial branch name and exact `git rev-parse HEAD`.
2. Tool versions.
3. Gate A output including `all_present` and `all_valid`.
4. Gate B output for each Terraform root.
5. Gate C archive SHA-256 and Packer outputs.
6. Gate D tool summaries, including Checkov counts.
7. Gate E graceful and crash scenario JSON summaries, checksum output and cleanup output.
8. Any full error output from failed gates.

Redact account IDs, access keys, tokens, secrets, private paths and personal information before sharing.

## Phase closure rule

Phase 1 remains IN PROGRESS until workstation Gates A–E have passed on the designated Windows machine and exact outputs have been reviewed. Gate F must be green on the latest resulting commit. A failure returns the affected gate to remediation; rerun the affected checks and exact-head CI before phase closure.

**Phase status at opening:** IN PROGRESS — no workstation gate has yet been credited.
