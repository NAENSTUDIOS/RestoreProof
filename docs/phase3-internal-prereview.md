# RestoreProof — Phase 3 Internal Engineering Pre-Review & Reviewer Tracker

> **INTERNAL ENGINEERING PRE-REVIEW — NOT A HUMAN SCORECARD A ACCEPTANCE**  
> This document does **not** substitute for six real independent human reviewers, does **not** award Phase 3 points (`0/10`), and does **not** authorize Design Freeze.

**Original review baseline:** `5e12c12bb23bffc98c469048064f23cb5e37f13a`  
**Reviewer instructions:** [`scorecard-a-reviewer-brief.md`](scorecard-a-reviewer-brief.md)  
**Official Scorecard A register:** [`principal-review-board-scorecards.md`](principal-review-board-scorecards.md)

---

## 1. Independent Human Reviewer Acquisition Tracker

| Role | Candidate | Expertise evidence | Invitation | Response | Formal Scorecard A |
|---|---|---|---|---|---|
| Senior AWS Cloud Engineer | Pending | Pending | Pending (owner approval required before sending) | Pending | Pending |
| Senior Solutions Architect | Pending | Pending | Pending (owner approval required before sending) | Pending | Pending |
| Senior DevOps Engineer | Pending | Pending | Pending (owner approval required before sending) | Pending | Pending |
| Senior SRE | Pending | Pending | Pending (owner approval required before sending) | Pending | Pending |
| Chief Cloud Security Lead | Pending | Pending | Pending (owner approval required before sending) | Pending | Pending |
| Technical Hiring Manager | Pending | Pending | Pending (owner approval required before sending) | Pending | Pending |

No external invitations have been sent. No reviewer names, affiliations, scores, or signatures are fabricated.

---

## 2. Six Specialist AI Internal Reviews (`AI INTERNAL REVIEW — NOT A HUMAN SCORECARD A ACCEPTANCE`)

> Audited directly against commit `5e12c12bb23bffc98c469048064f23cb5e37f13a` (Run #226 / `52109386930` SUCCESS). **No Critical or High defects found.** One Medium defense-in-depth recommendation is logged below.

1. **AWS Infrastructure (AI Internal Review):**
   - Verified 3 Terraform roots (`infra/bootstrap-oidc`: `12` resources / `3` data; `infra/evidence`: `8` resources / `1` data; `infra/cleanroom`: `35` resources / `9` data; total `55` managed `resource` blocks).
   - Confirmed zero `aws_nat_gateway`, zero `aws_internet_gateway`, zero `0.0.0.0/0` or `::/0` routes, and zero `unlimited` CPU credit settings across `infra/*/main.tf`.
   - *Finding:* **None (Critical/High).** Live Nitro NVMe mapping and real `ap-south-1` AMI provenance remain pending Phases 2 & 6.
2. **Solutions Architecture (AI Internal Review):**
   - Clean three-plane separation (persistent OIDC/state bootstrap, immutable Object Lock evidence vault, ephemeral single-AZ cleanroom).
   - ADRs `ADR-001` through `ADR-005` cover cleanroom vs AWS Backup, VPCE isolation, PG17 crash consistency, canonical digest signing, and quiesced trade-offs.
   - *Finding:* **None (Critical/High).** Design Freeze remains **DEFERRED** per owner decision.
3. **DevOps (AI Internal Review):**
   - All GitHub Actions pinned to 40-char SHAs (`POL-12`); separate plan/apply OIDC roles (`POL-14`); strict lockfile audit (`all_present: true, all_valid: true`); `.gitattributes` enforces LF for `*.sh` and CRLF for `*.ps1`; Windows Phase 1 runner has UTF-8 BOM and parses with `0` errors in PS `5.1`.
   - *Finding:* **None (Critical/High).**
4. **SRE (AI Internal Review):**
   - Step Functions ASL `29/29` states reachable; S3 lease uses compare-and-swap (`IfNoneMatch`/`IfMatch`); 6-hour orphan reaper requires expired lease AND conclusive terminal SFN execution status; `teardown_audit.py` audits `29` resource classes fail-closed.
   - Local Docker Desktop PG17 graceful & forced-crash scenarios both recovered `200/200` rows, `INTEGRITY_OK`, `pg_amcheck=PASS`, `pg_checksums: Bad checksums: 0`, 0 mismatches.
   - *Finding:* **None (Critical/High).** Live RTO/RPO measurement remains pending Phase 6.
5. **Cloud Security (AI Internal Review):**
   - `iac_policy_audit.py` **24/24 PASS**; Checkov `3.2.389` **219 passed / 0 failed / 27 skipped**.
   - `s3:BypassGovernanceRetention` appears **only** in explicit `Deny` statements (`infra/bootstrap-oidc/main.tf:181`, `infra/evidence/main.tf:193`).
   - Only `1` `resources = ["*"]` block exists across all Terraform roots (`infra/cleanroom/main.tf:165`, `ssm_vpce_policy`), strictly conditioned with `ArnEquals aws:PrincipalArn == aws_iam_role.validator.arn`.
   - *Finding (LOW/MEDIUM — defense-in-depth, non-blocking):* `ssm_vpce_policy` (`infra/cleanroom/main.tf:164`) grants `actions = ["ssm:*", "ssmmessages:*"]` to the validator role; consider scoping to the exact SSM Agent session/message actions before Phase 4 Design Freeze.
6. **Cost Engineering (AI Internal Review):**
   - Itemized `ap-south-1` model (`docs/cost-model.md`) and funding analysis (`docs/funding/FUNDING_OPTIONS_AND_ZERO_SPEND_PLAN.md`) accurately flag SSM Interface Endpoints (`~$16.06/mo` pre-tax / `₹1,759.21/mo` incl. 18% GST in 1 AZ) as primary orphan-leak risk and warn that the `$5` AWS Budget is notification-only.
   - *Finding:* **None (Critical/High).** Live AWS spend remains strictly **₹0** (`BLOCKER-004`).

### Defect fixed in prior commit (`5e12c12`)
- `docs/release/PHASE5_RESOURCE_AND_DEPLOYMENT_MANIFEST.md` listed `11` resources for `infra/bootstrap-oidc` and `33` resources for `infra/cleanroom`; programmatic count confirmed **12** and **35** respectively (`55` total `resource` blocks, `13` `data` blocks). Corrected in `5e12c12`.


---

## 3. Addendum — completed six-role AI specialist review (27 December 2026)

The detailed report is [`phase3-ai-specialist-review-2026-12-27.md`](phase3-ai-specialist-review-2026-12-27.md).

This addendum **supersedes the earlier “No Critical or High defects found” overall conclusion**. A second implementation-level pass found two Medium and two Low findings:

| ID | Severity | Role lenses | Finding | Status |
|---|---|---|---|---|
| RP-AI-REV-01 | Medium | Solutions Architecture; SRE | Snapshot parsing accepted an inconsistent/missing shared `StartTime`, missing or duplicated source `VolumeId`, and duplicated `SnapshotId`. | Fixed in orchestrator; regression cases added. |
| RP-AI-REV-02 | Medium | AWS Infrastructure; Cloud Security | SSM VPC endpoint policy used `ssm:*` / `ssmmessages:*` despite a narrower validator role. | Fixed: endpoint allow-list narrowed to eight required actions. |
| RP-AI-REV-03 | Low | DevOps / Platform | Packer `force_delete_snapshot` comment overstated failed-build cleanup semantics. | Fixed: set false and corrected the comment. |
| RP-AI-REV-04 | Low | Technical Hiring Manager | README phase/CI status lagged behind owner-accepted Phase 1 and the newer master status. | README, master status, review report and PR description reconciled with successful Run #241. |

**Remediation code commits:** `1d6a1aa116c6d8942efd280b5c2e50bba4845a46` and `da2d72d3cfdc30d7d62d87b13bca528774daefe6` (the latter extends policy-as-code to enforce the endpoint action allow-list and Packer retained-AMI setting).  
**Review report commit:** `d6ed029b41159c3864b9e9d33748859cfa174917`.  
**Successful exact-head CI after the original review fixes:** [Run #243](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52129793535) on reviewed code-and-documentation head `8a2b8866f6b5bc728dc5aebbcf886d3d21f61156` — **SUCCESS**, all three jobs passed. The run reports 174 tests, policy audit 24/24, Checkov 219/0/27 skips, all three Terraform roots valid, Packer static validation, Windows PowerShell 5.1 parsing, and graceful/forced-crash PostgreSQL 17 recovery. Earlier CI failures #234 and #238–#240 were corrected before Run #241; Runs #241 and #243 then passed.

### Six role dispositions

1. **Senior AWS Cloud Engineer:** Private, no-NAT/no-IGW cleanroom topology is appropriate for the stated isolation goal. Endpoint policy now mirrors the validator's required SSM/ssmmessages action set. Live endpoint/DNS/agent connectivity still needs authorized AWS proof.
2. **Senior Solutions Architect:** Crash-consistent-only design scope is explicit; quiesced mode remains unimplemented and rejected. Snapshot response validation now enforces the shared timestamp and distinct volume/snapshot identities.
3. **Senior DevOps Engineer:** Workflow SHA pinning, lockfiles and separate plan/apply identities are strong controls. Packer lifecycle wording/setting corrected. New source revision awaits exact-head CI; synthetic AMI validation does not establish regional AMI provenance.
4. **Senior SRE:** Durable snapshot-operation journal, bounded reconciliation, lease expiry plus terminal SFN protection, and fail-closed cleanup behavior are strong offline controls. Live RTO/RPO, EBS recovery and reaper behavior remain unproven.
5. **Chief Cloud Security Lead:** Validator role is already scoped; the endpoint policy is now narrowed as an additional defense-in-depth boundary. No live policy simulation, Access Analyzer or CloudTrail proof was performed.
6. **Technical Hiring Manager:** Project has a clear evidence-first recovery narrative. README and master status now distinguish local/hosted/static checks from AWS live proof. Keep demo claims constrained to evidence actually produced.

### Governance and release boundary

These are six role-based assessments by one AI reviewer, **not six independent agents or six independent humans**. The actual human reviewer tracker above remains Pending for all six people; Phase 3 remains `0/10`; no Design Freeze is granted. Run #241 validates only code/offline/hosted checks; it is not AWS live evidence. The ₹0 additional-spend restriction remains unchanged. Phases 4–7 are not authorized. PR #2 remains open, draft and unmerged.


---

## 4. Post-review readiness hardening (27 December 2026)

These are additional code/documentation improvements following the six-role review; they do not change the six-person Scorecard A requirement or the owner authorization gates.

1. **Phase 2 read-only verifier prepared:** `scripts/verify_phase2_ami.ps1` requires the explicit `-ExecuteReadOnlyLookups` switch and contains only the previously authorized read-only STS caller-identity, exact SSM public-parameter and EC2 DescribeImages calls. It validates official owner, Mumbai region, ARM64 architecture, AMI state/type/virtualization/root device and does not log account ID or caller ARN. It was **not executed against AWS**.
2. **Least-privilege IAM policy prepared:** `docs/phase2/phase2-read-only-iam-policy.json` grants only SSM GetParameter on the single public parameter and EC2 DescribeImages conditioned on `ec2:Region=ap-south-1`. It has **not been attached**; the AWS administrator and owner must arrange/confirm it.
3. **Teardown baseline delta added:** `scripts/teardown_audit.py` can save a complete regional/account-global untagged inventory before a future approved deployment and compare the post-drill inventory against that baseline. It preserves all 29 resource classes, rejects malformed/incomplete baseline inputs, and never deletes resources. Newly appearing IDs are only candidates and require manual ownership verification.
4. **Teardown regression tests added:** `tests/test_aws_control_plane.py` checks exact 29-class baseline completeness, duplicate-ID rejection and new-ID delta behavior.
5. **Teardown runbook hardened:** `docs/runbook-teardown.md` no longer directs an automatic `terraform destroy -auto-approve`; it requires a saved destroy plan, exact hash/resource review, separate owner approval, application of the exact saved plan, and manual reconciliation of baseline deltas. AMI/snapshot deregistration is separately approved.
6. **Historical costs withdrawn:** `docs/cost-model.md` and BLOCKER-004 no longer present v1.1 illustrative drill/endpoint amounts as current prices. A dated AWS Pricing Calculator estimate with exact architecture dimensions and verified funding coverage is required; additional out-of-pocket remains ₹0.

**Latest accepted validation boundary:** Run #243 is the latest fully successful baseline before these subsequent readiness-hardening commits. The new Phase 2 helper, IAM policy test, teardown baseline-delta code/tests, CI parsing changes and synchronized docs must pass a new exact-head CI run before they are accepted. Phase 2 has not been run live and Phases 4–7 remain not approved/not authorized.


---

## 5. Latest hardening CI and owner gate status (27 December 2026)

**Code changes tested in [Run #265](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52132619249):** commit `5214f6d7c4273115d6a3ae3f372d0c27a21f91f1`. All three jobs completed successfully:
- The 182-test offline suite passed, including the new Phase 2 IAM policy/helper contracts and baseline-diff teardown tests.
- Policy-as-code 24/24, structural audit, strict lockfile and synthetic evidence checks passed.
- Packer 1.16.3 init/format/static validate passed with a synthetic AMI input.
- Terraform format and backend-free init/validate passed for all three roots.
- Checkov passed 219 / 0 failed / 27 documented skips; TFLint passed.
- Windows PowerShell 5.1 parsed both the Phase 1 and Phase 2 PowerShell scripts.
- PostgreSQL 17 graceful and forced-crash local recovery both passed; each scenario restored 200 rows with integrity PASS, pg_amcheck PASS and zero bad page checksums.
- Subsequent docs-only synchronization commits (including README, master status, the reviewer report/tracker, funding-options rewrite and Phase 5 manifest) require a new exact-head run before they become the final verified branch baseline.

### Remaining human and external gates

- Phase 2: administrator attaches the exact `docs/phase2/phase2-read-only-iam-policy.json`; owner reconfirms the existing limited read-only AWS authorization; only then may `scripts/verify_phase2_ami.ps1 -ExecuteReadOnlyLookups` be run. It has not been executed.
- Phase 3: all six genuine human reviewer rows above remain Pending. AI assessments cannot be entered as human scores or signatures.
- Phase 4: no current dated AWS Pricing Calculator estimate or verified eligible funding is recorded. Old illustrative rates and totals are withdrawn; additional out-of-pocket remains ₹0.
- Phases 5–7: remain NOT AUTHORIZED / DEFERRED. No deployment, build, restore, destructive teardown or release action has been taken.

The teardown baseline process is a read-only comparison and a manual ownership-review aid; it is not a deletion mechanism. A newly appearing untagged resource must never be automatically assumed to belong to RestoreProof.
