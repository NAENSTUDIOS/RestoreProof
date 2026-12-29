# RestoreProof RC5 defect ledger

**Branch:** `chatgpt/rc5-engineering`  
**Baseline:** `main` / `integration/rc5` at RC4 `df70af4744467b41bbfa8054568a005202bfb8b2`  
**Candidate:** `v6.2-Hardening-RC5`  
**Status:** Tracked source defects closed; hosted CI green; Design Freeze and live AWS operational readiness remain NOT APPROVED.

| ID | Severity | File(s) | Root cause / remediation | Regression coverage |
|---|---|---|---|---|
| RC4-001 | Critical | `scripts/restoreproof_validate.sh:190-202`, `scripts/dump_recovered_rows.sh:31-41` | Fragile psql interpolation/stdin collision; row export now uses psql stdin, quoted variable substitution, and a mode-0600 temp file. | `test_dump_recovered_rows_uses_psql_stdin_variables_and_propagates_failure` |
| RC4-002 | High | `scripts/restoreproof_validate.sh:27,82-86,190-202` | EXIT trap replacement risk; row-temp cleanup now uses the existing cleanup handler. | `test_validator_cleanup_trap_is_not_overwritten_by_row_temp_cleanup` |
| RC4-003 | High | `statemachine/restoreproof_drill.asl.json:15-218`, `lambdas/orchestrator.py:168-293,1153-1233` | Execution ownership metadata could be lost; all orchestrator tasks propagate Step Functions execution ARN and lease updates preserve immutable ARN/resource ownership metadata. | `test_every_orchestrator_task_receives_step_functions_execution_id`; lease preservation and changed-ARN rejection tests |
| RC4-004 | High | `scripts/generate_lockfiles.py:261-349,353-436`, `packer/validator-ami.pkr.hcl:7-14` | Substring lock checks accepted fabricated content; structural validators now check pip hashes, Terraform provider locks, and exact Packer plugin source/version. | `test_lockfile_checker_rejects_selected_provider_version_outside_constraint` and malformed-lock negative tests |
| RC4-005 | Medium | `lambdas/orchestrator.py:897-929`, `schemas/ssm_result.v1.schema.json:80-81` | Missing/invalid timings could be silently accepted; requires finite non-negative numeric phase timings and never substitutes RTO for validation duration. | `test_ssm_timing_contract_rejects_missing_null_bool_nan_infinity_and_negative` |
| RC4-006 | Medium | `scripts/verify_row_stream.py:33-128` | Invalid row streams could exit successfully; malformed input, gaps, empty unexpected streams, and hash mismatches now exit nonzero. | `test_row_stream_verifier_exit_code_is_nonzero_for_every_invalid_stream` |
| RC4-007 | Medium | `lambdas/orchestrator.py:131-153,836-900` | SSM compact JSON accepted duplicate keys/non-finite constants; strict JSON parsing now rejects them. | SSM duplicate-key and non-finite timing regression tests |
| RC5-008 | High | `lambdas/orchestrator.py:168-293` | Unconditional lease writes allowed lost updates; creation uses `IfNoneMatch="*"`, updates use ETag `IfMatch`, and bounded CAS retries re-read/merge concurrent metadata. | `test_durable_lease_uses_compare_and_swap_and_retries_concurrent_updates` |
| RC5-009 | Critical | `scripts/teardown_audit.py:58-89,160-330` | Teardown could report clean while resource classes were unverified; clean now requires complete inventory and zero unexpected resources, and API errors propagate. | `test_teardown_audit_is_not_clean_when_any_resource_class_is_unverified`; VPC inventory failure tests |
| RC5-010 | High | `schemas/evidence.v1.schema.json:7-371`, `scripts/verify_evidence.py:46-53,86-130,203-245`, `web/index.html:602,1044-1130,1356-1400,1578-1660`, `lambdas/orchestrator.py:945-1105` | Python and browser now enforce the full Stage 2 schema; builder emits complete fields/cross-field assertions; Python/JS canonical JSON now matches ECMAScript number/string/key-order behavior. | `test_stage2_schema_rejects_missing_fields_unknown_keys_and_invalid_nested_values`; `test_stage2_rejects_digest_alias_drift_and_cross_field_inconsistency`; browser schema/parity tests |
| RC5-011 | High | `scripts/run_scenario.py:127-180` | Recovery harness omitted `pg_amcheck` and standalone row verification and did not stop restored DB before checksums; now runs both validations and cleanly stops before `pg_checksums`. | `test_local_recovery_scenario_runs_pg_amcheck_and_standalone_row_stream_verifier`; hosted PG17 integration job |
| RC5-012 | Critical | `lambdas/orphan_reaper.py:75-117,240-360` | Removed `reaper_eligible` bypass; resource deletion requires both expired lease and conclusive terminal Step Functions status; malformed input, missing ARN, pagination gaps and API errors fail closed. | `test_rc2_durable_lease_requires_expiry_and_terminal_sfn_even_when_reaper_eligible`; missing-ARN and SFN failure tests |
| RC5-013 | High | `infra/bootstrap-oidc/main.tf:15`, `scripts/iac_policy_audit.py:100-105` | Bootstrap root lacked S3 backend; added `backend "s3" {}` and documented local bootstrap followed by state migration with `use_lockfile=true`. | `test_rp6_01_and_rp6_09_bootstrap_iam_split_and_non_wildcard_oidc_sub`; policy POL-13 |
| RC5-014 | High | `scripts/teardown_audit.py:15-140,160-330` | Teardown inventory expanded to VPC/subnet/routes/IGW/SG/NACL, EventBridge targets, IAM roles/policies/profiles/OIDC providers, Budgets and S3, with token pagination and fail-closed truncated-page checks. | `test_teardown_inventory_covers_vpc_iam_budgets_s3_and_eventbridge_targets`; pagination/cycle/fail-closed tests |
| RC5-015 | High | `packer/validator-ami.pkr.hcl:156-157,171-173` | Shell runtime references `${AWS_CLI_OUT}` and `${SSM_VER}` were interpreted as HCL interpolation; escaped so Bash receives the shell runtime variables without Packer HCL interpolation. | `test_packer_shell_runtime_variables_are_escaped_from_hcl_interpolation`; hosted Packer 1.16.3 validate |
| RC5-016 | High | `packer/validator-ami.pkr.hcl:38-68`, `scripts/generate_lockfiles.py:378-436`, `.env.example:4`, `.github/workflows/ci.yml:80-85` | Pinned AWS CLI 2.44.5 ARM64 ZIP SHA-256 (`6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b`) and immutable PostgreSQL 17 digest in Packer defaults. Strict validation rejects missing/mutable pins; CI downloads the official ZIP and compares its computed digest to the committed pin. `.env.example` uses the identical PG17 digest. | `test_packer_pins_current_aws_cli_v2_and_requires_exact_sha256`; `test_lockfile_checker_rejects_mutable_or_missing_packer_artifact_pins`; exact-head Packer CI |
| RC5-017 | High | `lambdas/orphan_reaper.py:196-297` | The reaper trusted a lease body's `run_id` without binding it to `leases/<run_id>.json` and accepted unknown lease schemas; a mismatched stale terminal lease could incorrectly authorize deletion. It now requires schema v1 and exact S3 key/payload identity; mismatches, duplicates and malformed/unknown records become `OWNERSHIP_UNKNOWN` and remain non-reapable. | `test_rc3_10_reaper_rejects_lease_key_payload_run_id_mismatch`; `test_rc3_11_reaper_rejects_unsupported_lease_schema`; exact-head CI #142 |

## Current verified release evidence

- Exact-head GitHub Actions run: `52003518182` — **success**.
- Exact head: `833aa4317ee247a6ef2fa310952c06f18f9be362`.
- Offline unit/regression suite: **158 tests**, 0 failures, 0 errors, 0 skips.
- Structural audit: **29/29** ASL states reachable; 2 workflows parsed.
- Custom IaC policy audit: **24/24** policies pass.
- Checkov: **219 passed, 0 failed, 27 documented skips**.
- TFLint: v0.66.0; all three Terraform roots pass.
- `bash -n` and ShellCheck: pass for all 4 repository `.sh` files.
- Strict lockfile audit: `all_present: true`, `all_valid: true`; `requirements.lock`, all 3 `.terraform.lock.hcl` files, pinned Packer CLI SHA and immutable PG17 digest committed. Packer correctly uses pinned `required_plugins` + `packer init`, not a Terraform-style `.packer.lock.hcl`.
- Packer 1.16.3: plugin init, `packer fmt -check`, and static `packer validate` pass. CI downloaded the official AWS CLI v2.44.5 ARM64 ZIP and verified SHA-256 `6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b` matches the Packer default; the immutable PG17 image default matches the hosted integration digest. The CI validation used a format-valid synthetic AMI ID; it did not query AWS or build an AMI.
- Terraform: fmt and `init -backend=false` + validate pass for all 3 roots.
- Stage 2 valid/invalid/tampered synthetic fixtures pass their verifier expectations; tampered forged-PASS fixture exits 3.
- Hosted PostgreSQL 17 integration: graceful and forced-crash recovery pass; both return watermark 200/200, `INTEGRITY_OK`, `pg_amcheck_status=PASS`, contiguous rows true, SHA-256 row hashes true, zero mismatches; `pg_checksums` reports 0 bad checksums and the cleanup step removes containers, networks and volumes.

## Remaining human / live gates

- Repeat workstation-specific Terraform/Packer/linters and Docker checks on the designated Windows workstation. Hosted Linux CI is strong evidence but is not a claim that the user's Windows environment was executed.
- Packer's hosted `validate` is static and used a synthetic AMI ID; a real current `ap-south-1` AMI ID must be resolved, pinned, and supplied for workstation validation. The actual build is not executed.
- Six independent review roles must each score Design & Implementation Readiness above 9.2/10. No scores or approvals are fabricated; Gate G remains NOT APPROVED.
- Scorecard B (Live AWS Operational Readiness) remains unevaluated until an explicitly authorized live drill. No RTO/RPO or zero-orphan operational claim is made.
- No AWS API calls, credentials, Terraform apply/destroy, Packer build, AWS EBS snapshot drill, or AWS spend occurred during this work.