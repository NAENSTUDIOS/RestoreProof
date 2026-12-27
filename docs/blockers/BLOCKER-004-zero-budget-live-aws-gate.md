# BLOCKER REPORT

**Blocker ID:** BLOCKER-004  
**Phase:** 4–7 — Cost authorization, AWS provisioning, live restore drill, teardown & release  
**Component:** `docs/phase4-cost-authorization-worksheet.md`, `infra/*`, `packer/validator-ami.pkr.hcl`  
**Severity:** Critical (blocks all chargeable AWS operations)  
**Status:** OPEN — ₹0 additional AWS budget in effect  
**Affected functionality:** Terraform apply/destroy, Packer AMI build, live multi-volume EBS snapshot/restore drill, live teardown audit  

### Actual problem

The approved additional out-of-pocket AWS budget is **₹0**. Provisioning AWS resources, building an AMI, running a live EBS restore drill, and retaining S3 Object Lock evidence can incur charges (estimated ~`₹6.14` incl. 18% GST for a 1-hour drill, plus ~`₹43.82/mo` if keeping an 8 GB AMI snapshot, or ~`₹1,759.21/mo` if SSM interface endpoints are left orphaned).

### Reproduction

Not applicable (financial and change-authorization gate).

### Error output

None — no deployment or spend attempted.

### Root cause

The $5 Terraform AWS Budget is notification-only, not a hard spending cap. Free Tier or promotional credits cannot be assumed without explicit owner verification and approval.

### Work already attempted

- Audited itemized cost model (`docs/cost-model.md`) and prepared authorization worksheet (`docs/phase4-cost-authorization-worksheet.md`).
- Validated all three Terraform roots (`infra/bootstrap-oidc`, `infra/evidence`, `infra/cleanroom`) and Checkov (`219/0/27`) in an isolated Linux container with zero AWS calls.

### Required owner action

Complete and sign `docs/phase4-cost-authorization-worksheet.md` with current AWS Pricing Calculator estimates, verified credit/funding coverage, exact resource lifetime, teardown deadline, and explicit change authorization before any Phase 5–7 AWS mutation.

### Recommended solution

Keep all AWS infrastructure undeployed until Phases 1–3 are closed and an approved zero-out-of-pocket funding source covers the exact upper-bound drill cost.

### Resume prompt

`I have completed and approved docs/phase4-cost-authorization-worksheet.md with verified funding coverage and authorize the exact Phase 5 plan for commit <SHA>. Do not apply until I review the plan.`

### Work that can continue

Local offline tests, mocked failure-injection tests, static validation, and documentation.
