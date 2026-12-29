# RestoreProof — Project Master Status

**Repository:** NAENSTUDIOS/RestoreProof  
**Local path:** C:\\Users\\nasir\\Projects\\RestoreProof  
**Engineering branch:** chatgpt/rc5-engineering (PR #2 → integration/rc5, open, draft, unmerged)  
**Last successful exact-head baseline before this status refresh:** f6adbb8d5568814dbf23c53581e94ca24791a007 ([Run #279](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52133637186))  
**Target AWS region:** ap-south-1 (Mumbai)  
**Last updated:** 27 December 2026  
**Authorization:** Controlled zero-spend completion route. Phase 2 read-only STS/SSM/EC2 lookups remain authorized only after the owner confirms the intended permission is attached and the existing authorization remains active. No IAM change is authorized. Design Freeze is deferred. Phase 4 worksheet is not approved. Phases 5–7 are not authorized.  
**Additional AWS spend budget:** ₹0. The Terraform $5 Budget is notification-only, not a spending cap.

---

## 1. Git and CI state

- **Last successful exact-head hosted CI:** [Run #279](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52133637186) on branch head `f6adbb8d5568814dbf23c53581e94ca24791a007` — **SUCCESS**, all three jobs passed.
- **Run #279 results:** 182 offline tests; policy-as-code 24/24; structural graph and strict lockfile checks PASS; ShellCheck PASS; Packer 1.16.3 plugin init/format/static validate PASS with synthetic AMI input; Terraform fmt and backend-free init/validate PASS for all three roots; Checkov 219 passed / 0 failed / 27 documented skips; TFLint PASS; both Phase 1 and Phase 2 scripts parse in Windows PowerShell 5.1; PostgreSQL 17 graceful and forced-crash local recovery each restored 200 rows, `INTEGRITY_OK`, `pg_amcheck=PASS`, zero row hash mismatches and zero bad checksums.
- Run #279 also verifies the Phase 2 helper and administrator-policy tests, complete 29-class teardown baseline delta, rejection of duplicate/missing/extra resource classes, full untagged-scope requirement and baseline overwrite protection. The helper has been parsed and unit-tested only; it has not been executed against AWS and the IAM policy has not been attached.
- The current master-status refresh and PR synchronization after Run #272 will be checked by a new exact-head workflow; do not claim this latest branch tip is green until that run succeeds.
- No AWS API calls, credential inspection, IAM changes, Terraform plan/apply/destroy, Packer build, deployment, snapshot/restore, evidence publication or AWS spend occurred while preparing these changes.
- Weighted owner-accepted baseline remains **70/100**: Phase 1 closed 5/5; 30 points remain across Phases 2–7.

---

## 2. Phase status matrix

| Phase | Name | Weight | Status | Earned | Blocking item |
|---|---|---:|---|---:|---|
| 1 | Workstation and offline verification | 5 | CLOSED | 5/5 | Owner accepted the documented run on 27 Dec 2026, including two Windows WinError 1314 symlink skips and the Smart App Control limitation (BLOCKER-001). |
| 2 | Regional AWS AMI identity verification | 5 | BLOCKED | 0/5 | Active principal previously received AccessDenied on SSM GetParameter. Administrator must attach the exact read-only policy; owner must confirm authorization before running the helper. |
| 3 | Six independent human Scorecard A reviews and Design Freeze | 10 | BLOCKED | 0/10 | Six real reviewers, each scoring strictly above 9.2/10, and owner Design Freeze are still required (BLOCKER-003). |
| 4 | Design, cost and security authorization | 2 | NOT APPROVED | 0/2 | No current AWS Pricing Calculator estimate, verified funding or signed worksheet; additional spend remains ₹0 (BLOCKER-004). |
| 5 | Infrastructure provisioning | 3 | NOT AUTHORIZED | 0/3 | No approved exact Terraform plan/apply or verified zero-out-of-pocket funding. |
| 6 | Packer build, deployment and live EBS restore | 6 | NOT AUTHORIZED | 0/6 | No approved build/deployment/live restore; real Mumbai AMI provenance still pending Phase 2. |
| 7 | Immutable evidence, teardown, Scorecard B and release | 4 | DEFERRED / NOT AUTHORIZED | 0/4 | Requires separately approved live evidence, baseline-aware teardown, ownership classification and owner release. |

---

## 3. Component implementation and verification

| Component | Path | Status | Verification boundary |
|---|---|---|---|
| Snapshot/restore orchestrator | lambdas/orchestrator.py | Review remediations verified | Run #279 passed the current offline suite; local/hosted only. |
| Snapshot-set validation | lambdas/orchestrator.py; tests/test_aws_control_plane.py | Implemented | Requires exact PGDATA/PGWAL cardinality, shared StartTime and distinct volume/snapshot IDs. |
| SSM endpoint policy | infra/cleanroom/main.tf | Narrowed | Run #279 passed Terraform and Checkov. No endpoint deployed or live-tested. |
| Orphan reaper | lambdas/orphan_reaper.py | Complete offline | Requires expired durable lease and conclusive terminal Step Functions execution; live behavior untested. |
| Step Functions ASL | statemachine/restoreproof_drill.asl.json | Complete offline | 29/29 states reachable in the structural audit at the prior verified baseline. |
| Evidence schema and verifier | schemas/evidence.v1.schema.json; scripts/verify_evidence.py | Complete offline | Synthetic pass/fail/tamper tests; no live Object Lock evidence written. |
| Teardown auditor | scripts/teardown_audit.py | Baseline-diff hardening PASS in Run #279 | Requires exact 29-class baseline/current inventories, rejects duplicates/incomplete/extra classes, requires full untagged scope, refuses overwrite, and never deletes. New IDs require manual ownership review. |
| Phase 2 AMI verifier | scripts/verify_phase2_ami.ps1 | PowerShell 5.1 parse and contract tests PASS in Run #279; not executed | Explicit opt-in; only STS GetCallerIdentity, SSM GetParameter and EC2 DescribeImages; output redacts account and caller ARN. |
| Phase 2 administrator policy | docs/phase2/phase2-read-only-iam-policy.json | JSON policy contract test PASS in Run #272; not attached | SSM access scoped to one parameter; EC2 DescribeImages scoped by ec2:Region. |
| PostgreSQL 17 local recovery harness | compose.yaml; scripts/run_scenario.py; scripts/pg_checksums.py; scripts/verify_row_stream.py | Complete offline | Run #279 passed graceful and forced-crash recovery: 200 rows each, INTEGRITY_OK, pg_amcheck PASS, zero bad checksums. |
| Terraform roots | infra/bootstrap-oidc; infra/evidence; infra/cleanroom | Static validation PASS in Run #272 | No AWS apply; backend-free init and validate only. |
| Packer template | packer/validator-ami.pkr.hcl | Static validation PASS in Run #272 | Synthetic AMI only; no Packer build and no regional AMI proof. |
| IaC policy audit and lockfile checker | scripts/iac_policy_audit.py; scripts/generate_lockfiles.py | PASS in Run #272 | 24/24 policy checks; strict lockfile inventory valid. |
| Web console and PDF dossier | web/index.html; scripts/export_pdf_report.py | Complete offline | Synthetic fixtures and unit tests only. |

---

## 4. Phase 1 closure and evidence boundaries

| Gate | Owner-accepted result | Notes |
|---|---|---|
| A | PASS with 2 accepted skips | Windows symlink tests skipped with WinError 1314; supported by Linux CI and recorded in BLOCKER-001. |
| B | PASS via accepted isolated Linux container | Native Windows Smart App Control limitation remains disclosed. |
| C | PASS | Packer 1.16.3, Amazon plugin 1.3.3 and AWS CLI 2.44.5 archive digest were statically verified. |
| D | PASS via accepted isolated Linux container | Checkov 219 passed / 0 failed / 27 documented skips; native Windows remains partially blocked. |
| E | PASS | Local Docker PG17 graceful and forced-crash recovery; not an AWS EBS test. |
| F | PASS on exact branch head before this status refresh | Run #272 passed on 3a52c151d1292b0d5f7c36ccf68cbfac7522f594; the master-status / PR sync after that SHA needs its exact-head run. |

Local/hosted PostgreSQL recovery does not prove AWS multi-volume EBS recovery, Nitro NVMe mapping, live SSM connectivity, Object Lock retention, RTO/RPO or zero-orphan teardown.

---

## 5. Open blockers and owner decisions

1. **BLOCKER-002 — Phase 2:** administrator attaches docs/phase2/phase2-read-only-iam-policy.json to the intended read-only principal. The owner confirms authorization, then runs scripts/verify_phase2_ami.ps1 with -ExecuteReadOnlyLookups. Do not inspect credentials or switch profiles.
2. **BLOCKER-003 — Phase 3:** obtain six genuine, independent human Scorecard A assessments, each strictly above 9.2/10; resolve findings and request owner Design Freeze. The AI review does not satisfy this gate.
3. **BLOCKER-004 — Phases 4–7:** replace historical illustrative pricing with a current AWS Pricing Calculator estimate; verify eligible credits/funding and sign the complete worksheet. No AWS operation or spend until the specific action is separately authorized.

---

## 6. Next actionable task

**First:** confirm the exact-head CI after the final documentation synchronization is green. Then have the AWS administrator attach the Phase 2 read-only policy and ask the owner to reconfirm the previously granted limited read-only lookup authorization. Only then run the Phase 2 verifier.

After Phase 2, send docs/scorecard-a-reviewer-brief.md to six genuine human reviewers. Keep Phase 4 cost approval, Phase 5 provisioning, Phase 6 build/live restore and Phase 7 teardown/release separate. PR #2 remains open, draft and unmerged.

**Current hard stop:** additional AWS spend ₹0; no Terraform apply/destroy, Packer build, deployment, snapshot, restore or release is authorized.