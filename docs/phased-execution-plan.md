# RestoreProof — Phased Execution and Release Plan

**As of:** 27 December 2026  
**Target:** 30 January 2027  
**Region:** `ap-south-1` (Mumbai)  
**Candidate:** `v6.2-Hardening-RC5`  
**Execution model:** parallel engineering on dedicated ChatGPT/Gemini branches with independent review and PR-based integration  
**Engineering branch:** `chatgpt/rc5-engineering`  
**Release rule:** complete and close one phase before starting the next; do not bypass a failed gate.

## 1. Current verified baseline

The project is at **65/100 weighted completion points**. This is a project-management score, not an AWS operational-readiness claim.

| Completed work | Points |
|---|---:|
| Architecture, design and technical requirements | 10/10 |
| Core source implementation and 17 tracked defect closures | 25/25 |
| Hosted CI, automated tests and hosted PostgreSQL 17 recovery | 20/20 |
| Documentation, runbooks and review templates | 10/10 |
| **Completed baseline** | **65/65** |

Latest verified repository facts:
- Preserved `main` and `integration/rc5` baseline: `df70af4744467b41bbfa8054568a005202bfb8b2` (RC4; unchanged).
- Source-code candidate containing the 17 tracked defect closures: `833aa4317ee247a6ef2fa310952c06f18f9be362`.
- Exact-head CI baseline before preparation of the consolidated owner package: `af48763e669f9464f5dd9ef2eb7c1789783f7722`.
- Latest completed exact-head GitHub Actions run before the owner-package additions: [#186](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52064842083): SUCCESS on `af48763e669f9464f5dd9ef2eb7c1789783f7722`; both hosted jobs passed. The added owner package and reviewer/cost worksheets are being checked by a subsequent exact-head run.
- Runner implementation revision: `f3e29a00f85e80a1c123b8708c29727d744d0281`; runner-specific exact-head CI [#52063392345](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52063392345) also passed both jobs.
- The offline suite passed 173 tests with zero failures/errors/skips; PowerShell runner syntax and safety-contract tests passed. Terraform all three roots, Packer static validation, Checkov, TFLint, ShellCheck and strict lock inventory passed. Hosted PostgreSQL 17 graceful and forced-crash/WAL recovery, row integrity, `pg_amcheck`, `pg_checksums` and cleanup passed.
- ChatGPT PR #2 is open, draft and unmerged, targeting `integration/rc5`. Independent reviewer submissions remain pending.
- Gemini branch head: `dbc6460293a5ac30688ad71f48342d5236ddf21a`; its current diff from RC4 contains the Gemini mandate document only. No independent implementation PR or substantive reviewer assessment is recorded.

These results do **not** prove a live AWS EBS snapshot/restore, Nitro NVMe mapping, a real regional AMI, Windows workstation parity, independent Board approval, or live teardown.

## 2. Non-negotiable execution controls

1. **No phase skipping.** A phase closes only when its acceptance criteria and evidence are recorded.
2. **No fabricated evidence.** A command not run, reviewer not engaged, AWS resource not created, or approval not received remains pending.
3. **No main-branch changes or automatic merge.** Work remains on `chatgpt/rc5-engineering`; PR #2 stays draft/unmerged until the owner explicitly authorizes a release decision.
4. **Parallel branch workflow.** Keep implementation and review work on separate branches: ChatGPT on `chatgpt/rc5-engineering`, Gemini on `gemini/rc5-implementation`. Neither agent may push to the other's branch, rewrite history, or merge directly. Each independently challenges the other's changes; proposed fixes use a focused draft PR into `integration/rc5`, with exact-head regression CI and explicit owner-controlled integration. A branch or mandate is not counted as an independent review until a substantive review or evidence-backed PR is actually submitted.
5. **₹0 additional AWS spend remains the default.** No chargeable AWS resource, build, deployment, snapshot, restore, or paid retention setup may proceed without explicit owner approval after a cost estimate. If the live drill cannot be executed within an approved zero-out-of-pocket boundary, stop; do not silently incur charges.
6. **AWS actions require a separate approval.** AWS API reads (including SSM/EC2 AMI discovery), Terraform apply/destroy, Packer build, IAM changes, deployments and live drills are not authorized by this plan.
7. **Keep evidence and source separate.** Hosted Linux tests, local Windows tests, static validation, live AWS evidence, Scorecard A and Scorecard B are distinct evidence classes.
8. **No feature expansion during closure.** Fix defects and gaps required by acceptance criteria; do not add unrelated features or redesign the agreed architecture.
9. **Consolidated afternoon execution pack.** The owner-facing all-phase sequence is `docs/afternoon-execution-pack.md`; the reviewer request and Phase 4 cost authorization worksheet are `docs/scorecard-a-reviewer-brief.md` and `docs/phase4-cost-authorization-worksheet.md`. These documents prepare the owner actions but do not waive Windows, AWS, reviewer or approval gates and do not convert pending evidence into a pass.

## 3. Remaining phase map

| Phase | Scope | Points | Entry condition | Exit condition |
|---|---|---:|---|---|
| 1 | Designated Windows workstation parity | 5 | Hosted gates A–F green | All workstation checks pass; logs/results recorded |
| 2 | Real Mumbai AMI identity and Packer validation | 5 | Phase 1 closed; owner authorizes required AWS read | Real AL2023 ARM64 AMI ID/owner pinned; Packer validate passes; no build |
| 3 | Six independent Scorecard A reviews and Design Freeze | 10 | Phases 1–2 closed; evidence pack frozen | Six real independent scores each >9.2/10; no unresolved Critical/High issue; owner signs Design Freeze |
| 4 | Live-drill cost, security and change authorization | 2 | Phase 3 Design Freeze approved | Explicit run authorization, tested rollback/cleanup plan, cost bound and acceptable zero-out-of-pocket funding |
| 5 | Gated AWS foundation and isolated drill environment | 3 | Phase 4 closed; AWS action approval granted | OIDC, state/evidence foundation and ephemeral cleanroom deployed and security-checked |
| 6 | Actual multi-volume EBS snapshot/restore and PostgreSQL recovery | 6 | Phase 5 infrastructure passes preflight | Live storage mapping, exact snapshots, restore, WAL recovery and data-integrity evidence pass |
| 7 | Immutable evidence, teardown, Scorecard B and release closure | 4 | Phase 6 passes | Evidence signature/retention verified; full teardown clean; operational reviewers and owner sign off |
| **Remaining** |  | **35** |  | **100/100 only after all exit criteria pass** |

### Phase 1 — Windows workstation parity (5 points)

**Purpose:** reproduce the hosted checks on the designated Windows workstation; do not deploy or call AWS.

Tasks:
1. Run `scripts/run_phase1_windows.ps1` from the clean Windows checkout. The runner fetches and fast-forwards `chatgpt/rc5-engineering`, records the exact commit, and checks the repository identity.
2. Prepare an isolated repository-local Python 3.12 `.venv`, install runtime/development dependencies and CI-pinned Checkov; verify the required toolchain.
3. Execute Python compilation/tests, structural and custom IaC policy audits, synthetic evidence/tamper verification, and strict lock inventory.
4. Execute Terraform format, backend-free initialization and validation across all three roots.
5. Execute Packer 1.16.3 plugin init, format check, and static validation using a syntax-valid placeholder AMI ID; download and hash-check the pinned AWS CLI ARM64 installer archive. Do not call AWS or run `packer build`.
6. Execute Bash syntax, ShellCheck, TFLint for all three roots and Checkov.
7. Execute PostgreSQL 17 Docker Desktop graceful and forced-crash/WAL recovery, row SHA-256 parity, online `pg_amcheck`, offline `pg_checksums`, and unique-project cleanup verification.
8. Preserve the generated JSON report and transcript under `artifacts/phase-1-windows/`; do not expose secrets.

**Acceptance:** the consolidated runner completes Gates A–E with successful report entries, Docker cleanup is verified, and exact-head GitHub CI (Gate F) is green for the report's commit. Packer static validation uses only a syntax-valid placeholder AMI ID. Any mismatch is fixed on the feature branch, then the relevant gates and exact-head CI are rerun. Hosted CI alone cannot close this phase.

**Execution boundary and timing:** ChatGPT cannot operate the owner's Windows desktop. The owner has directed that all local execution be deferred until the final consolidated handoff. ChatGPT will prepare and validate the consolidated runner and complete repository-side work first. Phase 1 remains open until the owner later runs the workstation-only checks and records their actual results; this deferral is not a waiver.

### Phase 2 — Regional AMI identity and Packer validation (5 points)

**Purpose:** replace the synthetic CI AMI placeholder with a real, pinned source AMI for Mumbai.

Tasks:
1. Obtain explicit approval for the AWS Systems Manager public-parameter read and any additional verification reads.
2. Resolve `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64` in `ap-south-1`.
3. Verify the returned AMI is owned by `137112412989`, is ARM64 and is the intended AL2023 image.
4. Record the AMI ID, owner, architecture, image name, discovery time and source parameter in the phase evidence.
5. Keep the existing AWS CLI 2.44.5 installer SHA-256 and immutable PostgreSQL 17 digest pins; verify the downloaded archive digest.
6. Run Packer 1.16.3 `init`, `fmt -check` and `validate` with the real pinned inputs.
7. Rerun exact-head CI.

**Acceptance:** reproducible Packer static validation succeeds with a real regional source AMI and verified pins. **No AMI build or deployment occurs in this phase.**

**Stop condition:** if the owner does not authorize the AWS read, or the AMI cannot be verified, keep Phase 2 pending. Do not guess an AMI ID.

### Phase 3 — Independent Board review and Design Freeze (10 points)

**Purpose:** obtain the actual independent review required by the project; ChatGPT must not impersonate reviewers.

Required Scorecard A reviewers:
1. Senior AWS Cloud Engineer.
2. Senior Solutions Architect.
3. Senior DevOps Engineer.
4. Senior SRE.
5. Chief Cloud Security Lead.
6. Technical Hiring Manager.

Tasks:
- Freeze the review evidence pack to one exact commit and exact successful CI run.
- Provide architecture, threat model, cost model, ADRs, defect ledger, test evidence, runbooks, Phase 1 workstation output and Phase 2 AMI validation record.
- Each reviewer independently records identity, organization/role, numeric score, written rationale, evidence references, unresolved concerns, date and signature/reference.
- Require **each individual score to be strictly greater than 9.2/10**. Do not average scores or convert a blank score into a pass.
- Resolve every Critical/High issue raised by a reviewer; rerun affected tests and CI; re-issue the evidence pack if the commit changes.
- Obtain explicit owner Design Freeze approval.

**Acceptance:** six actual independent reviews are complete, all six scores exceed 9.2, no unresolved Critical/High finding remains, and the owner records Design Freeze approval. Scorecard A is design/implementation readiness only; it is not the live AWS operational sign-off.

**Execution boundary:** reviewers must be real independent people. ChatGPT may prepare the review packet, answer questions and fix source defects, but cannot create their signatures or claim their approval.

### Phase 4 — Live-drill authorization and cost/security preflight (2 points)

**Purpose:** make the live drill safe, bounded and explicitly approved before any AWS change.

Tasks:
- Produce a current region-specific cost estimate for every planned chargeable resource: validator EC2/AMI build, EBS volumes and snapshots, VPC endpoints, S3 evidence storage/Object Lock, logs, Step Functions/Lambda and any retained resources.
- Identify whether eligible AWS credits or an explicitly approved funding source fully cover the estimate. The default allowed additional out-of-pocket spend is ₹0.
- Document resource sizes, maximum run duration, snapshot retention, evidence retention, teardown deadline and budget alarm/stop conditions.
- Confirm the private-network design has no NAT Gateway or Internet Gateway; list only required endpoints and egress.
- Confirm IAM separation, OIDC trust conditions, plan/apply roles, approval environments, break-glass process and teardown ownership.
- Review failure paths, orphan reaper conditions, evidence retention, rollback and cleanup commands.
- Obtain explicit owner approval for the exact commit, region, action window, resources and maximum cost.

**Acceptance:** written authorization and a cost bound exist, and the approved funding means no unapproved out-of-pocket spend. A cost estimate alone is not deployment authorization.

**Hard stop:** if the drill requires unapproved spend or the zero-out-of-pocket condition cannot be demonstrated, do not execute Phases 5–7. Preserve the engineering-complete candidate and report live AWS validation as blocked.

### Phase 5 — Gated AWS foundation and ephemeral cleanroom (3 points)

**Purpose:** deploy only the approved minimal foundation and temporary test environment.

Tasks:
1. Verify the approved commit and GitHub environment protection before any apply.
2. Bootstrap GitHub OIDC and the dedicated Terraform state arrangement; perform the documented local-to-S3 state migration with locking only after its prerequisites are verified.
3. Separate persistent OIDC/evidence resources from the ephemeral cleanroom state.
4. Create the evidence vault with the approved versioning/Object Lock/endpoint policies and retention configuration.
5. Build the validator AMI only after explicit approval; verify its manifest and pinned artifacts.
6. Deploy the ephemeral private cleanroom; inspect route tables, endpoints, IAM and resource inventory before the drill.
7. Record deployment outputs and resource IDs; verify the approved resource/cost boundary.
8. Stop and tear down immediately if network isolation, IAM, cost or resource inventory differs from the approved plan.

**Acceptance:** only approved resources exist; the cleanroom is private and configured as designed; the evidence vault is correctly configured; the exact deployment commit and resource inventory are recorded.

### Phase 6 — Live multi-volume EBS restore and PostgreSQL recovery (6 points)

**Purpose:** prove the actual AWS restore path rather than infer it from local Docker results.

Tasks:
1. Verify Nitro NVMe volume-ID-to-device mapping on the validator host.
2. Prove PGDATA and PGWAL are separate intended EBS volumes and filesystems; fail closed on ambiguity.
3. Quiesce PostgreSQL safely and record the database watermark and consistency metadata.
4. Create exactly the intended non-boot multi-volume snapshots; verify source volume IDs, tags and `ExcludeBootVolume=true`.
5. Restore into the isolated cleanroom and verify restored volume-to-device mapping again.
6. Recover PostgreSQL/WAL and prove `pg_is_in_recovery() = false`.
7. Run online `pg_amcheck`, offline `pg_checksums --check`, contiguous row-sequence checks and canonical row SHA-256 parity.
8. Capture independently measured phase timings. Do not substitute one duration for another or claim RTO/RPO that was not measured under a defined contract.
9. Run negative/fault-path checks only when included in the approved one-drill scope and cost bound.

**Acceptance:** all live storage, snapshot, PostgreSQL and row-integrity assertions pass with retained raw evidence. Any inconsistency is a failed drill, not a warning to suppress.

### Phase 7 — Immutable evidence, teardown, Scorecard B and release (4 points)

**Purpose:** prove the result is trustworthy, resources are cleaned up and operational approval is justified.

Tasks:
1. Write the evidence bundle conditionally; record S3 VersionId, canonical digest, detached signature and Object Lock GOVERNANCE retention/RetainUntilDate.
2. Independently recompute and verify the canonical evidence digest and signature.
3. Verify lease ownership and that the orphan reaper requires both expired lease and conclusive terminal Step Functions status.
4. Destroy only the ephemeral cleanroom resources; preserve approved long-lived evidence/state resources.
5. Run `py scripts/teardown_audit.py --live --include-untagged --region ap-south-1 --project RestoreProof`.
6. Require every inventory class to be conclusive and `teardown_clean: true`; investigate every unverified resource, API error, pagination gap or unexpected object.
7. Collect the actual cost/billing report and verify no unapproved resource remains.
8. Submit the complete live evidence pack to the independent reviewers for Scorecard B.
9. Obtain separate Scorecard B conclusions and explicit owner operational-release approval.
10. Update README, BUILD_REPORT, defect ledger, scorecards and release notes to the actual final state; create a release tag only after owner authorization.

**Acceptance:** immutable evidence validates, ephemeral resources are accounted for and removed, the teardown audit is clean, cost is within the approved boundary, Scorecard B is independently approved, and the owner authorizes release.

## 4. Standard phase-closure record

For every phase, record all of the following before changing its status to COMPLETE:

- Phase number, start/end date and owner.
- Exact branch and commit SHA tested.
- Commands/actions performed and tool versions.
- Pass/fail output and links to CI or evidence artifacts.
- Defects found, fixes applied and regression tests run.
- Security, cost and cleanup findings.
- Human approvals required and the exact approval reference.
- Explicit exit decision: `PASS`, `BLOCKED` or `FAIL`.

A phase marked `BLOCKED` or `FAIL` does not earn its points and does not authorize the next phase. A source change after a phase's verification invalidates affected evidence; rerun those checks against the new exact commit.

## 5. Current execution position

- Phase 0 / baseline: **COMPLETE** — 65/65 points evidenced by the current exact-head hosted run and committed design/source evidence.
- Phase 1 / Windows workstation parity: **IN PROGRESS — phase opened 27 December 2026; owner workstation evidence is pending**. Hosted Linux CI is a prerequisite, not a substitute.
- Phase 2 / regional AMI identity: **BLOCKED — explicit approval for AWS API reads required**.
- Parallel Gemini review: **NOT STARTED — the Gemini branch currently contains its mandate only; no independent source review or implementation PR is present**.
- Phase 3 / Scorecard A and Design Freeze: **PENDING — depends on Phases 1–2**.
- Phases 4–7: **NOT AUTHORIZED — depend on Design Freeze and separate AWS action/cost approval**.

**Current total: 65/100.** Do not increase this score for writing a plan, preparing commands or receiving verbal intent. Award points only when the corresponding phase exit evidence is accepted.

## 6. Authoritative companion documents

- `docs/afternoon-execution-pack.md` — consolidated owner procedure and evidence requirements for Phases 1–7.
- `docs/scorecard-a-reviewer-brief.md` — copy-ready independent reviewer brief and role-specific challenge areas.
- `docs/phase4-cost-authorization-worksheet.md` — resource-by-resource cost, funding, security and change-authorization worksheet.

- `docs/jan20-execution-playbook.md` — detailed operator commands and guarded AWS runbook.
- `docs/final-owner-handoff.md` — consolidated Phase 1 Windows setup and one-session handoff.
- `docs/principal-review-board-scorecards.md` — independent Scorecard A and Scorecard B forms.
- `docs/rc5-defect-ledger.md` — tracked source findings, file/line references and regression coverage.
- `BUILD_REPORT.md` — build and verification evidence.
