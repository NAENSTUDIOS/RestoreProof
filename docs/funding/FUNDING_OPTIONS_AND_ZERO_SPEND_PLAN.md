# RestoreProof — Funding Options & Zero-Out-of-Pocket Plan

**Research date:** 27 December 2026  
**Region:** `ap-south-1` (Mumbai)  
**Approved additional out-of-pocket AWS budget:** **₹0**  
**Status:** RESEARCH ONLY — no credit/eligibility assumed, no application submitted, no AWS spend authorized.

## 1. Governing rule

A cost estimate is **not** spending authorization. The Terraform `$5` AWS Budget is a notification only; it is not a hard cap and cannot stop resources or guarantee a maximum bill.

No live AWS deployment may proceed unless the owner verifies that an eligible funding source covers the **entire current upper-bound cost**, including service usage, data processing, tax, FX and retained storage, with **₹0 uncovered out-of-pocket spend**. Funding must explicitly cover the services, region, account and dates in the approved design.

The old v1.1 cost-model numbers (including 1-hour/4-hour drill totals, parked-drill totals, retained-AMI snapshot amounts, endpoint orphan totals, the former ₹92.83 FX input and assumed GST conversion) are withdrawn. They were illustrative calculations based on unverified rates and dimensions; do not use them for funding or approval.

## 2. Funding routes to verify

| Route | What must be checked | Current project disposition |
|---|---|---|
| Existing AWS account credits | Billing Console → Credits; expiry, covered services, eligible region/account, taxes and usage restrictions. | **UNVERIFIED** — owner must inspect privately. No billing access was used here. |
| AWS Free Tier | Current account plan and service eligibility, account age, region, usage limits, endpoint/EBS/snapshot coverage, expiry and tax exclusions. | **NOT ASSUMED** — do not presume existing accounts qualify for new-account benefits. |
| AWS Educate | Current learner eligibility and sandbox service restrictions; establish whether custom VPC/EBS/Terraform workloads are supported. | **NOT A FUNDING SOURCE FOR THIS ACCOUNT** unless AWS confirms direct eligible credit and service coverage. Sandbox labs are not proof of direct account credits. |
| AWS Academy / institutional support | Confirm participating institution, current learner/educator eligibility and whether credits can be used in the owner's own AWS account. | **UNVERIFIED** — do not assume institutional access or credit availability. |
| AWS Activate | Genuine startup eligibility, provider relationship if required, credit amount, expiration and covered service list. | **NOT ASSUMED** — do not create or claim a startup identity to qualify. |

Official program pages to re-check directly before an application:
- AWS Free Tier: https://aws.amazon.com/free/
- AWS Activate: https://aws.amazon.com/activate/
- AWS Educate: https://aws.amazon.com/education/awseducate/

These links are starting points, not proof of eligibility, grant availability or account credit coverage. Confirm the current terms with AWS and the institution/provider as applicable.

## 3. Current project cost basis

There is **no approved numeric live-drill estimate**. The historical v1.1 totals have been withdrawn. The current [Cost Model](../cost-model.md) lists the billable resource categories and requires current pricing from the [AWS Pricing Calculator](https://calculator.aws/).

The following cost drivers must be fully priced in the Phase 4 worksheet:
- Source and validator EC2 instance families, sizes, architecture and maximum duration.
- Public IPv4 allocation if any; the cleanroom validator must have no public IP.
- EBS data/WAL/restore volume capacity, performance settings and attachment/deletion timing.
- Snapshot count, incremental stored data, failed attempts and retention period.
- SSM interface endpoints by endpoint type, AZ count, hourly duration and data processing.
- S3 state/evidence storage, versions, requests, Object Lock retention and lifecycle.
- CloudWatch log ingestion, retention, metrics and alarms.
- Lambda invocations/duration, Step Functions transitions, EventBridge invocations and retries.
- Data transfer, cross-AZ/cross-region paths, taxes, FX and potential support/tax charges.
- Failure/retry/orphan margin and retained resources after compute teardown.

The estimate must include a base case and conservative upper bound, not just a nominal one-hour run. Endpoint and Object Lock/storage costs can continue after EC2 stops.

## 4. Required owner verification and worksheet

Before Phase 4 can be considered:

1. The owner privately checks the account's credits and funding eligibility; do not share account IDs, billing screenshots with identifiers, access keys or credentials.
2. The exact candidate commit and complete resource inventory are frozen.
3. A dated AWS Pricing Calculator estimate is created for `ap-south-1` using the real resource quantities, maximum runtime, endpoints, snapshots, retention and failure allowance.
4. The estimate URL/ID, generated UTC time, inputs, tax/FX basis and credit coverage are attached to [`phase4-cost-authorization-worksheet.md`](../phase4-cost-authorization-worksheet.md).
5. Every line item and tax is covered by a verified eligible funding source; the uncovered and additional out-of-pocket amounts both equal ₹0.
6. The owner signs the worksheet and separately authorizes each named action. Approval for one stage does not authorize the next.

## 5. Stop conditions

Keep Phases 5–7 blocked if:
- Credit coverage, expiry or service eligibility cannot be verified.
- Tax, FX, regional rates, endpoint hours, snapshot storage or Object Lock retention remain unpriced.
- The conservative upper bound is not fully covered.
- The resource inventory, commit, region, time window or owner-approved change differs from the estimate.
- Resource ownership or cleanup responsibility is unclear.

Do not substitute the old illustrative drill totals or endpoint monthly figures for a current estimate.

**Current disposition:** funding remains unverified, additional AWS out-of-pocket budget remains **₹0**, and no Terraform apply/destroy, Packer build, deployment, snapshot/restore or live evidence publication is authorized.
