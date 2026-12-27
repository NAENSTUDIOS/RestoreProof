# RestoreProof — Scorecard A Independent Reviewer Brief

**Candidate:** RestoreProof v6.2-Hardening-RC5 engineering candidate  
**Repository:** https://github.com/NAENSTUDIOS/RestoreProof  
**Review branch:** chatgpt/rc5-engineering  
**Purpose:** independent design and implementation readiness review before any live AWS drill.

## Invitation and independence rule

This assessment must be completed by a real independent reviewer. Six separate reviewers are required, one for each role below. Do not ask one person to complete multiple roles. Do not use ChatGPT, Gemini, or another AI as a substitute for a human reviewer. Each reviewer must form their own opinion from the evidence.

The six required roles are:

1. Senior AWS Cloud Engineer.
2. Senior Solutions Architect.
3. Senior DevOps Engineer.
4. Senior Site Reliability Engineer.
5. Chief Cloud Security Lead.
6. Technical Hiring Manager.

The reviewer should identify themselves, their role and organization/affiliation, and any conflict of interest. If the reviewer cannot assess an area, they must say so rather than assume it passed.

## Candidate and evidence links

Review the exact candidate branch and record the exact commit SHA and successful CI run used for your review. The evidence pack includes:

- [Repository and RC5 candidate](https://github.com/NAENSTUDIOS/RestoreProof/tree/chatgpt/rc5-engineering)
- [Current draft engineering PR #2](https://github.com/NAENSTUDIOS/RestoreProof/pull/2)
- [Phased execution plan](phased-execution-plan.md)
- [RC5 defect closure ledger](rc5-defect-ledger.md)
- [Build and verification report](../BUILD_REPORT.md)
- [Windows workstation execution record](phase-1-workstation-execution-record.md)
- [Windows Phase 1 toolchain](windows-phase1-toolchain.md)
- [Gated AWS execution playbook](jan20-execution-playbook.md)
- [Scorecard A and B register](principal-review-board-scorecards.md)
- [Six-role AI internal review (not a human scorecard)](phase3-ai-specialist-review-2026-12-27.md)
- [Phase 2 read-only AMI verifier](../../scripts/verify_phase2_ami.ps1) and [minimal administrator policy](phase2/phase2-read-only-iam-policy.json)

Hosted evidence is not equivalent to owner Windows workstation evidence or a live AWS restore. **Phase 1 is owner-accepted CLOSED (5/5)**. The most recent fully verified code-and-documentation baseline is `f6adbb8d5568814dbf23c53581e94ca24791a007`, with all three jobs passing in [Run #279](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52133637186). It verified 182 tests, the Phase 2 read-only helper/policy tests, baseline-aware teardown tests, Terraform/Packer static checks, Checkov/TFLint, Windows PowerShell 5.1 parsing and PostgreSQL recovery. The subsequent master/build-status synchronization commits need a new exact-head run before the final branch snapshot is fully verified. The live AWS drill has **not** been executed. This is a Scorecard A design/implementation review, not a claim of live operational readiness.

## Scoring rule

Provide an explicit score from 0.0 to 10.0. Design Freeze requires **each of the six individual scores to be strictly greater than 9.2/10**. A score of exactly 9.2 does not pass. Do not average reviewers' scores. A score cannot waive a security, correctness, test, cost or operational hard gate.

Include rationale and evidence references for every major score. A bare number is not a valid review.

## Common assessment criteria

Assess the candidate against these categories:

| Category | Review focus |
|---|---|
| Architecture and correctness | Multi-volume PGDATA/PGWAL recovery design, consistency model, failure semantics, resource lifecycle and ADR quality |
| Implementation quality | Error handling, idempotency, state/lease correctness, fail-closed behavior, testability and maintainability |
| Data integrity | Watermarks, contiguous rows, canonical SHA-256 parity, WAL recovery validation and separation of local tests from live assertions |
| Security | Least privilege, OIDC trust boundaries, private networking, SSM access, secrets handling, S3 evidence protection and teardown ownership |
| Reliability and operations | Timeouts, retries, orphan handling, observability, failure containment, rollback, cleanup and runbook usability |
| Supply chain and reproducibility | Pinned tool versions, hashes, provider locks, Packer plugin pin, immutable PostgreSQL image and repeatable builds |
| Cost control | No NAT/IGW, bounded ephemeral resources, snapshot/evidence retention, teardown deadlines and visible cost ownership |
| Evidence quality | Exact commit/CI provenance, test output, honest evidence class labels, missing gates and reproducible results |

## Role-specific challenge areas

### 1. Senior AWS Cloud Engineer
Focus on AWS resource semantics and correctness: EBS multi-volume snapshots, snapshot consistency, volume/device identity, Nitro NVMe mapping, AMI provenance, SSM connectivity, IAM policy scope, endpoint policies, region behavior and teardown inventory. Challenge assumptions about API response shape, eventual consistency, pagination and service-side defaults.

### 2. Senior Solutions Architect
Focus on end-to-end architecture, trust boundaries, fault domains, blast radius, state separation, private network design, availability, resilience, lifecycle, architecture alternatives and ADR rationale. Assess whether the architecture is appropriately minimal for a single bounded recovery drill.

### 3. Senior DevOps Engineer
Focus on CI/CD, repository workflow, Terraform state and locking, Packer reproducibility, supply-chain pinning, environment protection, OIDC, automation safety, drift, release controls and the quality of developer/operator feedback.

### 4. Senior Site Reliability Engineer
Focus on operational correctness: SLO/RTO/RPO definitions, independent timing measurements, recovery observability, retry behavior, idempotency, failure injection, runbook clarity, paging/diagnostics, cleanup guarantees and post-restore verification. Flag any timing or recovery claim not supported by measurement.

### 5. Chief Cloud Security Lead
Focus on threat model, IAM least privilege, privilege escalation, GitHub OIDC conditions, secrets exposure, lateral movement, metadata service settings, network egress, S3 Object Lock, evidence authenticity, deletion controls, break-glass, auditability and abuse cases. Raise all Critical/High risks explicitly.

### 6. Technical Hiring Manager
Focus on professional engineering quality and role relevance: problem framing, business value, architectural trade-offs, proof of implementation, tests, operational maturity, security reasoning, documentation, demo/readme clarity and whether the evidence justifies the claimed level. Do not grade based on ambition alone; grade the delivered evidence.

## Independent review response template

Copy and complete this section without changing another reviewer's response.

**Reviewer name:**  
**Role assessed:**  
**Organization/affiliation:**  
**Date and timezone:**  
**Conflict of interest / independence disclosure:**  
**Exact Git commit SHA reviewed:**  
**Exact successful CI run reviewed:**  

**Overall score (0.0–10.0):**  
**Recommendation:** ACCEPT / CONDITIONAL / REJECT

**Category scores and rationale**
- Architecture and correctness:
- Implementation quality:
- Data integrity:
- Security:
- Reliability and operations:
- Supply chain and reproducibility:
- Cost control:
- Evidence quality:

**Evidence references:**  
List repository paths, line ranges, CI links, tests and exact evidence artifacts. Distinguish things directly verified from things inferred.

**Findings**
For each finding include:
- Severity: CRITICAL / HIGH / MEDIUM / LOW.
- Evidence/location.
- Why it matters.
- Reproduction or verification method.
- Required remediation.
- Whether the finding blocks Design Freeze.

**Unverified assumptions / limitations:**  

**Final rationale:** Explain why the numeric score is justified. State whether the work is ready for a controlled live-drill design review; do not claim that a live AWS drill has passed.

**Reviewer signature or attributable approval reference:**  

## What this review does not authorize

This review does not authorize AWS API calls, Terraform plan/apply/destroy, Packer builds, IAM changes, deployments, snapshots, restores, Object Lock retention or spend. Those require separate owner approvals and the Phase 4 cost/security gate.

Scorecard B must be completed separately after the real approved live drill, evidence validation and full teardown. No Scorecard B score may be inferred from this Scorecard A review.
