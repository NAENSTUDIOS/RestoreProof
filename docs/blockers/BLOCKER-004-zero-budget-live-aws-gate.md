# BLOCKER REPORT

**Blocker ID:** BLOCKER-004  
**Phase:** 4–7 — Cost authorization, AWS provisioning, live restore drill, teardown & release  
**Severity:** Critical (blocks all chargeable AWS operations)  
**Status:** OPEN — approved additional out-of-pocket AWS budget remains **₹0**  
**Affected functionality:** Terraform apply/destroy, Packer AMI build, live multi-volume EBS snapshot/restore, Object Lock evidence retention and live teardown.

## Actual problem

No complete current regional cost estimate or verified funding source has been accepted. The historical v1.1 cost-model figures (including the earlier one-hour drill, AMI snapshot and endpoint orphan amounts) are withdrawn as an approval basis. They depended on illustrative unit prices, an FX assumption, tax treatment, a fixed runtime and specified-but-unverified resource quantities. They are not current guaranteed prices and must not be used to authorize a live drill.

The approved additional out-of-pocket budget is **₹0**. A live operation is permitted only if the owner verifies that every expected and failure-path charge, including tax and retained storage, is fully covered by eligible funding/credits and separately approves the exact operation. No such verified funding or authorization is recorded.

## Why a cost notification is insufficient

The Terraform `$5` AWS Budget is notification-only. It is not a spending cap, does not stop resources and cannot guarantee that charges stay below a threshold. Interface endpoints continue to bill while provisioned; EBS snapshots, AMI backing snapshots, S3 versions and Object Lock evidence can remain billable after compute teardown.

## Work completed without AWS spend

- The architecture and deployment manifest were reviewed offline.
- The detailed Phase 4 worksheet lists resource-level dimensions, funding, tax, FX, retention, upper-bound and approval fields.
- The cost model now explicitly marks old illustrative prices as withdrawn and requires a current AWS Pricing Calculator estimate.
- The teardown runbook has been changed to require a saved destroy plan, explicit owner approval and a baseline-aware read-only inventory comparison. No automatic destroy or broad deletion is instructed.
- No live AWS resource has been created or modified for this review.

## Required owner action

1. Verify the available credits/funding privately in the billing account and confirm eligible services, regions, tax coverage and expiry.
2. Freeze the exact source commit and all resource dimensions in `docs/phase4-cost-authorization-worksheet.md`.
3. Generate and attach a current AWS Pricing Calculator estimate for `ap-south-1`, including upper-bound/failure/retry and retention costs.
4. Ensure the additional out-of-pocket amount remains ₹0.
5. Sign the worksheet and separately authorize each exact operation (plan, apply, Packer build, live restore, evidence write, destroy and any AMI/snapshot deletion). Each approval must reference the exact commit, resource list and time window.

## Stop conditions

If credit coverage is uncertain, a service/tax is uncovered, an endpoint/retained object cost is not quantified, or resource ownership/deletion is unclear, the live drill remains blocked. Do not substitute the old illustrative ₹6.14 / ₹43.82 / ₹1,759.21 amounts for current pricing.

## Resume prompt

`I have completed docs/phase4-cost-authorization-worksheet.md with a dated AWS Pricing Calculator estimate and verified funding coverage. Review the exact resource list and cost ceiling only; do not apply or deploy until I separately approve the named action.`

**Current disposition:** BLOCKED / NOT APPROVED. Additional AWS spend remains **₹0**.
