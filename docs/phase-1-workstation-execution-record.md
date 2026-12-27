# RestoreProof — Phase 1 Workstation Execution Record

**Phase:** 1 — Designated Windows workstation parity  
**Status:** IN PROGRESS — Gates A, C and E pass; Gates B and D are partially blocked by Windows Application Control; Gate F is verified green.  
**Execution date:** 27 December 2026  
**Region context:** ap-south-1 (Mumbai); no AWS operations in this phase  
**Repository:** NAENSTUDIOS/RestoreProof  
**Branch:** `chatgpt/rc5-engineering`  
**Workstation execution candidate:** `91d4b81adfbdac4082708d9f0a8d06f2f864aa90`  
**Latest exact-head CI:** [Run #214](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52071965364) — SUCCESS for the exact branch head `91d4b81adfbdac4082708d9f0a8d06f2f864aa90`; all three jobs passed.  
**Pull request:** [#2](https://github.com/NAENSTUDIOS/RestoreProof/pull/2) — open, draft and unmerged.

## 1. Workstation execution summary

The owner-provided workstation execution report records that the Phase 1 runner was executed on Windows, Docker Desktop was started in Linux-container mode, and local gates A–E were evaluated.

The runner's reported outcomes are:

| Gate | Scope | Windows workstation result | Evidence / qualification |
|---|---|---|---|
| A | Python compilation, offline tests, structural/IaC audits, synthetic evidence/tamper checks, strict lock inventory | **PASS** | Python 3.12.10; compileall exit 0; 174 tests passed with 2 narrowly skipped symlink sub-checks because unprivileged Windows returned WinError 1314; structural audit 29/29; IaC policy audit 24/24; strict lock inventory all present and valid; tamper fixture rejected with expected exit 3. |
| B | Terraform format, backend-free init and validation for all three roots | **PARTIAL — OS POLICY BLOCK** | `terraform fmt -check -recursive infra/` passed. Backend-free, lockfile-readonly init passed for `infra/bootstrap-oidc`. `terraform validate` could not execute `terraform-provider-aws_v5.100.0_x5.exe` because Windows Application Control blocked the executable. The workstation report does not establish local validation of all three roots. |
| C | Packer 1.16.3 init/format/static validation and AWS CLI archive digest | **PASS** | Amazon plugin v1.3.3 initialized; `packer fmt -check` passed; AWS CLI ARM64 archive SHA-256 matched the pin `6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b`; static validation passed with a synthetic AMI ID. No Packer build. |
| D | Bash syntax, ShellCheck, TFLint and Checkov | **PARTIAL — OS POLICY BLOCK** | Bash syntax and ShellCheck 0.10.0 passed on all four tracked shell scripts; TFLint 0.66.0 passed on all three Terraform roots. Checkov 3.2.389 was blocked because Windows Application Control blocked the native `rustworkx` DLL. |
| E | Docker Desktop PostgreSQL 17 graceful and forced-crash/WAL recovery, integrity and cleanup | **PASS** | Compose project `restoreproof-p1-10c44170a82b`; mount contract passed; graceful and forced-crash scenarios each recovered 200/200 rows with `INTEGRITY_OK`, `pg_amcheck=PASS`, contiguous rows, matching payload hashes and zero mismatches; offline `pg_checksums --check` reported 0 bad checksums; project containers, volumes and networks were absent after cleanup and the unique API image was removed. |
| F | Exact-head GitHub Actions | **PASS — Run #214** | Independently verified all three jobs passed on exact head `91d4b81adfbdac4082708d9f0a8d06f2f864aa90`: PostgreSQL 17 recovery; Windows PowerShell 5.1 parser; and offline verification including hosted Terraform/Packer/security checks. |

### Windows Application Control restrictions

The two outstanding workstation checks are environmental execution restrictions, not established source-code failures:

1. Terraform's pinned AWS provider executable was blocked by Windows Application Control.
2. Checkov's native `rustworkx` extension was blocked by Windows Application Control.

These restrictions were not bypassed. Do not disable Windows security controls or use unsigned/unreviewed binaries to force a pass.

Potential closure routes requiring owner/security-policy approval:

- Allowlist the exact, hash-verified pinned Terraform provider executable and Checkov native extension under the workstation's organization/device policy; or
- Use an approved Linux/WSL execution environment for those commands only, provided the owner explicitly accepts that environment as satisfying the corresponding Phase 1 acceptance criteria.

Hosted CI Run #214 is strong supporting evidence and confirms the hosted Terraform and Checkov jobs passed, but the existing project plan states that hosted Linux checks do not automatically substitute for the designated workstation checks. No policy exception or gate waiver is implied by this record.

## 2. Exact-head CI verification

GitHub Actions Run #214:

https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52071965364

Verified job results:

- PostgreSQL 17 Graceful + Forced-Crash Recovery (Zero AWS): SUCCESS.
- Windows PowerShell 5.1 script parsing gate: SUCCESS.
- Offline verification: SUCCESS.

The run executed 174 offline tests and passed the PowerShell 5.1 parser. Hosted checks include Terraform validation, Packer static checks, Checkov, TFLint, ShellCheck, lockfile validation, and PostgreSQL recovery. Hosted integration output showed 200/200 recovered rows for both scenarios, `pg_amcheck` PASS, and `pg_checksums` reporting zero bad checksums.

This CI run does not demonstrate AWS EBS snapshot/restore, Nitro NVMe mapping, regional AMI discovery, or live AWS operation.

## 3. Engineering fixes included in the candidate

Commits reported as pushed between the prior candidate and this execution:

- `067fa5b` — UTF-8 BOM for Windows PowerShell 5.1, restored Python version-probe labels, and Windows test parity.
- `baf41ff` — Windows PowerShell 5.1 native-command stderr handling.
- `888d404` — Prefer Git for Windows Bash over the WSL shim and invoke Checkov through its isolated Python environment.
- `91d4b81` — Enforce LF line endings for shell scripts and CRLF for PowerShell via `.gitattributes`.

These fixes are recorded as part of the submitted workstation report; their latest exact-head regression CI is Run #214.

## 4. Evidence artifacts and review status

The workstation report identifies the Phase 1 runner outputs under:

```text
artifacts/phase-1-windows/run-<UTC timestamp>/
  phase1-report.json
  phase1-transcript.txt
  scenario-results/
```

Scenario outputs reported include:

- `graceful-scenario-result.json`
- `crash-scenario-result.json`
- `copied-cluster-state.json`
- `graceful-rows.tsv`
- `crash-rows.tsv`

The uploaded engineering summary is the source for the workstation-specific details in this record. The raw JSON report and transcript must remain available in the owner's local repository and be inspected for completeness/secrets before final closure; they were not attached to this GitHub record by this update. Do not commit local secrets or throwaway database passwords.

## 5. Phase closure decision

**Phase 1 remains IN PROGRESS. Credited points: 0/5.**

Reason: Gates A, C and E pass on the Windows workstation and Gate F is green on the exact candidate commit, but Gates B and D are not fully passed locally due to Windows Application Control restrictions.

Phase 1 can close only after:

1. The Terraform validation requirement is satisfied by an owner-approved execution route.
2. The Checkov requirement is satisfied by an owner-approved execution route.
3. Any skipped Windows symlink sub-check remains documented or is executed under an appropriately authorized local privilege configuration, without weakening the test.
4. The owner reviews the actual `phase1-report.json`, transcript and scenario artifacts, with sensitive values removed before sharing.
5. The report commit and remote engineering branch head match.
6. Exact-head Gate F remains green for that same commit.

No gate may be manually changed to PASS. No Phase 1 points are awarded until every exit criterion is evidenced.

## 6. Strict no-AWS boundary

No AWS CLI command, AWS SDK request, AWS credential lookup, SSM/EC2/S3/STS API call, Terraform plan/apply/destroy, Packer build, EBS snapshot/restore, deployment or cloud spend was performed as part of this Phase 1 execution.

The synthetic AMI is only a static-validation input. The region-specific real AMI lookup remains Phase 2 and requires separate explicit owner authorization.

## 7. Next authorized work

1. Resolve the two Windows Application Control blocks through the owner's approved device/security policy or an explicitly accepted approved Linux/WSL alternative.
2. Preserve and review the raw Phase 1 JSON report, transcript and scenario evidence.
3. Once Phase 1 is genuinely closed, request explicit owner authorization for the read-only Phase 2 SSM/EC2 AMI identity checks in `ap-south-1`.
4. Keep PR #2 open and draft. Do not merge or release.

The default additional AWS spend remains ₹0. No AWS read, deployment or resource mutation is authorized by this record.
