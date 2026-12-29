# RestoreProof Cost Model — Pricing Basis and Cost Drivers

**Region:** `ap-south-1` (Mumbai)  
**Status:** **NOT A CURRENT PRICE QUOTE / NOT APPROVED FOR SPENDING**  
**Additional out-of-pocket AWS budget:** **₹0**

## 1. Critical cost boundary

The previously circulated v1.1 numeric table used illustrative unit prices, FX and tax assumptions. Those figures are withdrawn as a basis for approval and must not be treated as a current AWS estimate, guaranteed bill, minimum drill cost, or spending cap.

The current project has no approved numeric live-drill estimate. The Phase 4 worksheet is deliberately marked PENDING until the exact resource dimensions and current regional prices are priced through the AWS Pricing Calculator and matched against verified funding/credit eligibility. Do not infer that a small one-hour estimate or Free Tier allowance makes the drill free.

The Terraform `$5` AWS Budget is an alert only. It is not a hard cap, does not stop resources, and does not prevent charges.

## 2. Local-only engineering cost

The local Docker Compose harness, Python tests, static Packer validation using synthetic input, and Terraform validation with `init -backend=false` make no AWS resource calls. Their AWS resource charge is ₹0. This does not account for a user's existing PC electricity, ISP/data plan, or any separately paid software/services.

## 3. Billable cost drivers to include in a future estimate

| Resource / driver | Why it must be priced |
|---|---|
| EC2 source and validator instances | Instance family/size, architecture, duration, tenancy, OS/software and stop/termination timing. |
| Public IPv4, if any | Hourly address charge and exact allocation duration. The cleanroom validator must not receive a public IP. |
| EBS volumes | Provisioned GiB, type, IOPS/throughput where applicable, attachment and deletion timing. |
| EBS snapshots | Incremental stored blocks, snapshot tier, retained duration, failed attempts and copies. |
| AMI backing snapshots | Storage can remain billable after the builder/instance exits until explicitly removed. |
| SSM interface endpoints | Each endpoint in each AZ is hourly billable plus applicable data processing. These are a significant unattended-resource risk. |
| S3 endpoints and traffic | Price the endpoint type and any related data processing/transfer; do not assume all data movement is free. |
| S3 state/evidence storage | Versioning, requests, replication if any, retained versions, and Object Lock duration. |
| CloudWatch | Log ingestion, stored bytes, metrics, alarms and retention. |
| Step Functions / Lambda / EventBridge | Executions, transitions, invocations, duration, memory, schedules and retries. |
| KMS | Customer-managed key hours and API requests if customer-managed keys are introduced. |
| Data transfer | Inter-AZ, internet egress, regional and cross-region transfer; include every path. |
| Taxes and FX | Applicable AISPL tax treatment, billing currency, actual exchange basis and any tax/FX variation. |
| Failure/retry allowance | Duplicate/failed attempts, orphan windows, snapshots that remain after errors, and extra logs. |

The design currently has two SSM interface endpoints (`ssm` and `ssmmessages`) in the cleanroom. They continue billing while provisioned, even when the validator is stopped. The S3 evidence bucket and remote Terraform state are persistent resources and can continue incurring storage/request costs after cleanroom teardown. Object Lock can prevent early ordinary deletion of protected object versions.

## 4. Required pricing method before Phase 4

Use the [AWS Pricing Calculator](https://calculator.aws/) for the current region and exact architecture. Complete all PENDING dimensions in [`phase4-cost-authorization-worksheet.md`](phase4-cost-authorization-worksheet.md), including:
- exact commit and complete resource inventory;
- source/validator instance types and maximum runtime;
- PGDATA/PGWAL volume sizes and performance settings;
- all snapshot counts and retention;
- interface endpoint count, AZ count and duration;
- S3 versions/Object Lock retention, logs, workflow transitions, Lambda calls and retries;
- tax, FX, billing account and eligible credit coverage;
- a base case and conservative upper bound including failure scenarios.

Save the calculator estimate ID/URL, UTC generation date, all inputs and credit-coverage evidence. Confirm that every component and tax is covered by an owner-verified funding source. The uncovered amount and additional out-of-pocket amount must remain ₹0.

## 5. No automatic teardown and no implied authorization

Do not run Terraform destroy or deregister an AMI merely because a cost model predicts savings. First inspect the exact proposed destroy plan, verify resource ownership and dependencies, then obtain explicit owner authorization for that exact plan. Follow [`runbook-teardown.md`](runbook-teardown.md).

**Current decision:** No live AWS operations, Terraform apply/destroy, Packer build, EBS snapshot/restore, or chargeable resource creation are authorized. Local/offline engineering may continue.
