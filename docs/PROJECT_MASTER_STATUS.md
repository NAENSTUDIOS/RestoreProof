# RestoreProof — Project Master Status

**Repository:** `NAENSTUDIOS/RestoreProof`  
**Local path:** `C:\Users\nasir\Projects\RestoreProof`  
**Engineering branch:** `chatgpt/rc5-engineering` (PR #2 → `integration/rc5`, open, draft, unmerged)  
**Target AWS region:** `ap-south-1` (Mumbai)  
**Last updated:** 27 December 2026  
**AWS authorization status:** **Controlled Zero-Spend Completion Route** (owner decision, 27 Dec 2026). Phase 2 read-only `ap-south-1` STS/SSM/EC2 lookup remains authorized once IAM is attached ([BLOCKER-002](blockers/BLOCKER-002-phase2-aws-ami-read-auth.md)). Design Freeze: **DEFERRED**. Phase 4 cost worksheet: **NOT APPROVED**. Phase 5 plan/apply: **NOT AUTHORIZED**. Phase 6 Packer build/live restore: **NOT AUTHORIZED**. Phase 7 teardown/release: **NOT AUTHORIZED**.  
**Additional AWS spending budget:** **₹0** (the Terraform $5 AWS Budget is notification-only, not a spending cap)

---

## 1. Latest Verified Git & CI State

- **Code/doc baseline commit:** `5e12c12bb23bffc98c469048064f23cb5e37f13a` (manifest count fix, Phase 3 internal pre-review)
- **Last verified exact-head CI:** [Run #226](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52109386930) (`52109386930`) on `5e12c12bb23bffc98c469048064f23cb5e37f13a` — **SUCCESS** (all three jobs passed)
- **Prior verified exact-head CI:** [Run #224](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52101131913) (`52101131913`) on `0a11eeb2afcac0b0cc8d1b614158f1a0c02e1464` — **SUCCESS**
- **Weighted project baseline:** **70 / 100 points** (Phase 1 CLOSED 5/5; 30 remaining across Phases 2–7)

---

## 2. Phase Status Matrix

| Phase | Name | Weight | Status | Earned | Blocking Item |
|---|---|---:|---|---:|---|
| **1** | Workstation & offline verification | 5 | **CLOSED** | 5/5 | Closed 27 Dec 2026 — owner accepted Linux-container Gates B/D and 2 Windows `WinError 1314` skips ([BLOCKER-001](blockers/BLOCKER-001-windows-symlink-skips.md), CLOSED) |
| **2** | Regional AWS AMI identity verification (`ap-south-1`) | 5 | **BLOCKED** | 0/5 | [BLOCKER-002](blockers/BLOCKER-002-phase2-aws-ami-read-auth.md) — `sts get-caller-identity` succeeded; `ssm:GetParameter` returned `AccessDeniedException` |
| **3** | Six independent Scorecard A reviews (>9.2/10 each) & Design Freeze | 10 | **BLOCKED** | 0/10 | [BLOCKER-003](blockers/BLOCKER-003-scorecard-a-independent-reviews.md) — real independent human reviewers + owner Design Freeze |
| **4** | Design freeze, cost & security authorization | 2 | **BLOCKED** | 0/2 | [BLOCKER-004](blockers/BLOCKER-004-zero-budget-live-aws-gate.md) — ₹0 spend constraint & worksheet approval |
| **5** | Infrastructure provisioning (`bootstrap-oidc`, `evidence`, `cleanroom`) | 3 | **BLOCKED** | 0/3 | [BLOCKER-004](blockers/BLOCKER-004-zero-budget-live-aws-gate.md) |
| **6** | Packer build, deployment & live multi-volume EBS restore proof | 6 | **BLOCKED** | 0/6 | [BLOCKER-004](blockers/BLOCKER-004-zero-budget-live-aws-gate.md) |
| **7** | Immutable evidence, teardown audit, Scorecard B & release | 4 | **BLOCKED** | 0/4 | [BLOCKER-004](blockers/BLOCKER-004-zero-budget-live-aws-gate.md) |

---

## 3. Component Implementation Inventory

| Component | Path | Status | Verification |
|---|---|---|---|
| Orchestrator Lambda (lease CAS, snapshot/restore, evidence builder) | `lambdas/orchestrator.py` (1,751 lines) | **Complete (offline)** | Unit/contract tests + hosted CI |
| Orphan Reaper Lambda (6-hour EventBridge, fail-closed lease/SFN gate) | `lambdas/orphan_reaper.py` (680 lines) | **Complete (offline)** | Fail-closed, mismatch, pagination tests |
| Step Functions ASL (29 states) | `statemachine/restoreproof_drill.asl.json` | **Complete (offline)** | `structural_audit.py` 29/29 reachable |
| Evidence schema & verifier | `schemas/evidence.v1.schema.json`, `scripts/verify_evidence.py`, `scripts/sign_evidence.py` | **Complete (offline)** | Synthetic pass/fail/tamper (exit 3) |
| Teardown audit (29 resource classes, fail-closed pagination) | `scripts/teardown_audit.py` (461 lines) | **Complete (offline)** | Unit tests; **not run live** |
| Local PG17 recovery harness | `compose.yaml`, `scripts/run_scenario.py`, `scripts/pg_checksums.py`, `scripts/verify_row_stream.py` | **Complete** | Windows Docker Desktop + CI (200/200, `pg_amcheck=PASS`, `Bad checksums: 0`) |
| Shell validators & init scripts (LF-normalized via `.gitattributes`) | `db/init/010_roles_and_schema.sh`, `scripts/*.sh` | **Complete** | `bash -n` + ShellCheck `0.10.0` PASS |
| Windows Phase 1 runner (UTF-8 BOM, PS 5.1 safe) | `scripts/run_phase1_windows.ps1` | **Complete** | PS 5.1 parse 0 errors; 16 contract tests |
| Terraform roots (`bootstrap-oidc`, `evidence`, `cleanroom`) | `infra/*` | **Complete (static)** | `fmt`, `init -backend=false`, `validate` PASS in isolated Linux container; **not applied** |
| Packer template (`validator-ami.pkr.hcl`) | `packer/validator-ami.pkr.hcl` | **Complete (static)** | `init`, `fmt`, `validate` (synthetic AMI) + AWS CLI ZIP SHA-256 PASS; **not built** |
| IaC policy audit & strict lock inventory | `scripts/iac_policy_audit.py`, `scripts/generate_lockfiles.py` | **Complete** | 24/24 policies PASS; `all_present: true, all_valid: true` |
| Web console & PDF dossier export | `web/index.html`, `scripts/export_pdf_report.py` | **Complete (offline)** | `test_web_console.py`, `test_pdf_export.py` |
| Live AWS EBS snapshot/restore & Nitro NVMe proof | `ap-south-1` | **Blocked** | Requires Phases 2–6 owner approvals |

No `TODO`, `FIXME`, `HACK`, `XXX`, or `NotImplementedError` stubs exist in `lambdas/`, `app/`, or `scripts/`.

---

## 4. Phase 1 Gate Summary

| Gate | Disposition | Notes |
|---|---|---|
| **A** | **PASS (2 owner-accepted skips)** | 174 tests OK on Windows; 2 `WinError 1314` symlink skips accepted by owner 27 Dec 2026 ([BLOCKER-001](blockers/BLOCKER-001-windows-symlink-skips.md), CLOSED) |
| **B** | **PASS via accepted isolated Linux container** | Native Windows remains **BLOCKED** by Smart App Control (`{0283ac0f-fff1-49ae-ada1-8a933130cad6}`) |
| **C** | **PASS** | Packer `1.16.3`, `amazon v1.3.3`, AWS CLI `2.44.5` ARM64 ZIP SHA-256 verified |
| **D** | **PASS via accepted isolated Linux container** | Checkov `3.2.389` (`219 passed, 0 failed, 27 skipped`); native Windows remains **PARTIAL/BLOCKED** by Smart App Control |
| **E** | **PASS** | Docker Desktop PG17 graceful & forced-crash `200/200`, `INTEGRITY_OK`, `pg_amcheck=PASS`, `pg_checksums: Bad checksums: 0`, cleanup PASS |
| **F** | **PASS on `5e12c12` (Run #226 / `52109386930`)** | Verify exact-head run on any subsequent docs commit |

---

## 5. Open Blockers & Owner Decisions

1. **[BLOCKER-002](blockers/BLOCKER-002-phase2-aws-ami-read-auth.md)** — Grant minimal `ssm:GetParameter` + `ec2:DescribeImages` permissions to the active AWS principal so the authorized Phase 2 read-only `ap-south-1` AMI lookup can complete.
2. **[BLOCKER-003](blockers/BLOCKER-003-scorecard-a-independent-reviews.md)** — Obtain 6 real independent human Scorecard A reviews (>9.2/10 each) and sign Design Freeze.
3. **[BLOCKER-004](blockers/BLOCKER-004-zero-budget-live-aws-gate.md)** — Approve funding/change authorization before any chargeable AWS operation (current approved additional spend: **₹0**). See [FUNDING_OPTIONS_AND_ZERO_SPEND_PLAN.md](funding/FUNDING_OPTIONS_AND_ZERO_SPEND_PLAN.md).

Closed: **[BLOCKER-001](blockers/BLOCKER-001-windows-symlink-skips.md)** (Phase 1 CLOSED 5/5 on 27 Dec 2026).

---

## 6. Next Actionable Task

- Phase 5 deployment manifest: [PHASE5_RESOURCE_AND_DEPLOYMENT_MANIFEST.md](release/PHASE5_RESOURCE_AND_DEPLOYMENT_MANIFEST.md)
- Phase 4 funding plan: [FUNDING_OPTIONS_AND_ZERO_SPEND_PLAN.md](funding/FUNDING_OPTIONS_AND_ZERO_SPEND_PLAN.md)

No further authorized local code defect remains open. Phase 1 is **CLOSED (5/5)**. Grant the minimal read-only IAM policy documented in [BLOCKER-002](blockers/BLOCKER-002-phase2-aws-ami-read-auth.md) and resume Phase 2 AMI verification. Keep PR #2 open, draft, and unmerged.
