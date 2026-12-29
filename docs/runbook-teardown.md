# RestoreProof Teardown & Zero-Leftover Verification Runbook

**Status:** Operator procedure only — **NOT AUTHORIZED** under the current ₹0 additional-spend decision.  
**Scope:** Future, separately approved `ap-south-1` drill. This document does not authorize Terraform destroy, AMI deregistration, snapshot deletion, or any other AWS mutation.

## 0. Mandatory authorization and evidence boundary

Do not run any commands in this runbook until all applicable gates are closed and the owner has authorized the exact destructive actions, resource scope, commit, region, time window and funding coverage in writing.

A teardown audit is a read-only inventory. It does not authorize deletion. A `terraform plan -destroy` is a proposed change, not permission to apply it. The cleanroom stack is separate from the persistent Terraform state and evidence vault; never destroy `infra/bootstrap-oidc` or `infra/evidence` as part of cleanroom teardown.

## 1. Capture a full-scope baseline before deployment

Only after the owner authorizes the read-only full-scope audit, capture the regional and account-global inventory **before** creating RestoreProof resources:

```powershell
python scripts/teardown_audit.py --live --include-untagged --region ap-south-1 --project RestoreProof --save-inventory-json artifacts/teardown/baseline-before-drill.json
```

This is deliberately broader than a RestoreProof-tagged scan. `--include-untagged` queries every resource class the auditor supports in the selected region and account-global IAM/Budgets/S3 resources. It may contain unrelated resources. Store the baseline securely as local operational data; it is not immutable AWS evidence and may contain account resource identifiers.

## 2. Compare the post-drill inventory with the baseline

After the drill, and only with separately authorized read-only inventory access:

```powershell
python scripts/teardown_audit.py --live --include-untagged --baseline-json artifacts/teardown/baseline-before-drill.json --region ap-south-1 --project RestoreProof
```

The audit reports IDs that are new relative to the baseline. **A new ID is not proof that it belongs to RestoreProof.** Another service, user or administrator may have created an unrelated resource during the same period. For every returned ID, establish ownership using project tags, exact names, VPC/subnet/role relationships, creation timestamps and the approved drill change record.

Never terminate/delete every item in `unexpected_orphans` automatically. Do not delete resources whose ownership is uncertain. Escalate uncertain IDs to the owner/account administrator.

For a narrower project-tag/name scan (which does not detect untagged resources), use:

```powershell
python scripts/teardown_audit.py --live --region ap-south-1 --project RestoreProof
```

A report is clean only when every required resource class was queried, pagination is complete, no new candidate IDs remain unclassified, and all deliberately retained resource IDs are documented as explicit exceptions.

## 3. Review and authorize cleanroom destruction

The cleanroom Terraform root is the only stack in this step. First produce a saved destroy plan:

```powershell
terraform -chdir=infra/cleanroom plan -destroy -input=false -out=cleanroom-destroy.tfplan
terraform -chdir=infra/cleanroom show -no-color cleanroom-destroy.tfplan
Get-FileHash .\infra\cleanroom\cleanroom-destroy.tfplan -Algorithm SHA256
```

Review every resource and dependency in the plan. Confirm it contains only the approved ephemeral cleanroom resources and does not remove the persistent bootstrap/state or evidence roots. Send the plan output, its SHA-256, exact commit and expected billable-resource removal list to the owner.

**Stop here until the owner separately approves applying that exact destroy plan.** After the approval is recorded, apply the exact saved plan (do not re-plan or use `-auto-approve`):

```powershell
terraform -chdir=infra/cleanroom apply -input=false .\cleanroom-destroy.tfplan
```

If the state, plan, commit, resource list or environment changes after review, discard the plan and obtain fresh approval.

## 4. Verify teardown

Run the authorized post-destroy inventory diff from Section 2. Reconcile every new resource ID. The required final evidence is:
- The cleanroom stack has no remaining approved ephemeral instances, volumes, snapshots, endpoints, ENIs, network resources, workflow resources or temporary logs.
- The auditor queried all required resource classes and reports no pagination gaps or API errors.
- Every remaining item is either present in the pre-drill baseline or explicitly approved as a retained exception.
- The evidence vault and Terraform state remain intact and their continuing storage cost is accounted for.

## 5. Optional validator AMI deregistration

AMI deregistration and backing-snapshot deletion are a **separate destructive action**. Do not infer approval from approval to destroy the cleanroom. First verify the exact AMI owner, image ID, launch permissions, dependent launch templates/instances and every associated snapshot. Preserve any AMI needed for a subsequent drill.

Only after a separate written owner approval for the exact AMI and snapshot IDs may the operator use the approved EC2 deregistration procedure. Do not use `--delete-associated-snapshots` unless the owner explicitly approves deletion of those exact backing snapshots and dependencies have been checked.

## 6. Orphan-reaper boundary

The 6-hour EventBridge-triggered orphan reaper is a safety net, not an immediate teardown mechanism and not a substitute for the owner-approved destroy plan. It must continue to require both an expired durable lease and conclusive terminal Step Functions execution status. Any ambiguity, missing data, API error or incomplete pagination must fail closed.

**Current disposition:** do not run this runbook. The ₹0 additional AWS spend restriction and NOT AUTHORIZED Phase 5–7 decisions remain in force.
