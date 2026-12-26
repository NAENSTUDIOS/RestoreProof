# Gemini RC5 Implementation Mandate — RestoreProof

You are the **Lead Implementation Engineer and independent architecture challenger** for RestoreProof. Do not act as a passive summarizer. Inspect the repository, reproduce defects, make the code changes, add regression tests, run the available checks, commit your work on your assigned branch, and open/update a pull request.

## Project context

- Repository: `NAENSTUDIOS/RestoreProof`
- Current baseline: `main`, release candidate `v6.2-Hardening-RC4`
- Your branch: `gemini/rc5-implementation`
- Integration branch: `integration/rc5`
- ChatGPT's separate branch: `chatgpt/rc5-engineering`
- Target completion: January 30, 2027
- AWS region target: `ap-south-1` (Mumbai)
- Additional AWS development spend: **₹0**

The current `main` baseline is not approved for design freeze. Keep the baseline intact. Do not push implementation commits to `main`.

## Non-negotiable safety constraints

1. **No AWS API calls.**
2. **No Terraform apply or destroy.**
3. **No Packer build.**
4. **No live recovery drill or cloud deployment.**
5. Do not configure or use AWS credentials. Do not request secrets, access keys, session tokens, or private account details.
6. Do not trigger the `.github/workflows/ephemeral-ops.yml` workflow.
7. Do not change workflows to deploy automatically. Offline CI may run only if it cannot access AWS credentials or perform cloud mutations.
8. Do not relax security controls, fail-closed behavior, evidence checks, validation assertions, or tests merely to get a green build.
9. Keep all changes on `gemini/rc5-implementation`; do not force-push, rewrite history, merge, or modify ChatGPT's branch.
10. Never claim a test passed unless you actually ran it and preserve its output.

## Required behavior

- Read the complete repository and its current `README.md`, `BUILD_REPORT.md`, `docs/audit-report.md`, relevant ADRs, workflows, code, schemas, and tests before editing.
- Reproduce every defect independently before fixing it.
- Make minimal, production-correct changes; avoid unrelated refactors and feature expansion.
- Add regression tests that fail before the fix and pass after it.
- Run all feasible offline checks, record exact commands, exit codes, test counts, skipped tests, and environment limitations.
- Keep evidence and documentation synchronized with actual behavior.
- Commit in small, focused commits with descriptive messages.
- Push only your assigned branch and open a draft PR to `integration/rc5`.
- In the PR, include file paths, root causes, changes, test evidence, residual risks, and explicit statements for checks not run.

## Required RC4 audit remediation tasks

The following independent audit findings must be reproduced and fixed or disproven with concrete code evidence. Do not assume the finding text is infallible; inspect the current source and establish actual behavior.

### RC4-001 — Critical: PostgreSQL row-verification query invocation
Review `scripts/restoreproof_validate.sh` and `scripts/verify_row_stream.py`.
- Verify whether psql-specific variable interpolation is being used with `psql -c` in a way unsupported by psql's command contract.
- Replace it with a safe, correctly parameterized psql invocation (for example, a SQL file or supported psql variable mechanism), without shell injection or quoting bugs.
- Verify the verifier receives the expected complete row stream and fails on sequence gaps, malformed JSON, duplicate keys, invalid numeric values, and SHA-256 mismatch.
- Add an integration-style shell test with a stub psql executable to verify arguments, stdin/file handling, and failure propagation.

### RC4-002 — High: Shell EXIT trap / cleanup composition
Review `scripts/restoreproof_validate.sh`.
- Confirm whether the new temporary-file cleanup trap replaces existing mount/container cleanup.
- Consolidate cleanup into one idempotent cleanup function/trap or otherwise preserve every existing cleanup action.
- Preserve the original exit status while reporting cleanup failures safely.
- Test success, verifier failure, psql failure, interruption, and cleanup failure.

### RC4-003 — High: Step Functions execution ARN and lease lifecycle
Review `statemachine/restoreproof_drill.asl.json`, `lambdas/orchestrator.py`, and `lambdas/orphan_reaper.py`.
- Trace execution ARN from Step Functions context into each relevant orchestrator event and durable lease.
- Ensure every lease update preserves immutable ownership fields unless a deliberate state transition changes them.
- Ensure subsequent writes cannot clear `execution_arn`, run identity, or expiration metadata.
- Verify reaper behavior for expired+terminal, expired+running, unexpired, missing ARN, malformed timestamp, DescribeExecution error, and ownership-unknown cases.
- Keep all reaper behavior fail-closed.

### RC4-004 — High: Strict lockfile content validation
Review `scripts/generate_lockfiles.py`.
- Reproduce the reported false-positive using deliberately malformed/fabricated lockfile content.
- Validate actual syntax and expected structure, not just presence of substrings.
- Validate requirements hashes as correctly formatted SHA-256 digests.
- Validate Terraform lockfile provider address, version, constraints, and hashes using a robust parser or available Terraform validation when on a connected workstation.
- Validate the Packer plugin lock file against the actual Packer lock-file structure; do not accept arbitrary text.
- In offline mode, report precisely what can and cannot be proven.
- Add negative tests for empty, truncated, malformed, wrong-provider, wrong-version, invalid-hash, and fabricated lockfiles.

### RC4-005 — Medium: SSM timing contract
Review `schemas/ssm_result.v1.schema.json`, `lambdas/orchestrator.py`, and SSM result parsing/validation paths.
- Verify required timing fields are enforced at the actual runtime boundary, not only declared in a schema.
- Reject booleans, NaN, Infinity, non-numbers, and negative durations.
- Missing required timings must fail closed or be represented explicitly as unavailable; never substitute RTO for recovery-validation duration.
- Add production-dispatch and schema regression tests.

### RC4-006 — Medium: Row-stream verifier exit semantics
Review `scripts/verify_row_stream.py`.
- Confirm every invalid stream or digest mismatch produces a nonzero process exit code.
- Ensure a mismatch cannot be printed while the process exits 0.
- Add subprocess-level tests that assert stdout/stderr, exit code, and no false success message for every failure case.

## Verify closure of prior RC3 findings

Re-check the production paths and regression evidence for all:
- RP-RC3-001: row stream input and canonical SHA-256 verification.
- RP-RC3-002: fail-closed durable S3 run lease and snapshot journal.
- RP-RC3-003: S3 Object Lock future retention, VersionId and immutable evidence.
- RP-RC3-004: two-factor expired lease recovery.
- RP-RC3-005: no silent RTO fallback and strict timing values.
- RP-RC3-006: strict Stage 2 evidence schema and schema-version parity.
- RP-RC3-007: lockfile content integrity and explicit Packer plugin lock.
- RP-RC3-008: Packer source AMI ID/owner binding and pinned selection.
- RP-RC3-009: documentation synchronized with actual implementation and tests.

Do not mark a finding closed based solely on a test name, static substring, or a handoff claim. Trace it through the real production call path and include counterexample tests.

## Required offline verification

Run what is available and record results:
- `python -m compileall -q app scripts lambdas tests`
- `bash -n` on every packaged shell script
- `python scripts/structural_audit.py`
- `python scripts/iac_policy_audit.py`
- `python -m unittest discover -s tests -p "test_*.py" -v`
- `python scripts/generate_lockfiles.py --strict`

Also run static checks available locally (for example shellcheck, Terraform fmt/validate, Packer validate, TFLint, Checkov) only where they are genuinely local/offline and cannot call AWS. Do not claim connected-workstation Gates A–G pass unless executed on the required workstation.

## Pull request requirements

Open a **draft** PR:
- Head: `gemini/rc5-implementation`
- Base: `integration/rc5`
- Title: `RC5: remediate RC4 independent audit findings`

The PR description must contain:
1. Executive summary.
2. Each finding's disposition: FIXED / NOT REPRODUCIBLE / DEFERRED, with rationale.
3. Exact file paths and line references.
4. Regression test names and observed results.
5. Full offline command/result table.
6. Any connected-workstation gate still pending.
7. Security/cost boundary confirmation: zero AWS calls, zero AWS spend, no deployment.
8. Remaining risks and follow-up recommendations.

**Do not merge the PR.** ChatGPT will independently inspect the diff and challenge your fixes. The project owner controls integration and release approval.
