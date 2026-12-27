# RestoreProof — Phase 5 Resource & Deployment Manifest

**Status:** **NOT DEPLOYED / NOT AUTHORIZED** (additional AWS budget: **₹0**)  
**Region:** `ap-south-1` (Mumbai, single AZ default)  
**Terraform version:** `1.10.5` (provider locks committed; validated offline in isolated Linux container with zero AWS calls)  
**Engineering branch:** `chatgpt/rc5-engineering` (current code changes are still subject to exact-head CI)  
**Last successful code-validation commit:** `5214f6d7c4273115d6a3ae3f372d0c27a21f91f1` ([Run #265](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52132619249), all three jobs passed). Phase 2 helper, IAM policy contract and baseline-aware teardown code/tests passed; later documentation synchronization requires its own exact-head CI run.

---

## 1. Root 1 — `infra/bootstrap-oidc` (Persistent Foundation, 12 managed `resource` blocks, 3 `data` blocks)

| Terraform Resource | Purpose | Lifetime / Billing |
|---|---|---|
| `aws_s3_bucket.tf_state` | Remote Terraform state storage | Persistent (low S3 storage cost) |
| `aws_s3_bucket_public_access_block.tf_state` | Block all public access | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_s3_bucket_versioning.tf_state` | State version history | Persistent (versioned storage cost) |
| `aws_s3_bucket_server_side_encryption_configuration.tf_state` | SSE-S3 encryption | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_s3_bucket_lifecycle_configuration.tf_state` | Lifecycle/abort incomplete multipart | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_iam_openid_connect_provider.github` | GitHub Actions OIDC trust | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_iam_policy.restoreproof_permissions_boundary` | Hard IAM ceiling for project roles | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_iam_role.terraform_plan` + `aws_iam_role_policy_attachment.plan_readonly` + `aws_iam_role_policy.plan_state_lock` | Read-only plan role + state lock | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_iam_role.terraform_apply` + `aws_iam_role_policy.apply_scoped` | Scoped apply role (human approval gate) | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |

---

## 2. Root 2 — `infra/evidence` (Persistent Evidence Vault, 8 managed `resource` blocks, 1 `data` block)

| Terraform Resource | Purpose | Lifetime / Billing |
|---|---|---|
| `aws_s3_bucket.evidence` | Immutable restore-evidence vault | Persistent (storage cost continues post-drill) |
| `aws_s3_bucket_ownership_controls.evidence` | `BucketOwnerEnforced` | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_s3_bucket_versioning.evidence` | Object versioning | Persistent (versioned storage cost) |
| `aws_s3_bucket_object_lock_configuration.evidence` | `GOVERNANCE` mode, 7-day retention | Persistent (prevents ordinary early delete; remains billable) |
| `aws_s3_bucket_server_side_encryption_configuration.evidence` | SSE-S3 encryption | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_s3_bucket_public_access_block.evidence` | Block all public access | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_s3_bucket_lifecycle_configuration.evidence` | 1-day abort incomplete multipart upload | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |
| `aws_s3_bucket_policy.evidence` | Explicit deny bypass/retention override + VPCE gate | Persistent; no standalone hourly service fee, but account for all dependent storage, requests and tax costs |

---

## 3. Root 3 — `infra/cleanroom` (Ephemeral Drill Environment, 35 managed `resource` blocks, 9 `data` blocks)

**Total across all 3 roots:** 55 managed `resource` blocks (`12 + 8 + 35`) and 13 `data` blocks. `scripts/teardown_audit.py` audits **29** distinct resource classes (`ALL_RESOURCE_CLASSES`) with token pagination and fail-closed verification.

**Network isolation:** Private VPC + private subnet. **Zero NAT Gateways. Zero Internet Gateways.**

| Category | Terraform Resources | Cost / Teardown |
|---|---|---|
| Private VPC & Routing | `aws_vpc.cleanroom`, `aws_default_security_group.cleanroom`, `aws_subnet.cleanroom_private`, `aws_route_table.cleanroom_private`, `aws_route_table_association.cleanroom_private` | No compute hourly rate by itself; account for dependent services, addresses, traffic and retained resources in the current estimate. |
| Security Groups & Rules | `aws_security_group.vpce`, `aws_security_group.validator`, `aws_vpc_security_group_ingress_rule.vpce_from_validator`, `aws_vpc_security_group_egress_rule.validator_to_vpce`, `aws_vpc_security_group_egress_rule.validator_to_s3` | No standalone hourly charge; verify that no billable dependent resource remains. |
| VPC Endpoints | `aws_vpc_endpoint.s3_gateway`, `aws_vpc_endpoint.ssm`, `aws_vpc_endpoint.ssmmessages` | The SSM interface endpoints incur hourly and applicable data-processing charges per AZ while provisioned. Include exact endpoint-hours and data in the current Phase 4 estimate; historical v1.1 numeric amounts are withdrawn. |
| Validator IAM | `aws_iam_role.validator`, `aws_iam_role_policy.validator_minimal`, `aws_iam_instance_profile.validator` | No standalone hourly charge; permissions must remain narrowly scoped. |
| Logs & Alarms | `aws_cloudwatch_log_group.{orchestrator,reaper,sfn}` (7-day retention), `aws_cloudwatch_metric_alarm.{sfn_executions_failed,orchestrator_errors,reaper_errors}` | Price actual ingestion, stored bytes, alarm/metric usage and retention; do not assume shared free allowances. |
| Orchestration | `aws_iam_role.orchestrator`, `aws_iam_role_policy.orchestrator_policy`, `aws_lambda_function.orchestrator`, `aws_iam_role.sfn`, `aws_iam_role_policy.sfn_invoke`, `aws_sfn_state_machine.drill` | Price Lambda runtime, Step Functions transitions, logs and retries; do not assume shared free allowances. |
| 6-Hour Orphan Reaper | `aws_iam_role.reaper`, `aws_iam_role_policy.reaper_policy`, `aws_lambda_function.reaper`, `aws_cloudwatch_event_rule.reaper_6h`, `aws_cloudwatch_event_target.reaper_6h`, `aws_lambda_permission.allow_eventbridge_reaper` | Price Lambda runtime, schedule invocations, logs and retries using the actual drill window. |
| Cost Guardrail | `aws_budgets_budget.monthly_guardrail` (notification-only; NOT a hard cap) | Alert only; cannot stop charges. |

---

## 4. Future Authorized Deployment & Teardown Procedure (DO NOT RUN NOW)

**This is not an authorization.** The current additional AWS spend limit is ₹0; this deployment procedure must not be executed until the owner completes Phases 2–4, verifies a fully covered funding source, signs the cost worksheet and separately authorizes each exact stage.

1. Complete Phases 2, 3 and 4 ([BLOCKER-002](../blockers/BLOCKER-002-phase2-aws-ami-read-auth.md), [BLOCKER-003](../blockers/BLOCKER-003-scorecard-a-independent-reviews.md), [BLOCKER-004](../blockers/BLOCKER-004-zero-budget-live-aws-gate.md)).
2. Capture the account/region full-scope read-only teardown baseline **before deployment**, using the documented approved baseline procedure in [`runbook-teardown.md`](../runbook-teardown.md). The baseline includes untagged resources and may include unrelated account resources; store it securely.
3. Obtain separate owner approval of each Terraform plan in order: `bootstrap-oidc` → `evidence` → `cleanroom`. Review exact resources and dependencies. Do not use `-auto-approve`.
4. Only after separate Terraform apply authorization, apply the exact approved plan. Any source commit, state or plan change requires fresh review and authorization.
5. After the bounded drill window, produce and review a saved destroy plan for `infra/cleanroom`. Obtain separate owner approval for its exact hash/resource list and only then apply that saved plan.
6. Run a full-scope teardown inventory comparison with the saved pre-deployment baseline. The auditor never deletes resources. **Every new resource ID requires manual ownership verification**; new IDs may be unrelated resources created by another operator or service during the drill window.
7. AMI deregistration and deletion of associated backing snapshots are separate destructive actions requiring separate written approval for the exact AMI/snapshot IDs and dependency review.
8. Preserve `infra/bootstrap-oidc` and `infra/evidence` unless the owner separately authorizes changes to those persistent roots. Include their ongoing versioned-state and Object Lock storage costs in the estimate.

The old v1.1 endpoint/monthly and drill-price figures are withdrawn. Use only a current dated AWS Pricing Calculator estimate and verified eligible funding/credit coverage. A budget alert is not a spending cap.
