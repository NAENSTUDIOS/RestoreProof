# RestoreProof — Principal Engineering Review Board Scorecards

**Project target:** January 30, 2027  
**Candidate:** `v6.2-Hardening-RC5`  
**Engineering branch:** `chatgpt/rc5-engineering`  
**Current status:** All six independent reviews are **PENDING**. No reviewer names, scores, signatures or approvals are pre-filled.

## Review protocol

1. Each of the six named roles must review the evidence independently. One reviewer must not fill another role's assessment.
2. Each role submits one explicit score from `0.0` to `10.0`, with a written rationale, evidence references and unresolved concerns. A blank score means `NOT ASSESSED`; it is not a pass.
3. Do not average the six reviewers' scores. Design Freeze requires **each of the six individual Scorecard A scores to be strictly greater than 9.2/10**.
4. Scorecard A and Scorecard B are distinct decisions. Passing design readiness does not establish live operational readiness.
5. A score is not a waiver of a hard safety gate. Any Critical/High unresolved defect, fabricated evidence, policy exception without documented justification, or breach of the ₹0 engineering constraint must be raised explicitly.
6. Reviewer grades and signatures must be added by the actual reviewers. ChatGPT does not impersonate or pre-approve any board member.

## Scorecard A — Design & Implementation Readiness

**Purpose:** assess the architecture, source implementation, security model, verification depth, reproducibility, documentation and readiness for a controlled operator drill. This scorecard does not claim that AWS has been deployed or tested live.

### Evidence pack

- Copy-ready independent reviewer instructions: [`scorecard-a-reviewer-brief.md`](scorecard-a-reviewer-brief.md).
- Afternoon owner execution sequence: [`afternoon-execution-pack.md`](afternoon-execution-pack.md).
- Phase 4 cost/funding/change approval worksheet: [`phase4-cost-authorization-worksheet.md`](phase4-cost-authorization-worksheet.md).

- **Most recent fully verified code-and-documentation snapshot:** `3a52c151d1292b0d5f7c36ccf68cbfac7522f594`; [Run #272](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52133091803) passed all three jobs, including 182 tests, Phase 2 verifier/policy contracts, baseline-aware teardown tests, Terraform/Packer static validation, Checkov/TFLint, both PowerShell 5.1 parses and PostgreSQL recovery. Subsequent master/build-status synchronization commits require a successful exact-head run before the final branch snapshot is considered fully validated.
- **Phase 1 status:** **CLOSED (5/5)** — Gates A, C, and E passed natively on Windows (2 `WinError 1314` symlink skips explicitly accepted by owner, backed by Linux CI); Gates B and D passed via owner-accepted isolated Linux container (`terraform 1.10.5`, `checkov 3.2.389` `219/0/27`); native Windows Smart App Control blocks (`{0283ac0f-fff1-49ae-ada1-8a933130cad6}`) remain preserved and documented in [`phase-1-workstation-execution-record.md`](phase-1-workstation-execution-record.md).
- **Phase 2–7 status:** Phase 2 **BLOCKED** on IAM `ssm:GetParameter` (`BLOCKER-002`); Phase 3 **BLOCKED** on six real independent human reviews (`BLOCKER-003`); Phases 4–7 **BLOCKED** on ₹0 budget / change authorization (`BLOCKER-004`).
- **Historical candidate references:** source-code candidate `833aa4317ee247a6ef2fa310952c06f18f9be362` (17 tracked RC4/RC5 defects closed); runner revision `f3e29a00f85e80a1c123b8708c29727d744d0281` ([Run #181](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52063392345)); pre-owner-pack baseline `af48763e669f9464f5dd9ef2eb7c1789783f7722` ([Run #186](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52064842083)).
- Master status tracker: [`PROJECT_MASTER_STATUS.md`](PROJECT_MASTER_STATUS.md); Phase 5 manifest: [`release/PHASE5_RESOURCE_AND_DEPLOYMENT_MANIFEST.md`](release/PHASE5_RESOURCE_AND_DEPLOYMENT_MANIFEST.md); funding plan: [`funding/FUNDING_OPTIONS_AND_ZERO_SPEND_PLAN.md`](funding/FUNDING_OPTIONS_AND_ZERO_SPEND_PLAN.md).
- Source defect ledger with current file:line references: [`docs/rc5-defect-ledger.md`](rc5-defect-ledger.md).
- Full offline/build verification and gate boundaries: [`BUILD_REPORT.md`](../BUILD_REPORT.md).
- Six-role internal AI engineering review (not human sign-off): [`phase3-ai-specialist-review-2026-12-27.md`](phase3-ai-specialist-review-2026-12-27.md).
- Phase 2 read-only AMI verification script and least-privilege policy: [`../../scripts/verify_phase2_ami.ps1`](../../scripts/verify_phase2_ami.ps1), [`phase2/phase2-read-only-iam-policy.json`](phase2/phase2-read-only-iam-policy.json).
- Workstation checks and gated operator execution plan: [`docs/jan20-execution-playbook.md`](jan20-execution-playbook.md).
- Architecture, threat model, cost model, ADRs, Stage 1/Stage 2 schemas, test suite and CI workflow in this repository.

### Required individual roles and sign-off

| Role | Reviewer / organization | Individual score (0–10) | Written rationale & evidence refs | Date (UTC) | Signed review / approval reference |
|---|---|---:|---|---|---|
| Senior AWS Cloud Engineer | **PENDING** | — | — | — | — |
| Senior Solutions Architect | **PENDING** | — | — | — | — |
| Senior DevOps Engineer | **PENDING** | — | — | — | — |
| Senior SRE | **PENDING** | — | — | — | — |
| Chief Cloud Security Lead | **PENDING** | — | — | — | — |
| Technical Hiring Manager | **PENDING** | — | — | — | — |

### Design Freeze decision

- [ ] All six independent Scorecard A reviews are present.
- [ ] Every individual score is **greater than 9.2/10** (exactly 9.2 does not pass).
- [ ] No unresolved Critical or High severity design/implementation defect remains.
- [ ] Gates A–F are backed by exact successful hosted and connected-workstation evidence as applicable.
- [ ] The owner explicitly approves Design Freeze.

**Design Freeze result:** `NOT APPROVED / PENDING`  
**Owner approval reference:** `PENDING`  
**Approval date (UTC):** `PENDING`

## Scorecard B — Live AWS Operational Readiness

**Purpose:** evaluate the actual single authorized `ap-south-1` AWS drill and its verified operational outputs. This scorecard remains `NOT ASSESSED` until a human-approved live drill has occurred. Local Docker recovery, hosted CI, static Terraform validation or Packer `validate` must not be substituted for live AWS evidence.

### Required live evidence

| Evidence requirement | Required proof | Status |
|---|---|---|
| Authorized deployment | Owner approval, environment approval, exact commit, approved time/cost boundary | NOT RUN |
| Source and AMI provenance | Real pinned AL2023 ARM64 source AMI ID/owner; built validator AMI; `/etc/restoreproof/ami-manifest.json`; verified AWS CLI ZIP SHA and PostgreSQL digest | NOT RUN |
| Network isolation | Live VPC route tables showing no NAT Gateway/Internet Gateway; SSM and S3 endpoints; no unintended egress | NOT RUN |
| Storage resolution | Real Nitro NVMe volume-ID-to-device mapping; distinct PGDATA and PGWAL EBS volume IDs and filesystem/mount proof | NOT RUN |
| Snapshot exactness | `ec2:CreateSnapshots`; `ExcludeBootVolume=true`; source-volume tags; exactly two non-boot snapshots (`pgdata`, `pgwal`); QUIESCED fail-closed if requested | NOT RUN |
| Recovery assurance | Successful async cleanroom restore; `pg_is_in_recovery() = false`; online `pg_amcheck`; offline `pg_checksums --check`; row sequence 1..N and canonical row SHA-256 parity | NOT RUN |
| Independent timings | Captured phase timings with no RTO fallback; separately reported recovery validation duration; RTO/RPO stated only if measured and defined | NOT RUN |
| Evidence immutability | Conditional S3 write-once; non-empty VersionId; canonical digest recomputation; GOVERNANCE Object Lock with future RetainUntilDate; signature verification | NOT RUN |
| Cleanup and ownership | Expired lease AND conclusive terminal Step Functions execution status before reaping; active execution protection; errors/pagination fail closed | NOT RUN |
| Full teardown audit | Full regional/account-global inventory captured before deployment, then compared with `teardown_audit.py --live --include-untagged --baseline-json <baseline.json>`; every new ID manually ownership-verified; no unverified classes | NOT RUN |
| Cost and deletion | Actual billing/cost evidence, ephemeral stack destroyed, evidence vault retained, orphan review completed | NOT RUN |

### Required independent roles and sign-off

| Role | Reviewer / organization | Individual score (0–10) | Live evidence refs | Date (UTC) | Signed review / approval reference |
|---|---|---:|---|---|---|
| Senior AWS Cloud Engineer | **PENDING** | — | — | — | — |
| Senior Solutions Architect | **PENDING** | — | — | — | — |
| Senior DevOps Engineer | **PENDING** | — | — | — | — |
| Senior SRE | **PENDING** | — | — | — | — |
| Chief Cloud Security Lead | **PENDING** | — | — | — | — |
| Technical Hiring Manager | **PENDING** | — | — | — | — |

### Operational release decision

- [ ] The live drill had explicit owner and security approval before AWS API use.
- [ ] All mandatory live evidence requirements above are complete and independently reviewed.
- [ ] Measured RTO and recovery validation duration are not conflated; no RPO is inferred from sequence data alone.
- [ ] Full teardown inventory is complete, errors were not suppressed, and the audit reports `teardown_clean: true`.
- [ ] Actual costs are within the approved limit; no unapproved persistent resource remains.
- [ ] The six reviewers have separately recorded their Scorecard B conclusions.
- [ ] Owner authorizes operational release.

**Scorecard B result:** `NOT ASSESSED — NO LIVE AWS DRILL`  
**Owner operational release approval:** `PENDING`  
**Approval date (UTC):** `PENDING`

## Final separation rule

Do not combine A and B into a single blended score. Design Freeze may be certified only after the six individual Scorecard A scores each exceed 9.2/10 and Gates A–F genuinely pass. Live operational readiness is a separate decision requiring actual approved AWS evidence. Until those signatures exist, project status remains `ENGINEERING CANDIDATE — DESIGN FREEZE NOT APPROVED`.