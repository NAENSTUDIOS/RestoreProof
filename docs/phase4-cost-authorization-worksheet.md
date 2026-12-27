# RestoreProof — Phase 4 Cost, Funding and Change Authorization Worksheet

**Region:** ap-south-1 (Mumbai)  
**Project:** RestoreProof v6.2-Hardening-RC5  
**Default additional out-of-pocket budget:** ₹0  
**Status:** NOT APPROVED — complete only with current architecture dimensions and a current AWS pricing estimate.

## 1. Purpose and hard stop

This worksheet must be completed before any resource-changing AWS action in Phases 5–7. A cost estimate is not authorization. An approval to read AWS metadata is not approval to create resources. No AWS resource may be deployed because a calculator result appears small.

The ₹0 additional-spend requirement means the full estimated and actual cost must be covered by a funding source explicitly accepted by the owner, such as verified eligible credits, without additional out-of-pocket spend. Do not assume credits cover every service, tax, retention period or region. If any component is uncovered or eligibility is uncertain, the live drill is blocked.

Use the [AWS Pricing Calculator](https://calculator.aws/) for the current region and exact resource dimensions. Save the estimate and its date/version with this worksheet. Use current account credit/discount eligibility evidence where applicable. Do not use guessed historical hourly rates.

## 2. Freeze the scope before pricing

Fill every field before calculating.

| Input | Approved value | Evidence/reference |
|---|---|---|
| AWS account ID (store privately) | PENDING | PENDING |
| Region | ap-south-1 | Fixed project region |
| Exact Git commit SHA | PENDING | PENDING |
| Drill window (date/time/timezone) | PENDING | PENDING |
| Maximum end-to-end window | PENDING | PENDING |
| Maximum validator AMI build duration | PENDING | PENDING |
| Validator EC2 instance type | t4g.small (Packer template default; confirm) | PENDING |
| Cleanroom EC2 instance type/count | PENDING | PENDING |
| PGDATA EBS volume type/size/IOPS/throughput | PENDING | PENDING |
| PGWAL EBS volume type/size/IOPS/throughput | PENDING | PENDING |
| Snapshot count and expected retained GiB-hours | PENDING | PENDING |
| VPC endpoint types/count/duration | PENDING | PENDING |
| S3 evidence volume/requests/retention | PENDING | PENDING |
| Object Lock mode/retention period | PENDING | PENDING |
| CloudWatch log volume/retention | PENDING | PENDING |
| Step Functions executions/state transitions | PENDING | PENDING |
| Lambda invocations/runtime/memory | PENDING | PENDING |
| KMS keys/requests (if used) | PENDING | PENDING |
| Data transfer and NAT/IGW | NAT = NONE; IGW = NONE | Verify from approved design |
| Applicable taxes and currency conversion | PENDING | Current estimate/account billing basis |
| Teardown deadline and responsible operator | PENDING | PENDING |

Do not estimate from an unspecified volume size, retention period, endpoint count or runtime. If the architecture changes, reprice it.

## 3. Resource cost inventory

Include all one-time, hourly, per-request, storage, retention and data-transfer dimensions. Mark a row N/A only with a reason.

| Resource/cost driver | Quantity and duration | Estimate (INR) | Funding/credit coverage | Evidence |
|---|---|---:|---|---|
| Validator EC2 during AMI build | PENDING | PENDING | PENDING | PENDING |
| AMI backing EBS snapshots/storage | PENDING | PENDING | PENDING | PENDING |
| Cleanroom EC2 runtime | PENDING | PENDING | PENDING | PENDING |
| PGDATA EBS volume runtime | PENDING | PENDING | PENDING | PENDING |
| PGWAL EBS volume runtime | PENDING | PENDING | PENDING | PENDING |
| Source EBS snapshots | PENDING | PENDING | PENDING | PENDING |
| Restored EBS volumes | PENDING | PENDING | PENDING | PENDING |
| Additional/failed-run snapshots | PENDING | PENDING | PENDING | PENDING |
| SSM interface endpoints (each required AZ) | PENDING | PENDING | PENDING | PENDING |
| S3 Gateway endpoint | Verify current regional rate; do not assume ancillary transfer is free | PENDING | PENDING | PENDING |
| S3 evidence storage and requests | PENDING | PENDING | PENDING | PENDING |
| Object Lock retained storage | PENDING | PENDING | PENDING | PENDING |
| CloudWatch logs/metrics/alarms | PENDING | PENDING | PENDING | PENDING |
| Step Functions Standard | PENDING | PENDING | PENDING | PENDING |
| Lambda | PENDING | PENDING | PENDING | PENDING |
| EventBridge/SQS or other workflow services, if deployed | PENDING | PENDING | PENDING | PENDING |
| KMS key and API requests, if deployed | PENDING | PENDING | PENDING | PENDING |
| Data transfer / egress | PENDING | PENDING | PENDING | PENDING |
| Applicable taxes | PENDING | PENDING | PENDING | PENDING |
| Other (name every item) | PENDING | PENDING | PENDING | PENDING |
| **Total estimated cost** |  | **PENDING** | **PENDING** | **PENDING** |

Important: S3 Object Lock retention can keep evidence storage billable after the ephemeral cleanroom has been destroyed. It may also prevent ordinary deletion before the retention date. The evidence vault and Terraform state bucket are not automatically ephemeral. Include their ongoing retention cost and ownership.

## 4. Cost formula and sensitivity

Estimate at least:
- One-time build cost.
- Runtime cost for the complete authorized window.
- EBS provisioned capacity and snapshot storage.
- VPC endpoint hourly and data processing charges.
- S3 storage, PUT/GET/LIST requests and retention.
- Logs, metrics, workflow transitions, functions and encryption requests.
- Data transfer and applicable taxes.
- An explicitly justified failure/retry allowance.

Calculate the base case and an upper bound. A failed drill can leave snapshots, AMIs, volumes, logs or retained evidence behind; do not price only the happy path.

**Estimate URL / ID:** PENDING  
**Estimate generated at (UTC):** PENDING  
**Currency and exchange basis:** PENDING  
**Upper-bound cost including tax:** PENDING  
**Eligible credits available:** PENDING  
**Credit expiry date and applicable services:** PENDING  
**Verified uncovered amount:** PENDING  
**Additional out-of-pocket amount:** must be ₹0.

## 5. Mandatory security and operational preflight

- [ ] No NAT Gateway and no Internet Gateway in the cleanroom network.
- [ ] Only explicitly required VPC endpoints are present; endpoint hourly/data charges are included.
- [ ] Route tables, security groups, endpoint policies and egress are reviewed.
- [ ] GitHub OIDC trust is restricted to the exact repository, branch and protected environment.
- [ ] Plan role and apply role are separate; apply has a human approval boundary.
- [ ] Terraform state bootstrap/migration/locking and recovery are rehearsed.
- [ ] Persistent state/evidence resources are separated from ephemeral cleanroom resources.
- [ ] Object Lock mode, retention date and continuing storage cost are understood.
- [ ] Maximum volume/snapshot count and resource lifetime are bounded.
- [ ] A resource inventory and ownership/tagging plan is recorded before apply.
- [ ] Rollback and cleanup procedures are rehearsed without deleting persistent evidence/state.
- [ ] Teardown audit covers every resource class and fails closed on API errors or pagination gaps.
- [ ] Budget alert/stop trigger and responsible operator are recorded.
- [ ] Actual billing/cost evidence will be captured after the drill.

## 6. Explicit change authorization

No resource-changing action is authorized until this section is completed and signed.

**Approved exact Git commit SHA:** PENDING  
**AWS account ID:** PENDING  
**Region:** ap-south-1  
**Approved resource list:** PENDING  
**Explicitly excluded resources:** NAT Gateway, Internet Gateway, EKS, OpenSearch, RDS and any resource not named above  
**Approved action window:** PENDING  
**Maximum total estimated cost including taxes:** PENDING  
**Verified credit/funding source and eligibility:** PENDING  
**Additional out-of-pocket limit:** ₹0  
**Maximum runtime:** PENDING  
**Snapshot/evidence retention:** PENDING  
**Teardown deadline:** PENDING  
**Named operator / backup operator:** PENDING  
**Rollback authority:** PENDING  
**Owner authorization reference and date/time:** PENDING  
**Security reviewer approval reference:** PENDING

The approval must name the exact operations authorized (for example, Terraform plan/read, Terraform apply, Packer build, EBS snapshot/restore, S3 Object Lock write and Terraform destroy). A generic “proceed” does not authorize unlisted operations.

## 7. Stop conditions

Do not deploy, or stop immediately under the approved incident process, if any of the following occurs:

- Any estimated or actual cost exceeds the approved upper bound or lacks confirmed eligible funding.
- Any resource, region, account, instance, volume, endpoint, retention period or snapshot is outside the approved list.
- An Internet Gateway, NAT Gateway, public route or unapproved egress path appears.
- IAM/OIDC trust is broader than the reviewed design.
- Volume identity, PGDATA/PGWAL separation, snapshot membership or lease ownership is ambiguous.
- Evidence integrity, signature, Object Lock or cleanup cannot be verified.
- API errors, incomplete pagination or unknown resource owners make inventory inconclusive.
- Any source commit changes after approval without a new review and authorization.

**Phase 4 result:** BLOCKED / NOT APPROVED until every required field, estimate, funding proof and approval is complete.
