# RestoreProof — Afternoon Owner Execution Pack

**Prepared:** 27 December 2026  
**Repository:** NAENSTUDIOS/RestoreProof  
**Branch:** chatgpt/rc5-engineering  
**Region:** ap-south-1 (Mumbai)  
**Project state before this pack:** 65/100  
**AWS spend boundary:** ₹0 additional out-of-pocket spend; this document does not authorize AWS changes.

## Read this first

This is the single operator-facing sequence for the afternoon session. It consolidates Phases 1–7 without pretending they can all be completed in one sitting.

**The afternoon's first objective is Phase 1 only:** run the prepared Windows workstation verification exactly once and retain its complete report. Phase 2 is a separate, read-only AWS lookup and requires your explicit approval before any AWS CLI call. Phase 3 requires six real independent reviewers. Phases 4–7 require independent approval, confirmed funding, and live AWS actions. Do not skip a dependency to try to reach 100/100 faster.

No AWS credentials, profiles, CLI calls, SDK calls, Terraform plan/apply/destroy, Packer build, snapshots, restores, or chargeable resources are needed for Phase 1.

## Verified preparation baseline

- Engineering branch: chatgpt/rc5-engineering.
- Documentation refresh exact-head CI: [Run #186](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52064842083), success; both offline-verification and PostgreSQL 17 Graceful + Forced-Crash Recovery (Zero AWS) jobs passed.
- Run #186 was executed on branch head af48763e669f9464f5dd9ef2eb7c1789783f7722.
- Hosted offline suite: 173 tests, zero failures, zero errors, zero skips.
- Hosted PostgreSQL 17 graceful and forced-crash/WAL recovery: passed with row-integrity verification and local cleanup.
- PR #2 remains open, draft and unmerged. No automatic merge is authorized.
- This hosted evidence does not count as Windows execution or a live AWS restore.

Always use the newest branch head and its exact-head successful CI run. If the branch has advanced since this document's preparation commit, clone/fetch the current head and use its current CI run instead.

---

## Session A — Phase 1: Windows workstation parity (5 points)

### A1. Workstation prerequisites

Use Windows 10/11 x64 with:

- Windows PowerShell 5.1 or newer.
- Git for Windows with Git Bash.
- Python Launcher and Python 3.12.
- Docker Desktop configured for Linux containers, with Compose v2.
- Network access to GitHub, HashiCorp release downloads, the Python package index and Docker Hub.
- Local ports 8000 and 8001 free.

Do not install Terraform, Packer, ShellCheck, TFLint or Checkov globally. The runner downloads pinned copies under ignored repository-local .tools/. Start Docker Desktop before running. Do not stop another application to free a port; the runner must fail closed if the port is occupied.

### A2. Fresh clone

Open PowerShell in a parent folder where a new RestoreProof directory does not already exist:

~~~powershell
git clone --branch chatgpt/rc5-engineering --single-branch https://github.com/NAENSTUDIOS/RestoreProof.git RestoreProof
Set-Location .\RestoreProof
git status --short --branch
git rev-parse HEAD
py -3.12 --version
docker version
docker compose version
~~~

Expected: branch chatgpt/rc5-engineering, clean Git working tree, Python 3.12, Docker Engine reachable and Compose v2 available. Do not copy a pre-existing .venv, .tools, Terraform state or generated artifacts into this fresh clone.

### A3. Run the consolidated local gates

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_phase1_windows.ps1
~~~

This is the single Phase 1 runner. It checks repository identity and branch cleanliness, fast-forwards only, compares local HEAD with the fetched remote head, prepares isolated Python/Checkov environments, installs checksum-pinned tools, runs Gates A–E and saves a JSON report plus transcript. It uses a unique local Docker Compose project and only cleans up resources it can positively identify as belonging to that run.

**Do not** run aws configure, export AWS credentials, execute AWS CLI, run Terraform plan/apply/destroy, run packer build, create snapshots or deploy anything during Phase 1.

### A4. Locate the evidence

~~~powershell
Get-ChildItem .\artifacts\phase-1-windows -Recurse -File |
  Where-Object { $_.Name -in @('phase1-report.json','phase1-transcript.txt') } |
  Select-Object FullName,Length,LastWriteTimeUtc
~~~

Keep the complete run folder. Do not manually edit the JSON report. Review the transcript for secrets before sharing it. The test credentials should be random local throwaways; never include AWS keys, passwords or personal tokens.

### A5. Phase 1 acceptance gate

Phase 1 passes only when all are true:

1. Gates A, B, C, D and E each have exactly one successful report entry.
2. Docker cleanup is verified for the run's unique containers, network, volumes and API image tag.
3. The report says all local Gates A–E passed.
4. The report's commit_sha equals remote_head_sha.
5. GitHub Actions is green for that exact commit.
6. The JSON report, transcript and scenario output are reviewed and retained.

If any gate fails, stop. Preserve the report and transcript and give them to the engineering agent for remediation. Do not bypass the gate or hand-edit its result. A source fix requires a new exact-head CI run and a rerun of the affected workstation gates.

**Evidence to return for review:** phase1-report.json, phase1-transcript.txt, and the run's scenario-results/ directory. Remove secrets first. Do not send credentials.

---

## Session B — Phase 2: Real Mumbai source AMI (5 points)

### Entry conditions

- Phase 1 has passed and its evidence is reviewed.
- You explicitly authorize the read-only AWS calls below.
- AWS CLI is already installed and a working profile is configured locally. Never paste credentials into chat or a repository.
- This phase must not create, modify or delete AWS resources.

A suitable explicit authorization is: **“I approve read-only STS identity, SSM public-parameter and EC2 DescribeImages calls for RestoreProof Phase 2 in ap-south-1. No provisioning or spend is authorized.”** Without this approval, do not run the commands.

### B1. Confirm which AWS identity is active

From the repository root in PowerShell:

~~~powershell
$ErrorActionPreference = 'Stop'
$region = 'ap-south-1'
$parameter = '/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64'

$identityJson = aws sts get-caller-identity --output json
if ($LASTEXITCODE -ne 0) { throw 'STS identity lookup failed.' }
$identity = $identityJson | ConvertFrom-Json
$identity | Select-Object Account,Arn,UserId
~~~

Stop if this is not the AWS account/profile you intended to inspect. The identity lookup is an AWS API read; it is covered by the explicit Phase 2 read authorization above.

### B2. Resolve and verify the regional AMI

~~~powershell
$sourceAmiId = aws ssm get-parameter --name $parameter --region $region --query 'Parameter.Value' --output text
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($sourceAmiId) -or $sourceAmiId -notmatch '^ami-[0-9a-f]{8,17}$') {
  throw 'Could not resolve a valid regional AL2023 ARM64 AMI ID.'
}

$imageJson = aws ec2 describe-images --image-ids $sourceAmiId --region $region --output json
if ($LASTEXITCODE -ne 0) { throw 'EC2 DescribeImages failed.' }
$imageResponse = $imageJson | ConvertFrom-Json
if (@($imageResponse.Images).Count -ne 1) { throw 'Expected exactly one AMI result.' }
$image = $imageResponse.Images[0]

if ($image.ImageId -ne $sourceAmiId -or
    $image.OwnerId -ne '137112412989' -or
    $image.Architecture -ne 'arm64' -or
    $image.State -ne 'available' -or
    $image.Name -notmatch 'al2023') {
  throw 'AMI verification failed: ID, owner, architecture, state or image name did not match.'
}

New-Item -ItemType Directory -Force .\artifacts | Out-Null
$record = [ordered]@{
  schema = 'restoreproof.regional_ami_verification.v1'
  checked_at_utc = (Get-Date).ToUniversalTime().ToString('o')
  region = $region
  account_id = $identity.Account
  source_parameter = $parameter
  image_id = $image.ImageId
  owner_id = $image.OwnerId
  architecture = $image.Architecture
  state = $image.State
  name = $image.Name
  creation_date = $image.CreationDate
}
$record | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 .\artifacts\regional-ami-verification.json
Get-Content .\artifacts\regional-ami-verification.json
~~~

Stop if any assertion fails. Do not substitute a guessed AMI ID or another architecture/owner. The file under artifacts/ is local evidence; inspect it before sharing or committing. Avoid committing your AWS account ID if you do not want it public; it is not required in the public code.

### B3. Run Packer static validation only

Use the Phase 1 repository-local binary and the exact verified AMI ID:

~~~powershell
$packer = '.\.tools\bin\packer.exe'
if (-not (Test-Path $packer)) { throw 'Pinned repository-local Packer is missing; do not substitute an unpinned global binary.' }

$packerArgs = @(
  "-var=source_ami_id=$sourceAmiId",
  '-var=source_ami_owner=137112412989',
  '-var=aws_cli_version=2.44.5',
  '-var=aws_cli_zip_sha256=6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b',
  '-var=postgres_image=postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85'
)
$pluginDirectory = Resolve-Path '.\.tools\packer-plugins' -ErrorAction Stop
$previousPluginPath = $env:PACKER_PLUGIN_PATH
try {
  $env:PACKER_PLUGIN_PATH = $pluginDirectory.Path
  & $packer validate @packerArgs .\packer\validator-ami.pkr.hcl
  if ($LASTEXITCODE -ne 0) { throw 'Packer static validation failed.' }
}
finally {
  if ([string]::IsNullOrWhiteSpace($previousPluginPath)) {
    Remove-Item Env:\PACKER_PLUGIN_PATH -ErrorAction SilentlyContinue
  }
  else {
    $env:PACKER_PLUGIN_PATH = $previousPluginPath
  }
}
~~~

This is static validation. **Do not run packer build.** It creates an AMI and incurs charges. Phase 2 acceptance requires the pinned record, owner/architecture/state checks, Packer static validation and exact-head hosted CI.

---

## Session C — Phase 3: Six independent Scorecard A reviews (10 points)

This phase requires six different real people; no AI-generated or self-authored score is acceptable. Use [the reviewer brief](scorecard-a-reviewer-brief.md) and [the scorecard register](principal-review-board-scorecards.md).

Required roles:

1. Senior AWS Cloud Engineer.
2. Senior Solutions Architect.
3. Senior DevOps Engineer.
4. Senior Site Reliability Engineer.
5. Chief Cloud Security Lead.
6. Technical Hiring Manager.

Each reviewer must receive the same frozen evidence pack and submit independently:
- Their name, role, organization/affiliation and date.
- A score from 0.0 to 10.0 with written rationale.
- Evidence references and concrete concerns.
- Critical/High findings and recommended fixes.
- A clear recommendation: accept, conditional, or reject.

**Every individual score must be strictly greater than 9.2/10.** Exactly 9.2 does not pass. Do not average the six scores. If a reviewer raises a Critical/High issue, resolve it, rerun affected tests and CI, refresh the evidence pack and ask reviewers to review the changed candidate. Obtain owner Design Freeze approval only after all six independent reviews and Phase 1/2 evidence pass.

Scorecard A is not Scorecard B and does not prove live AWS readiness.

---

## Session D — Phase 4: Cost/security/change authorization (2 points)

This is a hard stop before any resource-changing AWS action. Complete [the cost and authorization worksheet](phase4-cost-authorization-worksheet.md).

Required before approval:

- A current region-specific estimate for every resource, every hour, all storage/retention and requests, plus applicable taxes.
- A verified funding source or eligible credits that cover the full amount while keeping additional out-of-pocket spend at ₹0.
- A firm maximum run duration, volume sizes, snapshot count/retention, evidence retention, teardown deadline and budget stop conditions.
- A design review confirming no NAT Gateway or Internet Gateway, only required VPC endpoints, no unintended egress and the required IAM/OIDC boundary.
- A rollback and teardown rehearsal, including exact resource inventory and ownership.
- The exact source commit, account, region, resource list, planned window, maximum cost and owner approval captured in writing.

A price estimate is not deployment authorization. If any amount is uncovered, uncertain or outside the approved boundary, stop; Phases 5–7 remain blocked. Object Lock retention can cause storage cost to continue after the drill and can prevent ordinary deletion before retention expires. Do not enable a retention period until that cost and lifecycle are approved.

---

## Session E — Phases 5–7: AWS execution (3 + 6 + 4 points)

**These are not afternoon defaults.** Start only after Phases 1–4 are genuinely closed and the owner separately authorizes the exact AWS actions.

### Phase 5 — AWS foundation and isolated cleanroom

Before any Terraform plan or apply, record the approved account, region, exact commit, states, resources and cost ceiling. Terraform planning can still make AWS read calls. Require the approved read/deploy authorization before running it.

Required controls:

- Separate bootstrap, evidence and ephemeral cleanroom states.
- GitHub OIDC with exact repository/branch/environment trust conditions.
- Separate read-only plan role and approval-gated apply role.
- S3 state lock and a recoverable state migration procedure.
- Evidence vault versioning/Object Lock/endpoint policy preflight.
- Private VPC with no IGW/NAT, only approved endpoints and egress.
- Resource inventory and cost boundary checked before the restore drill.
- No terraform apply -auto-approve; no apply until a human reviews the plan and explicitly approves it.

### Phase 6 — actual multi-volume EBS restore

The live run must prove, not assume:

- Nitro NVMe IDs resolve to the intended EBS volume IDs.
- PGDATA and PGWAL are separate intended volumes/filesystems.
- PostgreSQL is quiesced and its acknowledged write watermark is captured.
- Exactly the intended non-boot multi-volume snapshots are created; ExcludeBootVolume=true.
- Restored volume mapping is checked again.
- WAL recovery completes and pg_is_in_recovery() = false.
- Online pg_amcheck, offline pg_checksums --check, sequence continuity and canonical row SHA-256 parity pass.
- All time measurements are recorded independently; do not infer RTO/RPO from unrelated timers or watermark alone.
- Raw logs and evidence are preserved. A single failed integrity assertion fails the drill.

### Phase 7 — evidence, teardown and release

- Conditionally write the evidence bundle and record S3 VersionId, canonical digest, signature and Object Lock RetainUntilDate.
- Independently recompute digest and verify signature.
- Reconcile all resource classes; orphan cleanup requires expired lease **and** conclusive terminal Step Functions execution status.
- Destroy only approved ephemeral resources. Preserve approved state/evidence resources.
- Run the live teardown audit only after the exact audit scope has been approved:
  py scripts/teardown_audit.py --live --include-untagged --region ap-south-1 --project RestoreProof
- Require every inventory class to be conclusive and teardown_clean: true. Any API error, pagination gap, unknown owner or unexpected resource means teardown is not proven clean.
- Reconcile actual cost/billing evidence, obtain six independent Scorecard B conclusions, and record owner operational-release approval.
- Do not merge PR #2 or tag a release until the owner explicitly authorizes that decision.

---

## The afternoon's recommended stopping point

1. Complete Phase 1 on Windows and preserve the report/transcript.
2. Have the engineering agent inspect the sanitized report and close any defects before moving on.
3. Only with your explicit read-only authorization, perform Phase 2 and preserve the regional AMI verification record.
4. Send the reviewer brief to six independent people and collect real Scorecard A assessments.
5. Complete the cost/funding/security worksheet.
6. Stop before Phase 5 unless every prior acceptance gate and the exact AWS action approval are in place.

It is entirely acceptable for the afternoon to finish with Phase 1 complete and Phases 2–7 pending. It is not acceptable to manufacture a pass or incur unapproved charges.

## Evidence to share back

Share only the sanitized files needed for the next decision:

- Phase 1 phase1-report.json, transcript and scenario-results.
- Phase 2 regional-ami-verification.json and Packer validation output, if Phase 2 was authorized.
- Reviewer submissions as separate files or links, preserving reviewer identity/signature as they provided them.
- Completed cost worksheet and written approval references.

Never share AWS access keys, secret access keys, session tokens, passwords, MFA codes or private keys.
