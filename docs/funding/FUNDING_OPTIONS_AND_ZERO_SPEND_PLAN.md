# RestoreProof — Funding Options & Zero-Out-of-Pocket Plan

**Date checked:** 27 December 2026  
**Region:** `ap-south-1` (Mumbai)  
**Approved additional out-of-pocket budget:** **₹0**  
**Status:** RESEARCH ONLY — no program applied for, no credits assumed, no AWS spend authorized.

---

## 1. Key Principle

A cost estimate is **not** spending authorization. The Terraform `$5` AWS Budget is **notification-only**, not a hard cap. Live AWS deployment (Phases 5–7) remains **BLOCKED** until a verified, eligible funding source covers the **entire upper-bound cost including taxes and post-teardown retention** with **₹0** uncovered out-of-pocket spend.

---

## 2. Evaluated Official AWS Funding Routes

| Program | Official Eligibility Summary | Direct Account Credits for RestoreProof? | Caveats & Risks |
|---|---|---|---|
| **Existing account verified AWS credits** | Must be verified directly in the owner's Billing Console (Credits page). | **Unverified — owner must check** | Credits may exclude specific services, regions, or taxes (e.g. 18% AISPL GST). Expiry dates apply. |
| **AWS Free Tier (2025–2026 new-account plan)** | New eligible AWS accounts only; up to `$100` on sign-up + up to `$100` via designated learning activities (up to `$200` total, valid up to 6 months or until exhausted). | **Only if owner creates a new eligible account** | Does **not** apply automatically to existing accounts. `Free account plan` caps spend until upgraded; confirm exact service coverage for VPC Interface Endpoints, EBS, and Object Lock before relying on it. |
| **AWS Educate** | Individuals aged 13+, no credit card required, no formal enrollment required. | **No** | AWS Educate no longer issues direct personal AWS account credit grants; it provides sandbox/hands-on labs only, which cannot run custom Terraform/multi-volume EBS RestoreProof deployments. |
| **AWS Academy / institutional credits** | Requires active enrollment/affiliation with a participating university or institution. | **Only if verified eligible** | Do not assume availability without institutional confirmation. |
| **AWS Activate (Founders / Portfolio)** | Eligible early-stage startups (`$1,000` self-funded / higher for provider-backed). | **Only for genuinely eligible startups** | Do **not** use a fabricated startup identity. Subject to AWS review and approval. |

Official sources consulted (27 Dec 2026):
- AWS Free Tier: `https://aws.amazon.com/free/`
- AWS Activate: `https://aws.amazon.com/activate/`

No billing console was accessed, no application was submitted, and no terms were accepted.

---

## 3. RestoreProof Cost Exposure Scenarios (`ap-south-1`, from `docs/cost-model.md`)

Illustrative rate from `docs/cost-model.md`: `1 USD = ₹92.83` pre-tax / `₹109.54` incl. 18% India AISPL GST. Always refresh with the [AWS Pricing Calculator](https://calculator.aws/) before approving any live change.

| Scenario | Pre-Tax USD | Pre-GST INR | Incl. 18% GST INR | Key Cost Driver |
|---|---:|---:|---:|---|
| Nothing deployed | `$0.00` | `₹0.00` | `₹0.00` | No active resources |
| 1-hour live drill (all resources deleted immediately) | `~$0.0560` | `~₹5.20` | `~₹6.14` | 2× `t4g.small` + 2 SSM EPs (1 AZ) + EBS |
| 4-hour live drill (computed linearly on hourly drivers) | `~$0.2240` | `~₹20.79` | `~₹24.54` | 2× `t4g.small` + 2 SSM EPs (1 AZ) + EBS |
| 24-hour parked drill | `~$1.344` | `~₹124.76` | `~₹147.22` | SSM EPs (`$0.528`) + EC2 (`$0.538`) + EBS |
| Optional 8 GB Validator AMI snapshot retention / mo | `$0.40` | `₹37.13` | `₹43.82` | EBS snapshot storage continues after EC2 stops |
| **Orphan leak: 2 SSM EPs forgotten 24×7 (1 AZ, 730 hr/mo)** | **`$16.06`** | **`₹1,490.85`** | **`₹1,759.21`** | **VPC Interface Endpoints bill continuously until deleted** |
| **Orphan leak: 2 SSM EPs forgotten 24×7 (2 AZs, 1,460 hr/mo)** | **`$32.12`** | **`₹2,981.70`** | **`₹3,518.42`** | **285× more than a 1-hour drill** |

**Resources that continue billing after EC2 stops:**
- VPC Interface Endpoints (`ssm`, `ssmmessages`) — billed per endpoint/AZ-hour until deleted.
- Provisioned EBS `gp3` volumes — billed until deleted.
- EBS snapshots & AMI backing snapshots — billed until deleted/deregistered.
- S3 evidence objects, versions, and Object Lock GOVERNANCE-retained versions — remain billable for their retention period and cannot be ordinarily deleted early.
- CloudWatch Logs (7-day retention configured).

---

## 4. Recommended Zero-Spend Strategy

1. Keep all live AWS resources **undeployed** until a verified eligible funding source covers the upper-bound estimate + tax + retention period.
2. Owner privately checks the existing AWS Billing Console **Credits** page (do not share account IDs or billing credentials).
3. If no verified credit covers the drill and taxes, keep Phases 5–7 **BLOCKED** and ship the complete verified offline/local engineering package (Phase 1 CLOSED, Phase 2 AMI metadata once IAM permits, Phase 3 Scorecard A reviews).
4. Before any future live drill, execute and sign [phase4-cost-authorization-worksheet.md](../phase4-cost-authorization-worksheet.md).
