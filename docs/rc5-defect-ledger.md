# RestoreProof RC5 defect ledger

**Branch:** `chatgpt/rc5-engineering`  
**Baseline:** `main` / `baseline/v6.2-hardening-rc4`  
**Source candidate:** `v6.2-Hardening-RC5`  
**Status:** Source hardening in progress; Design Freeze NOT APPROVED.

| ID | Severity | File(s) | Root cause / remediation | Regression coverage |
|---|---|---|---|---|
| RC4-001 | Critical | `scripts/restoreproof_validate.sh`, `scripts/dump_recovered_rows.sh` | Fragile psql interpolation/stdin collision; moved row export to psql stdin with quoted variable substitution and mode-0600 temp file. | `test_dump_recovered_rows_uses_psql_stdin_variables_and_propagates_failure` |
| RC4-002 | High | `scripts/restoreproof_validate.sh` | EXIT trap replacement risk; row-temp cleanup now uses the existing cleanup handler. | `test_validator_cleanup_trap_is_not_overwritten_by_row_temp_cleanup` |
| RC4-003 | High | `statemachine/restoreproof_drill.asl.json`, `lambdas/orchestrator.py` | Lease ownership metadata could be lost; propagated Step Functions execution ARN and merged immutable ownership/resource metadata. | `test_every_orchestrator_task_receives_step_functions_execution_id`; `test_durable_lease_updates_preserve_execution_arn_and_merge_resource_ids`; `test_durable_lease_rejects_missing_or_changed_execution_arn` |
| RC4-004 | High | `scripts/generate_lockfiles.py`, `packer/validator-ami.pkr.hcl` | Substring lock checks accepted fabricated content; structural checks now validate pip hashes, Terraform provider lock content, and exact Packer plugin source/version. | `test_lockfile_checker_rejects_selected_provider_version_outside_constraint` |
| RC4-005 | Medium | `lambdas/orchestrator.py`, `schemas/ssm_result.v1.schema.json` | Invalid/missing timings could be silently accepted; requires finite non-negative numeric timing values and no RTO substitution. | `test_ssm_timing_contract_rejects_missing_null_bool_nan_infinity_and_negative` |
| RC4-006 | Medium | `scripts/verify_row_stream.py` | Invalid row streams could exit successfully; malformed streams, gaps, and digest mismatches now exit nonzero. | `test_row_stream_verifier_exit_code_is_nonzero_for_every_invalid_stream` |
| RC4-007 | Medium | `lambdas/orchestrator.py` | SSM compact JSON accepted duplicate keys/non-finite constants; strict JSON parser now rejects them. | `test_ssm_timing_contract_rejects_missing_null_bool_nan_infinity_and_negative` |
| RC5-008 | High | `lambdas/orchestrator.py` | Unconditional lease writes allowed lost updates under concurrent activity; added S3 conditional create/update with bounded compare-and-swap retries. | `test_durable_lease_uses_compare_and_swap_and_retries_concurrent_updates` |
| RC5-009 | Critical | `scripts/teardown_audit.py` | Teardown initially could report clean while resource classes were unverified; VPC API errors were swallowed. Clean now requires complete inventory, all relevant resource classes, and no unexpected resources. | `test_teardown_audit_is_not_clean_when_any_resource_class_is_unverified`; `test_teardown_audit_propagates_vpc_inventory_api_errors`; complete regional/global inventory tests |
| RC5-011 | High | `scripts/run_scenario.py`, `README.md` | Local Gate E omitted online `pg_amcheck` and standalone row-stream verification, and left the restored DB running before offline `pg_checksums`. Added `pg_amcheck --all --install-missing`, recovered-row export plus `verify_row_stream.py`, and a clean stop before checksum verification. | `test_local_recovery_scenario_runs_pg_amcheck_and_standalone_row_stream_verifier` |
| RC5-012 | Critical | `lambdas/orphan_reaper.py`, `tests/test_v62_hardening.py`, `tests/test_aws_control_plane.py` | Removed the `reaper_eligible` bypass. Every resource deletion now requires a well-formed lease with `lease_expires_utc <= now_utc` AND a conclusively terminal `DescribeExecution` result. Missing `STATE_MACHINE_ARN`, malformed active-execution input, duplicate JSON keys, pagination gaps, and SFN errors fail closed. | `test_rc2_durable_lease_requires_expiry_and_terminal_sfn_even_when_reaper_eligible`; `test_rc2_reaper_fails_closed_when_state_machine_arn_missing`; strict SFN error/duplicate-input tests. |
| RC5-013 | High | `infra/bootstrap-oidc/main.tf`, `scripts/iac_policy_audit.py`, `docs/jan20-execution-playbook.md` | The bootstrap Terraform root lacked the S3 backend despite the three-root remote-state requirement. Added backend `s3 {}`; the playbook now specifies local `init -backend=false` for first bootstrap, then `init -migrate-state` to S3 with `use_lockfile=true`. | `test_rp6_01_and_rp6_09_bootstrap_iam_split_and_non_wildcard_oidc_sub`; POL-13 requires all 3 roots to declare S3 backend. |
| RC5-014 | High | `scripts/teardown_audit.py`, `tests/test_aws_control_plane.py` | Expanded teardown inventory beyond 14 resource classes to cover VPC subnets/routes/IGWs/SGs/NACLs, EventBridge targets, IAM roles/policies/profiles/OIDC providers, Budgets, and regional S3 buckets. Added token/Marker pagination fallback and fail-closed truncated-page handling. | `test_teardown_inventory_covers_vpc_iam_budgets_s3_and_eventbridge_targets`; `test_teardown_pagination_fallback_uses_next_token_and_rejects_token_cycles`; fail-closed inventory tests. |

## Open source-contract item

| ID | Severity | File(s) | Finding | Required closure |
|---|---|---|---|---|
| RC5-010 | High | `schemas/evidence.v1.schema.json`, `scripts/verify_evidence.py`, `web/index.html`, `lambdas/orchestrator.py` | Python and browser now enforce the complete Stage 2 schema; Python and browser canonical JSON use ECMAScript-compatible number rendering; builder emits all required schema fields and cross-field integrity checks. | Stage 2 schema adversarial Python tests; browser Node parity/validation tests; three synthetic chain fixtures rehashed under canonical format. |

## Verification status

- Latest exact-head GitHub Actions run `51981933263` on `c273e41b83d36dd1a8bb883a7ce1bc9d20268cf9`: success.
- Unit tests: 141, 0 failures, 0 errors, 0 skips.
- Checkov: 219 passed, 0 failed, 27 documented skips.
- TFLint 0.66.0, ShellCheck, Terraform fmt/validate (all three roots), structural audit, custom IaC audit, and synthetic evidence checks passed.
- Gate A hosted lock-generation workflow passed: `requirements.lock` and all three `.terraform.lock.hcl` files are present and structurally valid; Packer Amazon plugin v1.3.3 initialized under Packer v1.16.3. Workstation Gate B/C/D evidence and the Docker Compose PG17 integration drill remain open.
- No AWS API calls, credentials, Terraform apply/destroy, Packer build, or live recovery drill have been executed.