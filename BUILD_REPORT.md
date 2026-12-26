# RestoreProof — Build and Verification Report (`v6.2-Hardening-RC4`)

**Artifact:** `RestoreProof-v6.2-Hardening-RC4`  
**Region:** `ap-south-1` (Mumbai) primary  
**Target Completion Date:** January 30, 2027  
**Cloud Status:** Zero AWS API calls, credentials, resources, IAM changes, Terraform applies/destroys, Packer builds, or cloud charges were executed in this build (₹0 local development spend).  
**Freeze Status:** **NOT FROZEN** — Offline verification passes; Connected Workstation Gates A–G remain required before Design Freeze or AWS deployment.

## RC3 Independent Audit Closures (`RP-RC3-001` through `RP-RC3-009`)

All 9 findings from the independent RC3 audit have been remediated and covered by automated regression tests (`TestV62RC4AuditClosures` in `tests/test_v62_hardening.py`):

| ID | Severity | Closure Summary |
| :--- | :--- | :--- |
| `RP-RC3-001` | Critical | Extracted standalone `scripts/verify_row_stream.py` (`--input` file or stdin, strict JSON parsing, `1..N` contiguity, canonical SHA-256 recomputation). Updated `scripts/restoreproof_validate.sh` to dump `psql` rows to a `0600` temp file (cleaned on `trap`) and invoke `verify_row_stream.py --input` — eliminating the pipe+heredoc stdin collision. Baked into `packer/validator-ami.pkr.hcl`. |
| `RP-RC3-002` | High | Hardened `lambdas/orchestrator.py`: `_persist_run_lease(..., require_durable=True)` and `reconcile_create_snapshots(..., require_s3_journal=True)` fail closed when `LEASE_BUCKET`/`EVIDENCE_BUCKET` or S3 client is unavailable. Both `create_snapshots` and `launch_cleanroom` persist durable leases before mutating EC2. |
| `RP-RC3-003` | High | Hardened `verify_s3_evidence_version()` to parse `RetainUntilDate` as timezone-aware UTC and require `retain_until_utc > now_utc`. `dispatch_action("write_evidence")` requires non-empty `VersionId`, runs `verify_s3_evidence_version(..., verify_retention=True)`, and requires both `digest_matches` and `retention_verified` before returning `WRITTEN_IMMUTABLE`. |
| `RP-RC3-004` | Medium | Implemented two-factor expired-lease orphan recovery in `lambdas/orphan_reaper.py` (`discover_terminal_execution_arns()` + `_check_lease_protection()`): expired `CREATED`/`ACTIVE`/`CLEANUP_IN_PROGRESS` leases become eligible ONLY when `lease_expires_utc <= now_utc` AND SFN `DescribeExecution` conclusively confirms a terminal status (`SUCCEEDED`/`FAILED`/`TIMED_OUT`/`ABORTED`), staying fail-closed on running, missing ARN, SFN errors, or malformed timestamps. |
| `RP-RC3-005` | Medium | Removed silent `rto_seconds` fallback for `recovery_validation_duration_seconds` in `lambdas/orchestrator.py`; added strict finite non-negative numeric validation (rejecting `bool`, `NaN`, `Inf`, negatives); leaves `recovery_validation_duration_seconds = None` when either validation timing input is missing; added both fields to `schemas/ssm_result.v1.schema.json`. |
| `RP-RC3-006` | Medium | Set root `"additionalProperties": false` in `schemas/evidence.v1.schema.json`, locked `schema_version` strictly to `const: "restoreproof.evidence.v1"` (removing unsupported `"1.0"`), and enumerated all valid top-level fields plus an explicit `extensions` object. |
| `RP-RC3-007` | Medium | Updated `scripts/generate_lockfiles.py` to validate non-empty hash/provider content (`--hash=sha256:` in `requirements.lock`; AWS provider + `hashes = [` in all 3 `.terraform.lock.hcl` files) and added explicit `packer_plugin_lock` (`packer/.packer.lock.hcl`) verification separate from `packer_template_present`. |
| `RP-RC3-008` | Medium | Replaced bare `source_ami = var.source_ami_id` in `packer/validator-ami.pkr.hcl` with `source_ami_filter` binding `image-id = var.source_ami_id`, `architecture = "arm64"`, `owners = [var.source_ami_owner]`, and `most_recent = false`. |
| `RP-RC3-009` | Low | Synchronized `README.md`, `BUILD_REPORT.md`, and `docs/jan20-execution-playbook.md` with `v6.2-Hardening-RC4`, `24` IaC policy rules, `29` ASL states, `128` offline tests, pending Connected Workstation Gates A–G, and January 30, 2027 target completion date. |

## Offline Verification Executed in Sandbox Environment

| Check | Result | Detail |
| :--- | :--- | :--- |
| Python compilation | PASS | `python3 -m compileall -q app scripts lambdas tests` (exit `0`) |
| Shell syntax | PASS | `bash -n` across all packaged `.sh` files (exit `0`) |
| Structural audit | PASS | `python3 scripts/structural_audit.py` — **29/29 ASL states reachable**, 2 workflows parsed, HCL structural checks passed |
| Policy-as-Code static gate | PASS | `python3 scripts/iac_policy_audit.py` — **24/24 PASS** (exit `0`) |
| Unit, Control-Plane, Verifier, Hardening & Parity tests | PASS | `python3 -m unittest discover -s tests -p "test_*.py" -v` — **128 passed**, 0 failed, 0 errors, 0 skipped |
| Supply-chain lockfile gate (`--strict`) | PENDING | `python3 scripts/generate_lockfiles.py --strict` exits `1` (offline VM has no internet/Terraform/Packer/pip-compile; must run on connected workstation) |

## Required Connected Workstation Gates Before Design Freeze (Gates A–G)

1. **Gate A (Supply-Chain Lockfiles):** Run `py scripts/generate_lockfiles.py --apply` and confirm `py scripts/generate_lockfiles.py --strict` exits `0` (`all_valid: true`).
2. **Gate B (Terraform Validation):** Run `terraform init -backend=false && terraform validate` across `infra/bootstrap-oidc`, `infra/evidence`, and `infra/cleanroom`.
3. **Gate C (Packer Validation):** Run `packer init packer/validator-ami.pkr.hcl` and `packer validate` with real pinned `source_ami_id`, `aws_cli_zip_sha256`, and `postgres:17-bookworm@sha256:<64-hex>`.
4. **Gate D (Static Linters & Security Scanners):** Run `tflint`, `checkov`, and `shellcheck` with zero unapproved high/critical findings.
5. **Gate E (Docker Compose PostgreSQL 17 Integration):** Run `docker compose up -d --build --wait db api`, `graceful` and `crash` scenarios, `verify_row_stream.py`, `pg_amcheck`, and `pg_checksums`.
6. **Gate F (GitHub Actions CI):** Push locked branch and confirm `.github/workflows/ci.yml` passes cleanly on GitHub-hosted runners.
7. **Gate G (Design Freeze Sign-Off):** Present workstation gate evidence to the six-person Principal Engineering Review Board before authorizing any AWS deployment.
