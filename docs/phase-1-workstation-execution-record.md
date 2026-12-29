# RestoreProof — Phase 1 Workstation Execution Record

**Phase:** 1 — Designated Windows workstation parity  
**Status:** CONDITIONAL — owner accepted isolated Linux-container results for Gates B and D; native Windows restrictions remain documented; raw evidence review and remaining Phase 1 exit checks are pending.  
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


---

## Addendum — isolated Linux-container verification (27 December 2026)

This addendum supersedes the earlier "Linux/WSL route not yet executed" statements above. The native Windows results remain unchanged; this section records the additional owner-provided container evidence.

### Smart App Control finding

Read-only inspection of Windows Code Integrity reported:
- Policy ID: {0283ac0f-fff1-49ae-ada1-8a933130cad6}.
- VerifiedAndReputablePolicyState=1.
- Blocked Terraform provider: terraform-provider-aws_v5.100.0_x5.exe.
- Blocked Checkov native extensions: rustworkx.cp312-win_amd64.pyd and regex._regex.cp312-win_amd64.pyd.
- Relevant Code Integrity event IDs: 3077 / 3033.

No security policy was disabled, weakened or bypassed.

### Gate B — Terraform in the Windows-hosted Linux container

The owner-provided report records a clean git archive snapshot of commit 062e5460cc54276c8a3933fe80a9bda0db7de02f, using no bind-mounted working tree, no .aws mount, no AWS environment variables and no credentials.

- Base image: python@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 (Python 3.12.16).
- Terraform: 1.10.5 linux_amd64.
- Terraform archive SHA-256: 0566a24f5332098b15716ebc394be503f4094acba5ba529bf5eb0698ed5e2a90, reported verified against the official release checksum.
- terraform fmt -check -recursive infra/: exit 0.
- Each of infra/bootstrap-oidc, infra/evidence and infra/cleanroom completed init -backend=false -input=false -lockfile=readonly and terraform validate with exit 0.
- Each root reported that its configuration is valid.

No Terraform plan, apply, destroy or AWS API operation was performed.

### Gate D — Checkov in the same isolated container

Command:
checkov -d infra/ --framework terraform --compact --quiet --soft-fail-on LOW

Reported exit code: 0.
Reported result: 219 passed, 0 failed, 27 skipped.

No policy threshold was changed for this run.

### Container evidence and cleanup

The owner-provided report places the raw evidence in:

artifacts/phase-1-windows/linux-container-validation-20261227T071221044Z/

Expected files:
- linux-container-validation-report.json
- 01-docker-build.log
- 02-terraform-gate-b.log
- 03-checkov-gate-d.log

The report records unique_image_removed=true, tf_image_removed=true, repo_tar_removed=true and tf_repo_tar_removed=true. No global Docker prune was used.

This GitHub update records the supplied result; it does not independently read the owner's local evidence files. Keep those files locally and inspect/sanitize them before sharing.

### Exact-head hosted CI update

The later documentation/status commit 062e5460cc54276c8a3933fe80a9bda0db7de02f was verified by GitHub Actions [Run #215](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52073246981), now completed successfully. All three jobs passed:
1. Offline verification.
2. Windows PowerShell 5.1 script parsing.
3. PostgreSQL 17 graceful and forced-crash recovery.

Run #215 is exact-head hosted evidence. It does not turn the blocked native Windows checks into native passes.

### Reconciled disposition and owner decision

- Native Windows: Gates A, C and E PASS; Gate B blocked by Smart App Control; Gate D partial/blocked for native Checkov.
- Windows-hosted Linux container: Gate B PASS and Gate D PASS, according to the supplied evidence.
- Hosted GitHub Actions: Gate F PASS on exact head 062e5460cc54276c8a3933fe80a9bda0db7de02f.

The technically complete alternative route is now evidenced. Phase 1 still requires the owner's explicit acceptance that the isolated Linux-container results satisfy the Terraform and Checkov portions of the Phase 1 workstation acceptance criteria. Alternatively, an authorized administrator may allowlist the exact binaries and rerun the native checks. No Smart App Control bypass is permitted.

Until that owner decision and review of the raw Phase 1 report/transcript/container evidence are recorded, Phase 1 remains CONDITIONAL / IN PROGRESS and earns 0/5 points.

### AWS boundary and next dependency

No AWS credential, AWS CLI/SDK/API call, Terraform plan/apply/destroy, Packer build, deployment, EBS snapshot/restore or AWS spend occurred. Additional AWS out-of-pocket spend remains ₹0.

Phase 2 requires a separate explicit owner authorization before read-only STS/SSM/EC2 operations in ap-south-1 to identify and verify the official AL2023 ARM64 AMI. Phases 3–7 remain gated by independent human reviews, cost authorization and separate deployment/live-drill approvals. PR #2 remains open, draft and unmerged.


---

## Addendum — owner acceptance of isolated Linux-container Gates B and D (27 December 2026)

The owner explicitly accepted the verified isolated Windows-hosted Linux-container results as satisfying the Phase 1 Terraform validation (Gate B) and Checkov (Gate D) requirements.

**Accepted disposition**
- Gate B: **PASS via approved isolated Linux-container route** for all three Terraform roots.
- Gate D: **PASS via approved isolated Linux-container route**; Checkov reported 219 passed, 0 failed and 27 skipped.
- Native Windows Gate B remains **BLOCKED by Smart App Control**.
- Native Windows Gate D remains **PARTIAL/BLOCKED by Smart App Control**.
- The native Windows results are not relabeled as passes. Windows Smart App Control remains enabled and unchanged; no bypass or policy weakening is authorized or performed.

**Latest exact-head hosted CI**
- Commit: `70a6d9dd2416d729dbb627992fb0a09dcb3d0cb9`.
- GitHub Actions [Run #216](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52074070021): **SUCCESS**.
- All three jobs passed: PostgreSQL 17 graceful/forced-crash recovery, Windows PowerShell 5.1 script parsing, and offline verification.

**Phase 1 closure status**
The owner-acceptance decision for the Linux-container alternative is complete. Phase 1 is therefore no longer waiting for that decision. It remains **CONDITIONAL / IN PROGRESS** and earns **0/5 points** until the remaining Phase 1 exit evidence is completed:
1. Owner reviews the raw Phase 1 `phase1-report.json`, transcript and scenario artifacts.
2. Owner reviews the raw Linux-container report and logs under `artifacts/phase-1-windows/linux-container-validation-20261227T071221044Z/`, with sensitive values sanitized before sharing.
3. The two Windows symlink sub-check skips (WinError 1314 under unprivileged execution) remain explicitly accepted/documented or are rerun under an appropriately authorized privilege configuration without weakening the checks.
4. The report commit and remote engineering branch head are confirmed to match, and exact-head Gate F remains green.

No other Phase 1 requirement is waived. Do not change the native Windows gate results to PASS.

**Next phase dependency**
Phase 2 is the next phase, but it is not authorized to begin yet. It requires a separate explicit owner approval for read-only STS/SSM/EC2 AMI discovery in `ap-south-1`. No AWS reads, resource changes, deployments, Packer builds, snapshots/restores or spend are authorized by this acceptance.

PR #2 remains open, draft and unmerged. The ₹0 additional AWS spend constraint remains in force.


---

## Addendum — exact-head Run #217 and raw evidence audit complete (27 December 2026)

**Verified exact-head hosted CI (Run #217)**
- Commit: `e1ce50915ec3f7b85382923ad081e0979bddd647`
- GitHub Actions [Run #217](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52075085340): **SUCCESS**
- All three jobs passed:
  1. Offline verification.
  2. PostgreSQL 17 graceful and forced-crash recovery.
  3. Windows PowerShell 5.1 script parsing.

**Raw evidence audit status — COMPLETE**
Local inspection of the ignored evidence directories under `artifacts/phase-1-windows/` confirmed:
- `linux-container-validation-20261227T071221044Z/01-docker-build.log`: `/tmp/terraform.zip: OK` (SHA-256 `0566a24f5332098b15716ebc394be503f4094acba5ba529bf5eb0698ed5e2a90`) on base digest `python@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2`.
- `linux-container-validation-20261227T071221044Z/02-terraform-gate-b.log`: `FMT_EXIT=0`; `infra/bootstrap-oidc`, `infra/evidence`, and `infra/cleanroom` each completed `init -backend=false -input=false -lockfile=readonly` and `validate` with exit `0` (`Success! The configuration is valid.`).
- `linux-container-validation-20261227T071221044Z/03-checkov-gate-d.log`: Checkov `3.2.389` reported `219 passed, 0 failed, 27 skipped`, exit `0`.
- `linux-container-validation-20261227T071221044Z/linux-container-validation-report.json`: `aws_mounts=NONE`, `aws_credentials_passed=false`, temporary images and `repo.tar` snapshots removed (`true`).
- `gate-e-20261227T065758225Z/scenario-results/`: graceful (`200/200`, `shut down`, `INTEGRITY_OK`, `pg_amcheck=PASS`, 0 mismatches), forced-crash (`200/200`, `in production`, `INTEGRITY_OK`, `pg_amcheck=PASS`, 0 mismatches), `copied-cluster-state.json` matches `in production`, both TSV files contain 200 rows.
- Secret scan across `artifacts/phase-1-windows/*/*.{json,log,txt}`: **0 matches**.

**Phase 1 exit-criteria checklist**

| # | Exit criterion | Status |
|---|---|---|
| 1 | Owner acceptance of isolated Linux-container Gates B and D | **DONE** (`e1ce509`) |
| 2 | Raw Phase 1 Windows report, transcript, and Gate E scenario artifacts reviewed | **DONE** |
| 3 | Raw isolated Linux-container report and logs reviewed and secret-scanned | **DONE** |
| 4 | Exact-head Gate F verified green | **DONE** (Run #217 on `e1ce509`; any new commit requires its own run) |
| 5 | Native Windows Smart App Control restrictions preserved without relabeling | **DONE** |
| 6 | Explicit owner acceptance (or authorized privileged rerun) of the two Windows `WinError 1314` symlink sub-check skips | **PENDING OWNER DECISION** |

**Two documented Windows symlink skips (NOT yet owner-accepted)**
- `test_v62_05_pgdata_mount_incorrect_fails_before_pg_start` (script-order assertion ran and passed on Windows; only `symlink_to` skipped on `WinError 1314`).
- `test_v62_06_broken_pgwal_symlink_fails_before_pg_start` (skipped on `WinError 1314`).
- Both run in full on hosted Linux CI without weakening assertions. Windows privileges and Smart App Control remain unchanged.

**Phase 1 status:** **CONDITIONAL / IN PROGRESS (0/5 points)** until the owner explicitly accepts or resolves the two documented symlink skips. No AWS operations, credential reads, deployments, or spend have occurred (additional AWS budget: ₹0).

**PR status:** PR #2 remains open, draft, and unmerged.

---

## Addendum — exact-head Run `52085757972` reconciliation (27 December 2026)

- **Commit:** `60b2f3f72e076bfec117c1dd63790108755e1f0f`
- **GitHub Actions [Run `52085757972`](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52085757972):** **SUCCESS** — all three jobs passed (PostgreSQL 17 graceful/forced-crash recovery, Windows PowerShell 5.1 parsing, offline verification).
- **Native Windows restrictions preserved:** Smart App Control (`{0283ac0f-fff1-49ae-ada1-8a933130cad6}`, `VerifiedAndReputablePolicyState = 1`) continues to block native Windows Terraform provider and Checkov native extensions. Accepted isolated Linux-container results remain recorded separately.
- **Two Windows `WinError 1314` symlink skips preserved:** `test_v62_05_pgdata_mount_incorrect_fails_before_pg_start` and `test_v62_06_broken_pgwal_symlink_fails_before_pg_start` remain open in `docs/blockers/BLOCKER-001-windows-symlink-skips.md` pending explicit owner decision.
- **Phase 1 disposition:** Remains **CONDITIONAL / IN PROGRESS (0/5 points)** until the owner explicitly accepts or resolves those two skips.
- **Phase 2–7 status:** Phase 2 remains **BLOCKED** pending explicit read-only `ap-south-1` AWS authorization (`BLOCKER-002`); Phases 3–7 remain **BLOCKED** pending independent human Scorecard A reviews (`BLOCKER-003`) and zero-budget / change authorization (`BLOCKER-004`).

---

## Addendum — Phase 1 CLOSED (27 December 2026)

The owner explicitly accepted the two documented Windows `WinError 1314` symlink sub-check skips (`test_v62_05_pgdata_mount_incorrect_fails_before_pg_start` and `test_v62_06_broken_pgwal_symlink_fails_before_pg_start`), backed by full Linux CI coverage.

**Preserved limitations (not relabeled):**
- Native Windows Gate B remains **BLOCKED** by Smart App Control (`{0283ac0f-fff1-49ae-ada1-8a933130cad6}`, `VerifiedAndReputablePolicyState = 1`).
- Native Windows Gate D remains **PARTIAL/BLOCKED** by Smart App Control.
- Gates B and D are **PASS via owner-accepted isolated Windows-hosted Linux container** (`artifacts/phase-1-windows/linux-container-validation-20261227T071221044Z/`).
- Both Windows `WinError 1314` symlink skips remain documented as environment-specific skips; full symlink checks pass on hosted Linux CI (`Run 52085757972`).

**Final Phase 1 closure decision:**
- All exit criteria are satisfied.
- **Phase 1 status: CLOSED — 5 / 5 points earned.**
- Weighted project score advances from **65 / 100** to **70 / 100**.
