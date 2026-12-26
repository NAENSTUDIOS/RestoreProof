# RestoreProof Teardown & Zero-Leftover Verification Runbook

Always execute this runbook immediately after any live AWS drill session so ephemeral resources never accumulate idle hourly charges.

## 1. Ephemeral Cleanroom Teardown

Destroy **only** the ephemeral cleanroom stack (`infra/cleanroom/`). Leave `infra/evidence/` intact if you want to retain your immutable S3 Object Lock evidence manifests (`< ₹0.05/month` for a few MB of JSON/logs).

```bash
cd infra/cleanroom
terraform destroy -auto-approve
```

## 2. Optional: Deregister Packer Validator AMI + Backing Snapshot

If you do not plan to run another drill this month, remove the Validator AMI and its backing EBS snapshot in a single atomic API call (eliminating the `~₹43.82/month` snapshot storage cost):

```bash
aws ec2 deregister-image \
  --region ap-south-1 \
  --image-id <ami-id> \
  --delete-associated-snapshots
```

## 3. Direct-API Teardown Audit (Required)

Do **not** rely solely on AWS Resource Explorer for immediate teardown confirmation—initial indexing and cross-region aggregation can lag up to 36 hours. Run `scripts/teardown_audit.py` directly against live EC2, VPC, EBS, and SSM APIs:

```bash
python3 scripts/teardown_audit.py --region ap-south-1 --project RestoreProof
```

Expected exit code: **`0`** (`CLEAN: zero active billable RestoreProof cleanroom resources found`).

If exit code is **`2`**, inspect the JSON report printed to stdout and terminate/delete every listed resource ID:
- Running/stopped EC2 instances tagged `Project=RestoreProof`
- Unattached EBS volumes tagged `Project=RestoreProof`
- Temporary drill EBS snapshots (`Ephemeral=true`)
- Active `ssm` / `ssmmessages` VPC Interface Endpoints
- Unassociated Elastic IPs or leftover NAT Gateways

## 4. Safety Net: Orphan Reaper Lambda

While `infra/cleanroom/` is deployed, `lambdas/orphan_reaper.py` runs every 6 hours via EventBridge Scheduler to automatically terminate tagged ephemeral instances, unattached volumes, and temporary snapshots older than `max_age_minutes` (default `120` minutes). It never touches `infra/evidence/` or S3 Object Lock objects.
