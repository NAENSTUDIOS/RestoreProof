# RestoreProof — RC5 Build & Verification Report

**Project:** PostgreSQL 17 crash-consistent multi-volume EBS recovery assurance  
**Preserved baseline artifact/version:** v6.2-Hardening-RC4  
**Target milestone:** January 30, 2027 (planning target; external gates and approvals apply)  
**Region:** ap-south-1 (Mumbai)  
**Engineering branch:** chatgpt/rc5-engineering  
**PR:** [#2 — Draft RC5](https://github.com/NAENSTUDIOS/RestoreProof/pull/2), open/draft/unmerged  
**Weighted owner-accepted project baseline:** 70/100  
**Additional AWS spend:** ₹0  
**Live AWS status:** NOT DEPLOYED / NOT AUTHORIZED

## Executive status

The latest successful exact-head code-and-documentation workflow is [Run #272](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52133091803) on commit 3a52c151d1292b0d5f7c36ccf68cbfac7522f594. It passed all three jobs:

- 182 offline Python tests.
- Policy-as-code 24/24 and structural graph audit.
- Strict lockfile verification.
- Packer 1.16.3 init/format/static validation with a synthetic AMI input.
- Terraform format and backend-free init/validate for all three roots.
- Checkov 219 passed / 0 failed / 27 documented skips; TFLint passed.
- Windows PowerShell 5.1 parsing of both the Phase 1 runner and Phase 2 AMI helper.
- PostgreSQL 17 graceful and forced-crash/WAL-recovery tests, 200 rows in each scenario, integrity PASS, pg_amcheck PASS, zero row hash mismatches and zero bad page checksums.

Run #272 validates the explicit-opt-in Phase 2 AMI helper contracts, the standalone least-privilege policy document, baseline-aware full-scope teardown comparison, strict 29-class completeness/duplicate checks, baseline overwrite refusal and full untagged-scope capture requirement. The helper was parsed/tested only; it was not executed against AWS, and the policy was not attached. The master-status refresh after commit 3a52 is newer than Run #272 and requires its own exact-head run.

## Findings fixed in the six-role internal AI review

The role-based review found and remediated:
1. **Medium:** snapshot-set validation now requires a shared timezone-aware StartTime, distinct snapshot IDs and distinct source volume IDs for the PGDATA/PGWAL pair.
2. **Medium:** SSM endpoint policy is narrowed from wildcard service actions to the required SSM Agent/session-channel actions.
3. **Low:** Packer force_delete_snapshot setting/comment corrected and guarded by policy-as-code.
4. **Low:** README, project status and reviewer evidence synchronized.

The review was one AI assessment through six specialist role lenses. It is not six independent agents, not six human submissions, does not award Phase 3 points and does not approve Design Freeze. Full report: [docs/phase3-ai-specialist-review-2026-12-27.md](docs/phase3-ai-specialist-review-2026-12-27.md).

## Current hardening additions validated by Run #265

- scripts/verify_phase2_ami.ps1: opt-in helper for only STS caller identity, exact SSM public parameter lookup and owner-constrained EC2 DescribeImages. It validates official owner, AL2023 ARM64 identity and AMI metadata; redacts caller identity in the local report. **Not executed against AWS.**
- docs/phase2/phase2-read-only-iam-policy.json: exact least-privilege policy template for the AWS administrator. It has not been attached.
- tests/test_phase2_ami_script_contract.py: verifies the helper's opt-in and read-only command contract.
- scripts/teardown_audit.py: full account/region baseline-diff capability for untagged-resource inventory. Newly appearing IDs remain ownership-unverified and require manual classification; no deletion is performed.
- tests/test_aws_control_plane.py: tests complete baseline schema, duplicate-ID rejection, and new-resource delta behavior.
- docs/runbook-teardown.md: replaces terraform destroy -auto-approve with a saved destroy plan, owner review, and explicit apply of the exact approved plan.

**Current documentation-head status:** Run #272 passed the synchronized README, Phase 3 review/tracker, funding, manifest, reviewer brief and related documentation on commit 3a52. The master-status refresh commit after Run #272 requires the next exact-head workflow before the final PR head is considered fully validated.

## Verification evidence boundaries

| Area | Proven | Not proven |
|---|---|---|
| PostgreSQL | Local Docker PG17 graceful and forced-crash WAL recovery; 200/200 rows per scenario; checksums and pg_amcheck | AWS EBS multi-volume restore |
| Terraform | Offline format/init/validate of all three roots at Run #272 baseline | Deployed infrastructure or successful live plan/apply |
| Packer | Packer 1.16.3 static validation using synthetic AMI input | Real Mumbai AMI provenance or AMI build |
| IAM / SSM | Static policy review and narrowed endpoint policy | Live IAM policy evaluation, SSM endpoint connectivity or a live session |
| EBS / Nitro | Snapshot request and device-validation code/tests | Real snapshot pair, real Nitro NVMe mapping or live restored-volume identity |
| Evidence | Offline schema/hash/signature verification | Live S3 Object Lock retention/version proof |
| Teardown | Mocked fail-closed tests and baseline-diff logic | Live AWS resource inventory or zero-orphan proof |
| Cost | Billable cost drivers identified; worksheet requires current regional pricing | Verified numeric cost, credits or funding coverage |

The project explicitly implements **crash-consistent** EBS snapshots. Application-quiesced snapshots are not implemented; QUIESCED remains rejected until freeze/thaw integration exists.

## Phase and owner-gate status

| Phase | Status | Required next condition |
|---|---|---|
| 1 — Offline/workstation verification | **Owner-accepted CLOSED (5/5)** | Preserve the accepted Windows symlink skips and Smart App Control limitation. |
| 2 — Regional AMI identity | **BLOCKED** | AWS administrator attaches the exact read-only policy; owner confirms authorization; then run the helper. |
| 3 — Independent Scorecard A | **BLOCKED (0/10)** | Six genuine independent human reviewers each score strictly above 9.2/10; resolve findings; owner signs Design Freeze. |
| 4 — Cost/security/change authorization | **NOT APPROVED** | Current calculator estimate, verified zero-out-of-pocket funding and signed worksheet. Old v1.1 numeric cost figures are withdrawn. |
| 5 — Infrastructure | **NOT AUTHORIZED** | Exact reviewed plan and separate owner approval; no apply now. |
| 6 — Packer/live restore | **NOT AUTHORIZED** | Separate build/deployment/live-drill authorization and funding coverage. |
| 7 — Evidence/teardown/release | **DEFERRED** | Live proof and a separately approved destroy plan; manual ownership classification of all new inventory IDs. |

## Immediate next actions

1. **Phase 2:** an AWS administrator reviews/attaches [the exact Phase 2 read-only policy](docs/phase2/phase2-read-only-iam-policy.json). After owner confirmation, run scripts/verify_phase2_ami.ps1 -ExecuteReadOnlyLookups. No fallback profile, credentials inspection or AWS mutation is allowed.
2. **Phase 3:** send [the reviewer brief](docs/scorecard-a-reviewer-brief.md) to six genuine independent humans. Record their own identities, evidence, scores and signatures in [the Scorecard register](docs/principal-review-board-scorecards.md).
3. **Phase 4:** complete [the cost/funding worksheet](docs/phase4-cost-authorization-worksheet.md) using current AWS Pricing Calculator output. The outdated v1.1 numeric figures are withdrawn.
4. **Phases 5–7:** remain stopped until their separate approvals exist. Teardown must use a saved destroy plan, owner sign-off, and baseline-aware inventory review—not automatic deletion.

## Safety and execution boundary

- No AWS API was called during the current code/documentation hardening.
- No IAM policy was attached or modified.
- No Terraform plan/apply/destroy was executed against AWS.
- No Packer build, deployment, snapshot, restore or evidence publication occurred.
- No AWS spend occurred.
- PR #2 remains open, draft and unmerged.

**Final status:** Engineering improvements are continuing locally. Phase 2 requires the administrator/owner step; Phase 3 requires real humans; Phases 4–7 remain blocked by funding and explicit authorization. Never state that RestoreProof has passed a live AWS EBS restore until it has.