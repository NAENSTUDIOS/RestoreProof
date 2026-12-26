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
| RC5-009 | Critical | `scripts/teardown_audit.py` | Teardown could report clean while resource classes were unverified; VPC API errors were swallowed. Clean now requires complete inventory and no orphans; VPC errors propagate. | `test_teardown_audit_is_not_clean_when_any_resource_class_is_unverified`; `test_teardown_audit_propagates_vpc_inventory_api_errors` |
| RC5-011 | High | `scripts/run_scenario.py`, `README.md` | Local Gate E omitted online `pg_amcheck` and standalone row-stream verification, and left the restored DB running before offline `pg_checksums`. Added `pg_amcheck --all --install-missing`, recovered-row export plus `verify_row_stream.py`, and a clean stop before checksum verification. | `test_local_recovery_scenario_runs_pg_amcheck_and_standalone_row_stream_verifier` |

## Open source-contract item

| ID | Severity | File(s) | Finding | Required closure |
|---|---|---|---|---|
| RC5-010 | High | `schemas/evidence.v1.schema.json`, `scripts/verify_evidence.py`, `web/index.html` | The schema is strict, but the Python verifier and browser classifier do not execute the complete JSON Schema contract. They check important semantics and digests but can accept some schema-invalid shapes. | Add full Stage 2 schema validation in Python and browser, plus cross-runtime tests for required fields, root `additionalProperties: false`, nested constraints, and schema-version const. |

## Verification status

- Latest exact-head GitHub Actions run `51981256602` on `7b3ab7847f43a87763f56b7128035c1366e2fd2d`: success.
- Unit tests: 141, 0 failures, 0 errors, 0 skips.
- Checkov: 219 passed, 0 failed, 27 documented skips.
- TFLint 0.66.0, ShellCheck, Terraform fmt/validate (all three roots), structural audit, custom IaC audit, and synthetic evidence checks passed.
- Gate A strict lockfiles, workstation Terraform/Packer checks, workstation linters, Docker Compose PostgreSQL 17 integration, and Design Freeze remain open.
- No AWS API calls, credentials, Terraform apply/destroy, Packer build, or live recovery drill have been executed.