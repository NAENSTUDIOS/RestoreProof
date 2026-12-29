# RestoreProof — RC5 Workstation & Gated AWS Execution Playbook

**Target completion:** January 30, 2027  
**Region:** `ap-south-1` (Mumbai)  
**Preserved baseline:** `v6.2-Hardening-RC4`  
**Candidate:** `v6.2-Hardening-RC5` on `chatgpt/rc5-engineering`  
**Safety:** ₹0 additional AWS spend during engineering. No AWS API operations, deploy, Terraform apply/destroy, Packer build or live EBS drill without explicit human approval. The consolidated owner sequence is [`afternoon-execution-pack.md`](afternoon-execution-pack.md); reviewer and Phase 4 approval materials are [`scorecard-a-reviewer-brief.md`](scorecard-a-reviewer-brief.md) and [`phase4-cost-authorization-worksheet.md`](phase4-cost-authorization-worksheet.md).

## Current status — 27 December 2026

- **Hosted Gate A — PASS:** `requirements.lock` and all three Terraform `.terraform.lock.hcl` files are committed. `python3 scripts/generate_lockfiles.py --strict` reports `all_present: true`, `all_valid: true`, including Packer artifact pins. The Packer template pins AWS CLI v2.44.5 ARM64 ZIP SHA-256 `6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b` and immutable PostgreSQL 17 digest `postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85`. Packer plugin is pinned using `required_plugins` and verified by `packer init`; Packer does not use `.packer.lock.hcl`.
- **Hosted Gate B — PASS:** Terraform format, `init -backend=false` and validation pass in all three roots.
- **Hosted Gate C — STATIC PASS:** Packer 1.16.3, Amazon plugin 1.3.3, `packer init`, `packer fmt -check`, and `packer validate` pass. CI downloads the official AWS CLI 2.44.5 ARM64 ZIP and confirms its SHA-256 matches the committed Packer default; the PostgreSQL image digest also matches its Packer default. The hosted check used a syntax-valid synthetic AMI ID and does not establish that a real AMI exists in `ap-south-1`; the real pinned source AMI ID remains an operator input. No build.
- **Hosted Gate D — PASS:** Bash syntax and ShellCheck on all four `.sh` files; Checkov 219 passed / 0 failed / 27 documented skips; TFLint 0.66.0 across all three roots.
- **Hosted Gate E — PASS (Ubuntu):** PostgreSQL 17 graceful and forced-crash/WAL recovery both passed with watermark 200/200, integrity `INTEGRITY_OK`, online `pg_amcheck`, row stream 1..200 and payload SHA-256 all verified, `pg_checksums` zero bad checksums, and containers/network/volumes removed.
- **Hosted Gate F — PASS at the last completed expanded baseline:** [Run #186](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52064842083) completed successfully on `af48763e669f9464f5dd9ef2eb7c1789783f7722`; both jobs passed. The offline suite passed 173 tests with 0 failures, 0 errors and 0 skips; PowerShell parsing, runner safety contract, Terraform, Packer static validation, Checkov, TFLint, ShellCheck, strict locks and hosted PostgreSQL 17 graceful/forced-crash recovery all passed. The new owner execution pack has its own exact-head CI run pending.
- **Gate G — NOT APPROVED:** No six-role independent signed reviews or Design Freeze approval exist. Scorecard A and Scorecard B remain separate.
- **Windows workstation parity — NOT RUN:** Hosted Linux evidence is not represented as execution on the owner's PC. The owner requested that all local execution be deferred until the final consolidated handoff.
- **Live AWS — NOT RUN:** No live EBS snapshot/restore, Nitro NVMe mapping, S3 Object Lock write/retention verification against AWS, or live teardown audit has been executed.

## Owner execution schedule

The current afternoon operator sequence is in [`afternoon-execution-pack.md`](afternoon-execution-pack.md). Follow that document for the ordered owner procedure; the older phase fragments below remain technical context.

The owner has directed that no terminal commands or workstation gates be run during this preparation stage. ChatGPT will complete repository-side engineering, tests, documentation and hosted verification before giving one consolidated implementation procedure. The Phase 1 commands below are retained for that final handoff.

This deferral does not waive the Windows gates. Gates A–E remain unverified on the designated workstation until the owner actually runs them and records the output.

## Phase 1 — designated Windows workstation checks (₹0; do not deploy)

Use the single consolidated runner documented in [the Phase 1 execution record](phase-1-workstation-execution-record.md). At final handoff, run `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_phase1_windows.ps1` from the RestoreProof repository root. It requires Git for Windows, Python Launcher 3.12 and local Docker Desktop; it provisions checksum-pinned Terraform/Packer/ShellCheck/TFLint binaries and isolated Python/Checkov environments. It fast-forwards only a clean engineering branch and verifies local HEAD equals the fetched remote head. It executes Gates A–E in order, uses only a local Docker daemon, and only authorizes cleanup after both the generated Compose project and its unique API image tag are proven absent before startup. It saves JSON evidence and a transcript under a timestamped `artifacts/phase-1-windows/` run folder.

Do not run the legacy individual gate fragments below; the runner is the authoritative one-session procedure. The gates are still pending until real Windows outputs are recorded.


## Phase 2 — real regional AMI pin and Packer validation (explicit AWS-read approval required)

This phase is separate from the offline workstation checks above. **Do not run these AWS CLI reads until the owner explicitly approves them.**

After approval, in PowerShell:

```powershell
$region = "ap-south-1"
$parameter = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
$sourceAmiId = aws ssm get-parameter --name $parameter --region $region --query "Parameter.Value" --output text
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($sourceAmiId)) { throw "Could not resolve the regional AL2023 ARM64 AMI" }

$image = aws ec2 describe-images --image-ids $sourceAmiId --region $region --query "Images[0].{ImageId:ImageId,OwnerId:OwnerId,Architecture:Architecture,Name:Name,State:State}" --output json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "Could not verify the regional AMI" }
if ($image.OwnerId -ne "137112412989" -or $image.Architecture -ne "arm64" -or $image.State -ne "available") { throw "AMI owner, architecture or state is not acceptable" }
$image | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 .\artifacts\regional-ami-verification.json

packer validate `
  -var="source_ami_id=$sourceAmiId" `
  -var="source_ami_owner=137112412989" `
  -var="aws_cli_version=2.44.5" `
  -var="aws_cli_zip_sha256=6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b" `
  -var="postgres_image=postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85" `
  packer/validator-ami.pkr.hcl
```

Record the source parameter, AMI ID, owner, architecture, image name, state, region and lookup time. Commit the verified non-secret AMI record and validation evidence on the feature branch. Do **not** run `packer build`.

Acceptance: the regional AMI is available, ARM64, owned by `137112412989`, pinned in the phase evidence, and Packer static validation succeeds with that real ID. If approval is absent or the image fails any check, this phase remains BLOCKED; never guess an AMI ID.

## Phase 3 — six-role Principal Engineering Review Board (Gate G)

Do not invent or average scores. Obtain six independent written assessments of **Scorecard A — Design & Implementation Readiness**. Each role must score strictly above 9.2/10:

1. Senior AWS Cloud Engineer
2. Senior Solutions Architect
3. Senior DevOps Engineer
4. Senior SRE
5. Chief Cloud Security Lead
6. Technical Hiring Manager

Scorecard B — Live AWS Operational Readiness must be recorded separately and cannot be passed using local Docker recovery or static IaC checks. It needs the single authorized live drill, its evidence and teardown proof. Design Freeze requires every Scorecard A reviewer above 9.2 and Gates A–F genuinely passed; Board approval and owner approval must be recorded.

## Phase 4 — gated AWS execution runbook (human approval only)

The live AWS work inside this runbook is further controlled by Phases 4–7 in `docs/phased-execution-plan.md`; complete the cost/authorization gate before the first resource-changing action.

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