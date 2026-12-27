# RestoreProof — Six-Role AI Specialist Review

**Review date:** 27 December 2026  
**Repository:** `NAENSTUDIOS/RestoreProof`  
**Branch:** `chatgpt/rc5-engineering` → PR #2 → `integration/rc5`  
**Review type:** Internal AI role-based engineering review; not a human Scorecard A submission.  
**AWS boundary:** No AWS API calls, credential access, IAM changes, deployment, Packer build, resource mutation, live restore, or AWS spend were performed.

> **Governance notice:** This is one AI-assisted review using six specialist role lenses. It is not six autonomous independent agents, not six independent human reviewers, does not satisfy the six-person Scorecard A gate, awards no Phase 3 points, and does not authorize Design Freeze or any live AWS operation.

## Executive disposition

The review inspected the project architecture, orchestration, snapshot parsing, SSM endpoint and instance-role policies, Step Functions flow, orphan reaper, Terraform roots, Packer template, offline test fixtures, policy-as-code checks, cost model, release manifest, README and project governance records.

The code review identified two Medium-severity defense-in-depth/correctness findings and two Low-severity quality/documentation findings. Remediation has been committed to the engineering branch:

| ID | Severity | Finding | Remediation |
|---|---|---|---|
| RP-AI-REV-01 | Medium | Snapshot-set parser did not require a common `StartTime`, unique non-empty source `VolumeId` values, or unique `SnapshotId` values. | Parser now validates the coordinated two-volume snapshot set and known AWS states; regression tests cover malformed and inconsistent sets. |
| RP-AI-REV-02 | Medium | The shared SSM VPC endpoint policy granted wildcard `ssm:*` and `ssmmessages:*` actions despite the validator role using a much narrower action set. | Endpoint policy now allows only the eight SSM Agent and session-channel actions required by the validator role. |
| RP-AI-REV-03 | Low | Packer comment incorrectly described `force_delete_snapshot` as failed-build cleanup. | Set to `false` and corrected the comment to describe the option's AMI deregistration relationship. The policy-as-code gate now asserts that this project keeps `force_delete_snapshot = false`. |
| RP-AI-REV-04 | Low | README and PR description contained stale phase/CI claims and no longer matched the project master status. | README and internal status records reconciled; PR description remains to be refreshed with the final review commit and CI disposition. |

**Review code/remediation commits:** `1d6a1aa116c6d8942efd280b5c2e50bba4845a46`, `da2d72d3cfdc30d7d62d87b13bca528774daefe6`, `ab92744b0dceeee108a29cf3fd842ce6816b23e0`, `90ccfb8f80342ed49c43d418b96d163e58235eaf`, `73ebb5cebd210488bdbc9f4db4e466174c722b5d`, and `5ca635cbab57c2e8b4ffb007ac3dfa1b5510acdb`.  
**Successful post-remediation exact-head CI:** [Run #243](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52129793535) on code-and-documentation head `8a2b8866f6b5bc728dc5aebbcf886d3d21f61156` — **SUCCESS**, all three jobs passed.

## Role 1 — Senior AWS Cloud Engineer / Infrastructure

**Assessment:** The deployment topology is sensibly divided into a persistent bootstrap/state plane, protected evidence plane, and ephemeral private cleanroom plane. The cleanroom design uses a private subnet, no NAT Gateway, no Internet Gateway, S3 Gateway Endpoint for evidence/log transfer, and SSM interface endpoints for private management. EC2 validator requests enforce no public IP, IMDSv2, encrypted gp3 volumes and standard CPU credits.

**Finding RP-AI-REV-02 (Medium, fixed):** The endpoint policy was broader than the validator's actual SSM identity policy. The endpoint policy now limits the allowed action names to:
- `ssm:UpdateInstanceInformation`
- `ssm:GetDocument`
- `ssm:ListInstanceAssociations`
- `ssm:UpdateInstanceAssociationStatus`
- `ssmmessages:CreateControlChannel`
- `ssmmessages:CreateDataChannel`
- `ssmmessages:OpenControlChannel`
- `ssmmessages:OpenDataChannel`

The existing validator principal restriction remains in place. This is least-privilege defense in depth; endpoint policy does not itself grant a role permissions that its identity policy does not allow.

**Residual verification:** Terraform validation and policy scans were successful on the previous accepted baseline. The remediation revision still needs exact-head CI. Actual endpoint connectivity, private DNS resolution and agent registration in Mumbai have not been demonstrated in AWS.

## Role 2 — Senior Solutions Architect

**Assessment:** The three-plane layout has a coherent separation of trust and lifecycle. The architecture explicitly implements **crash-consistent** EBS snapshots for the PostgreSQL data and WAL volumes. The code rejects `QUIESCED` because application freeze/thaw hooks have not been implemented. This scope is honest and preferable to advertising quiesced consistency that the implementation cannot prove.

**Finding RP-AI-REV-01 (Medium, fixed):** EC2 documents that snapshots created by the same multi-volume `CreateSnapshots` request share the same `StartTime`; snapshot records also expose their source `VolumeId` and valid state values. The previous parser did not verify this, and it accepted missing or repeated source volume IDs by substituting an `unreported` key. The parser now requires:
1. Exactly two records: one `pgdata`, one `pgwal`.
2. Distinct non-empty snapshot IDs.
3. Distinct non-empty source volume IDs.
4. Valid timezone-aware `StartTime` values that normalize to the same instant.
5. A known snapshot state; `error` is rejected.
6. No duplicate volume role and no root-volume role.

Regression tests cover the valid pair and mismatched/missing timestamp, missing/duplicate volume ID, duplicate snapshot ID, unknown state, error state and incorrect cardinality. The IaC policy auditor also rejects the old wildcard endpoint actions and requires the exact SSM Agent action family.

**Residual decision:** Do not expand the design statement to “application-consistent” or “quiesced” without freeze/thaw implementation and its own recovery tests. Live restore must later verify the real `StartTime`, source-volume mapping and restored device mapping from AWS responses.

## Role 3 — Senior DevOps Engineer / Platform

**Assessment:** The repository has pinned GitHub Actions, lockfile enforcement, separate OIDC plan/apply identities, static Terraform validation, policy checks, and a documented workstation runner. Local/hosted checks are separated from AWS operations.

**Finding RP-AI-REV-03 (Low, fixed):** The Packer template described `force_delete_snapshot = true` as automatically cleaning failed-build snapshots. HashiCorp documents this option in relation to snapshots associated with AMIs forcibly deregistered by Packer; the prior comment overstated its scope. It is now set to `false`, consistent with the project's retained-AMI lifecycle, and the comment is corrected.

**Residual verification:** Packer has only been statically validated using a synthetic AMI input. That is not proof that the real Amazon Linux 2023 ARM64 AMI exists in `ap-south-1`, and it is not a build. Phase 2 AMI resolution remains blocked by the previously recorded `ssm:GetParameter` denial. No Packer build is authorized.

## Role 4 — Senior SRE / PostgreSQL Recovery

**Assessment:** The orchestrator uses a durable S3 snapshot-operation journal to avoid blind duplicate `CreateSnapshots` calls after an ambiguous response. The orphan reaper requires durable lease evidence, expiry, and conclusive non-running Step Functions execution status; uncertainty fails closed. The state machine contains separate success/failure cleanup paths and verification loops.

**Finding RP-AI-REV-01 (Medium, fixed):** A snapshot pair with the right role tags but an inconsistent creation timestamp or mis-bound source volumes could have passed parsing. The new validation and regression cases close that static contract gap.

**Residual verification:** The previously successful PostgreSQL 17 local/hosted recovery tests establish local graceful and forced-crash WAL recovery, not EBS snapshot crash consistency. There is no live RTO/RPO measurement, AWS NVMe proof, end-to-end SSM proof, or live orphan-reaper proof yet. Report only those outcomes after a separately approved live drill.

## Role 5 — Chief Cloud Security Lead

**Assessment:** The design uses private networking, no inbound SSH, IMDSv2, encrypted volumes, a dedicated validator role, restricted S3 prefixes, Object Lock governance retention, explicit retention/bypass denies, and separate orchestrator/reaper roles. The documented Checkov baseline reported 219 passed, zero failed, and 27 skips; that result belongs to the prior checked revision.

**Finding RP-AI-REV-02 (Medium, fixed):** The endpoint policy wildcard was unnecessarily broad relative to the validator role. It is now narrowed to the eight required action names while retaining the principal ARN condition. The identity policy's two resource-less SSM channel operations remain explicitly scoped by available source-instance conditions where supported.

**Residual verification:** No live IAM Access Analyzer findings, VPC endpoint policy evaluation, role simulation, CloudTrail trace, or live SSM session was run in this review. Static least-privilege review is not a substitute for those proofs. No IAM change to the owner's account is requested or performed by this review.

## Role 6 — Technical Hiring Manager / Portfolio Quality

**Assessment:** RestoreProof has a strong, specific engineering narrative: prove restorability, not merely snapshot existence; enforce separated PostgreSQL data/WAL volumes; demonstrate recovery, integrity checks, durable evidence and cleanup. The reviewed code head now has a complete successful hosted CI run. This is still an offline/local recovery test and must not be presented as a production AWS EBS restore.

**Finding RP-AI-REV-04 (Low, fixed in docs):** README language referred to an earlier Phase 1 state and older CI baseline. README and internal status docs now distinguish offline/local proof, hosted CI proof, static AWS configuration validation and actual live AWS proof; PR #2 description was refreshed to the new branch head and review/CI status.

**Portfolio recommendation:** The demo should visibly label evidence provenance (local synthetic / hosted CI / AWS live). The README and architecture should never describe mock or local recovery as a successful AWS EBS restore. Add a real live drill only after the owner has approved funding, design, IAM, infrastructure and operations.

## Cross-cutting cost and lifecycle review

The historical v1.1 cost-model amounts (including the former one-hour drill, AMI snapshot and interface-endpoint monthly figures) have been withdrawn as a pricing/approval basis because their unit rates, quantities, FX and tax inputs were illustrative and are not a current account quote. The replacement `docs/cost-model.md` lists every billable cost driver and requires a current dated ap-south-1 AWS Pricing Calculator estimate in `docs/phase4-cost-authorization-worksheet.md`. SSM interface endpoints incur hourly and applicable data-processing charges while provisioned; Object Lock evidence, versioned state/evidence objects and retained AMI backing snapshots can keep billing after compute teardown. The Terraform `$5` AWS Budget remains notification-only, not a spending cap.

Given the explicit **₹0 additional AWS spend** constraint, no plan/apply/build/restore/teardown operation is approved by this review. Continue with offline engineering only.

## Evidence boundaries and remaining gates

| Area | Current disposition |
|---|---|
| Phase 1 | Owner-accepted CLOSED, 5/5. Run #241 passes the current reviewed code head's offline and hosted validation gates; the native Windows workstation route and AWS live evidence remain separate. |
| Phase 2 | BLOCKED: IAM administrator must resolve the minimal read-only SSM/EC2 permission issue; no IAM edit by this review. |
| Phase 3 | BLOCKED: six actual independent human Scorecard A submissions (strictly above 9.2/10) and owner Design Freeze remain required. |
| Phase 4 | NOT APPROVED: no signed cost worksheet; funding remains unverified; additional AWS budget remains ₹0. |
| Phase 5 | NOT AUTHORIZED: no infrastructure plan approval or apply. |
| Phase 6 | NOT AUTHORIZED: no Packer build, deployment or live EBS restore. |
| Phase 7 | DEFERRED / NOT AUTHORIZED: no destructive teardown or final release. |

**Final internal disposition:** The original four review findings were remediated and the reviewed candidate passed Run #243 (all three hosted jobs) on `8a2b8866f6b5bc728dc5aebbcf886d3d21f61156`. Subsequent Phase 2 and teardown readiness hardening adds an opt-in read-only AMI verifier, least-privilege IAM policy template, and baseline-aware untagged inventory diff; these later additions require their own exact-head CI before acceptance. No AWS read helper has been executed and no policy has been attached. The test suite proves local/hosted PostgreSQL recovery, not AWS EBS restore. Keep PR #2 open, draft and unmerged until the current code passes CI and the real human/owner gates are completed. This report is not a human approval, not Design Freeze, and not authorization to incur AWS charges.


## Follow-on readiness hardening (outside the six-role finding set)

The following changes were added after the six specialist role review to close the remaining repository-operational/documentation gaps. They are **not** additional independent human reviews and do not change the six-role Scorecard A gate.

| Area | Change | Safety/evidence boundary |
|---|---|---|
| Phase 2 AMI identity | Added `scripts/verify_phase2_ami.ps1` and a contract test. The script is opt-in and invokes only STS GetCallerIdentity, SSM GetParameter for the exact public AL2023 ARM64 parameter and EC2 DescribeImages constrained to owner 137112412989 / Mumbai. | Not executed against AWS; fails closed and does not record account ID/caller ARN. |
| IAM administrator handoff | Added `docs/phase2/phase2-read-only-iam-policy.json`, scoped to one SSM parameter and regional EC2 DescribeImages. | Not attached by this work. The AWS administrator and owner must perform/confirm the external step. |
| Teardown inventory | Added a baseline-diff mode for the full 29-class untagged region/account inventory. Baseline and current inventory must both contain every class; duplicates and missing/extra classes fail closed; baseline save refuses overwrite. | Read-only inventory only. Delta IDs are not proof of RestoreProof ownership; manual ownership review required. Auditor never deletes. |
| Teardown operator process | Replaced automatic destroy wording with saved destroy plan, exact hash/resource review, separate owner approval, and application of only that approved plan. AMI deregistration/backing snapshot deletion has its own approval. | No Terraform plan/destroy or deletion performed. |
| Funding/cost evidence | Withdrew v1.1 illustrative rates/totals/FX/GST amounts from approval guidance. A dated current AWS Pricing Calculator estimate and verified funding coverage are now required. | No live estimate or billing access performed; out-of-pocket budget remains ₹0. |

### Exact-head CI boundary for follow-on work

- Prior full code-and-documentation baseline: [Run #243](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52129793535), commit `8a2b8866f6b5bc728dc5aebbcf886d3d21f61156`, all three jobs passed.
- The expanded 182-test suite and all readiness-hardening checks passed in [Run #265](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52132619249) (`52132619249`) on code commit `5214f6d7c4273115d6a3ae3f372d0c27a21f91f1`: all three jobs succeeded. This includes policy-as-code 24/24; strict lockfiles; Packer 1.16.3 init/fmt/static validation; Terraform formatting and backend-free init/validate for all three roots; Checkov 219 passed / 0 failed / 27 skipped; TFLint; both PowerShell scripts parsing under Windows PowerShell 5.1; and PostgreSQL 17 graceful/forced-crash local recovery.
- Documentation edits after that code commit (README, master status, reviewer tracker, funding options, manifest and this report) require their own final exact-head workflow. Do not state the final branch tip is CI-passing until that workflow is green.

The actual human reviewer tracker remains Pending for all six roles. Phase 3 remains 0/10; Design Freeze remains deferred; Phases 4–7 remain not approved/not authorized; no AWS resource mutation or additional AWS spend is authorized.
