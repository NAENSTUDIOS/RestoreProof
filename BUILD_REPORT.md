# RestoreProof — RC5 Build & Verification Report

**Project:** RestoreProof — PostgreSQL 17 crash-consistent multi-volume EBS recovery assurance  
**Region:** `ap-south-1` (Mumbai)  
**Target completion:** January 30, 2027  
**Baseline artifact/version:** `v6.2-Hardening-RC4`; **Baseline `main` commit:** `df70af4744467b41bbfa8054568a005202bfb8b2` (unchanged)  
**Engineering branch:** `chatgpt/rc5-engineering`  
**Source-code candidate (17 tracked defect closures):** `833aa4317ee247a6ef2fa310952c06f18f9be362`  
**Last exact-head CI baseline before the consolidated owner package:** `af48763e669f9464f5dd9ef2eb7c1789783f7722`  
**Latest completed exact-head hosted CI before the consolidated owner package:** [Run #186](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52064842083) — SUCCESS on `af48763e669f9464f5dd9ef2eb7c1789783f7722`; both jobs passed  
**Runner implementation revision:** `f3e29a00f85e80a1c123b8708c29727d744d0281`; [Run 52063392345](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52063392345) — SUCCESS  
**Offline test suite:** 173 tests, 0 failures, 0 errors, 0 skips  
**PR:** [#2 — Draft RC5](https://github.com/NAENSTUDIOS/RestoreProof/pull/2), open/draft/unmerged.

## Executive status

RC5 has closed 17 tracked RC4/RC5 source findings. Exact-code GitHub Actions Run #181 passed both hosted jobs on runner revision `f3e29a00f85e80a1c123b8708c29727d744d0281`. The offline job executed **173 tests with zero failures, errors or skips**; the PowerShell parser and Windows-runner safety contract passed; structural/IaC audits, strict locks, Terraform format/backend-free validation, Packer static validation, Checkov, TFLint and ShellCheck passed. The PostgreSQL 17 job passed graceful and forced-crash WAL recovery, row-level integrity verification, `pg_amcheck`, offline `pg_checksums`, and container/network/volume cleanup.

**Design Freeze is not approved.** Hosted Linux evidence is not represented as execution on the user's Windows workstation. The Packer hosted validation downloaded the pinned AWS CLI 2.44.5 ARM64 ZIP, compared the computed SHA-256 to the Packer default, checked the immutable PostgreSQL image pin, and used a syntax-valid synthetic AMI ID. It does not verify the existence/availability of a real current `ap-south-1` source AMI. No live AWS EBS multi-volume snapshot/restore drill has been executed, so Scorecard B and operational RTO/RPO/zero-orphan claims remain unverified.

## Safety and execution boundary

- Additional AWS spend during this source/hosted-CI work: ₹0.
- No AWS account credentials were used by these jobs.
- No AWS control-plane APIs, Terraform apply/destroy, Packer build, AMI creation, EBS snapshot creation or live AWS recovery drill were executed.
- Terraform validation used `init -backend=false`; this does not access a remote backend.
- The GitHub CI Packer step installed Packer 1.16.3, initialized the Amazon plugin, ran `packer fmt -check` and `packer validate`; it did not run `packer build`.
- GitHub PR #2 is kept draft and unmerged. `main` remains at the RC4 baseline.

## Tracked defect closures

| ID | Severity | Affected files | Closure |
|---|---|---|---|
| RC4-001 | Critical | `scripts/restoreproof_validate.sh`, `scripts/dump_recovered_rows.sh` | Safe psql stdin row export, quoted `:'run_id'` substitution, mode-0600 row output, nonzero failure propagation. |
| RC4-002 | High | `scripts/restoreproof_validate.sh` | One cleanup EXIT trap retained; row-temp cleanup does not replace resource cleanup. |
| RC4-003 | High | `statemachine/restoreproof_drill.asl.json`, `lambdas/orchestrator.py` | Every orchestrator Task receives `$$.Execution.Id`; durable lease keeps immutable ARN and merges resource IDs. |
| RC4-004 | High | `scripts/generate_lockfiles.py`, `packer/validator-ami.pkr.hcl` | Structural validation of pip SHA-256 hashes, Terraform provider lockfiles and exact Packer plugin identity. Removed the invalid `.packer.lock.hcl` expectation. |
| RC4-005 | Medium | `lambdas/orchestrator.py`, `schemas/ssm_result.v1.schema.json` | Required finite non-negative phase timings; rejects bool/null/NaN/Inf/negative values; no RTO substitution. |
| RC4-006 | Medium | `scripts/verify_row_stream.py` | Invalid JSON, sequence gaps, unexpected empty stream and payload hash mismatches exit nonzero. |
| RC4-007 | Medium | `lambdas/orchestrator.py` | Strict SSM JSON parsing rejects duplicate keys and non-finite constants. |
| RC5-008 | High | `lambdas/orchestrator.py` | S3 conditional lease create/update with bounded ETag compare-and-swap retries; prevents lost resource metadata under concurrent writers. |
| RC5-009 | Critical | `scripts/teardown_audit.py` | Teardown is not clean when any required inventory class is unverified; API errors propagate. |
| RC5-010 | High | `schemas/evidence.v1.schema.json`, `scripts/verify_evidence.py`, `web/index.html`, `lambdas/orchestrator.py` | Full Stage 2 schema enforcement in Python/browser; builder supplies required contract; ECMAScript-compatible canonical JSON and digest alias/cross-field checks. |
| RC5-011 | High | `scripts/run_scenario.py`, `README.md` | Recovery harness runs online `pg_amcheck`, standalone recovered-row SHA/sequence verifier, and stops restored DB before offline checksums. |
| RC5-012 | Critical | `lambdas/orphan_reaper.py`, tests | Removed reaper eligibility bypass; deletion needs both lease expiry and conclusive terminal Step Functions status. Missing inputs, malformed leases, pagination gaps and API errors fail closed. |
| RC5-013 | High | `infra/bootstrap-oidc/main.tf`, `scripts/iac_policy_audit.py`, playbook | Added S3 backend to bootstrap root; documented local first bootstrap then S3 state migration with `use_lockfile=true`. |
| RC5-014 | High | `scripts/teardown_audit.py`, tests | Expanded inventory to network, EventBridge, IAM, Budgets and S3 classes with token/Marker pagination and truncated-page fail-closed checks. |
| RC5-015 | High | `packer/validator-ami.pkr.hcl`, `tests/test_rc5_remediation.py` | Escaped shell `${AWS_CLI_OUT}` and `${SSM_VER}` references as `${...}` so HCL does not interpret them as Packer variables. |
| RC5-016 | High | `packer/validator-ami.pkr.hcl`, `scripts/generate_lockfiles.py`, `.env.example`, `.github/workflows/ci.yml`, tests | Pinned the verified AWS CLI 2.44.5 ARM64 ZIP SHA-256 (`6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b`) and immutable PG17 digest in Packer defaults. Strict validation enforces both; CI downloads the official ZIP and compares its computed SHA-256 with the committed pin. |
| RC5-017 | High | `lambdas/orphan_reaper.py:196-297` | The reaper trusted a lease body's `run_id` without binding it to `leases/<run_id>.json` and accepted unknown lease schemas; a mismatched stale terminal lease could incorrectly authorize deletion. It now requires schema v1 and exact S3 key/payload identity; mismatches, duplicates and malformed/unknown records become `OWNERSHIP_UNKNOWN` and remain non-reapable. | `test_rc3_10_reaper_rejects_lease_key_payload_run_id_mismatch`; `test_rc3_11_reaper_rejects_unsupported_lease_schema`; exact-head CI #142 |

Detailed individual regression tests are listed in [`docs/rc5-defect-ledger.md`](docs/rc5-defect-ledger.md).

## Exact hosted verification results

| Check | Command / job | Exact result |
|---|---|---|
| Python compilation | `python3 -m compileall -q app scripts lambdas tests` | Exit 0 |
| Unit/integration/regression suite | `python3 -m unittest discover -s tests -p "test_*.py" -v` | Exact runner-head CI Run #181: `Ran 173 tests`; `OK`; 0 failures, 0 errors, 0 skips |
| Structural ASL/HCL audit | `python3 scripts/structural_audit.py` | Pass; 29 reachable ASL states; 2 workflows parsed |
| Custom IaC policy audit | `python3 scripts/iac_policy_audit.py` | Pass; 24/24 policies |
| Stage 2 synthetic chain | `python3 scripts/verify_evidence.py` with fixtures 01–03 | Pass; tampered fixture 04 exits 3 as expected |
| Strict lockfiles | `python3 scripts/generate_lockfiles.py --strict` | Exit 0; `requirements_lock=true`; all 3 Terraform lock flags true; `packer_artifact_pins=true`; `all_present=true`; `all_valid=true` |
| Bash syntax + ShellCheck | `bash -n` + `shellcheck -S warning` across every repository `.sh` | Pass; all 4 `.sh` files |
| Packer | Packer 1.16.3, `packer init`, `packer fmt -check`, `packer validate` | Pass; Amazon plugin v1.3.3 initialized; static configuration valid |
| Terraform formatting | `terraform fmt -check -recursive infra/` | Pass |
| Terraform validation | `init -backend=false` + `validate` for bootstrap-oidc, evidence and cleanroom roots | All 3 roots pass |
| Checkov | `checkov -d infra/ --framework terraform` | 219 passed, 0 failed, 27 documented skips |
| TFLint | v0.66.0 across all 3 roots | Pass |
| PG17 graceful local recovery | `python3 scripts/run_scenario.py graceful` in hosted job | `INTEGRITY_OK`; expected/recovered watermark 200/200; `pg_amcheck` PASS; contiguous rows and SHA-256 payload hashes true; 0 mismatches |
| PG17 forced-crash/WAL recovery | `python3 scripts/run_scenario.py crash --crash-after-seconds 3` in hosted job | `INTEGRITY_OK`; expected/recovered watermark 200/200; `pg_amcheck` PASS; contiguous rows and SHA-256 payload hashes true; 0 mismatches |
| Offline data-page checksums | `python3 scripts/pg_checksums.py restored-db` | Pass; `Bad checksums: 0`; data checksum version 1 |
| Local cleanup | `docker compose --profile restore --profile tools down -v --remove-orphans` | Pass; containers, networks and named volumes removed |

### PG17 hosted-integration qualification

The CI runner used separate Docker volumes for PGDATA and PGWAL. The mount contract reported `distinct_mountpoints=true`; `distinct_filesystems=false` is expected for Docker named volumes on the same hosted Linux filesystem. This exercise tests PostgreSQL graceful/forced-crash and WAL recovery. It is **not** an AWS Nitro NVMe device-resolution test and **not** an AWS multi-volume EBS snapshot/restore drill.

## Gates A–G

| Gate | Hosted evidence | User/workstation/live status |
|---|---|---|
| A — Supply-chain locks | PASS: strict checker finds the Python lock with SHA-256 hashes and all 3 Terraform provider lockfiles with valid hashes. | User workstation repeat recommended; lockfiles are already committed and strict-validated in CI. |
| B — Terraform | PASS: all 3 roots init offline and validate. | Designated Windows workstation repeat not executed from this session. |
| C — Packer | PASS (static): Packer 1.16.3 plugin init, format and validate. | Real current source AMI ID and AWS CLI ZIP digest must be supplied/pinned for operator-side validation. The CI AMI ID is synthetic and was not looked up in AWS. |
| D — Static security and linters | PASS: ShellCheck, TFLint, Checkov. | Designated Windows workstation repeat not executed. |
| E — Docker PG17 | PASS on hosted Ubuntu runner: graceful and SIGKILL recovery, row stream, `pg_amcheck`, `pg_checksums`, teardown. | The user's Windows Docker Desktop run has not been executed by this session. |
| F — GitHub CI | PASS at the last verified baseline: Run #186 on `af48763e669f9464f5dd9ef2eb7c1789783f7722`; both hosted jobs completed successfully. Runner code was also verified in Run #181. The expanded afternoon owner pack and reviewer/cost worksheets were added after Run #186 and require their own exact-head CI run. | Complete on hosted runner after exact-head CI is green. |
| G — six-role review | Not approved. | Six independent signed reviews and owner approval remain outstanding; no scores are fabricated. |

## Scorecards — independent grading remains pending

**Scorecard A — Design & Implementation Readiness:** The six named roles (Senior AWS Cloud Engineer, Senior Solutions Architect, Senior DevOps Engineer, Senior SRE, Chief Cloud Security Lead, Technical Hiring Manager) have not each submitted an independent grade. Do not claim a >9.2/10 pass for any role without that person's review.

**Scorecard B — Live AWS Operational Readiness:** Unevaluated. No live AWS EBS snapshot/restore drill, Nitro NVMe mapping test, Object Lock write/retention proof, teardown audit of live resources, measured RTO/RPO or zero-orphan proof has been executed.

## Exact remaining operator inputs and approvals

1. At the final handoff, run `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_phase1_windows.ps1` from a clean checkout of `chatgpt/rc5-engineering`. Review its `phase1-report.json` and transcript; Phase 1 remains open until workstation Gates A–E and exact-head Gate F are evidenced.
2. After explicit authorization, resolve and pin a real `ap-south-1` AL2023 ARM64 source AMI for static Packer validation. No live AWS actions are part of Phase 1.
3. Obtain the six actual independent Scorecard A reviews and Design Freeze approval. Scorecard B and all live AWS gates remain pending until a separate cost/security/action approval and live drill.
2. For the Packer AMI ID, use the AWS-published AL2023 ARM64 SSM public parameter `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64` in `ap-south-1` to discover the current AMI, then pin the returned AMI ID and owner `137112412989` in the operator validation inputs. Do not put a dynamic SSM reference into the pinned `source_ami_id` variable. AWS documents that this public parameter is region-specific and tracks the latest AL2023 ARM64 image: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/finding-an-ami-parameter-store.html.
3. Have the six review roles independently assess Scorecard A and sign their own reviews; each must exceed 9.2/10. Keep Scorecard B separate.
4. No AWS deployment or live recovery run until all required gates, Design Freeze, and explicit owner authorization are complete.

## Phase 5 — gated AWS run

The cost-bounded `ap-south-1` runbook is maintained in `docs/jan20-execution-playbook.md`. It covers OIDC bootstrap, evidence vault, Packer AMI, ephemeral cleanroom run, immutable evidence verification, teardown, and `teardown_audit.py --live --include-untagged`. It is an operator runbook only; it has not been executed.