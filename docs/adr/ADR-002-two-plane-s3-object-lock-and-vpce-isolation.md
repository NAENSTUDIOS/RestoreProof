# ADR-002: Two-Plane Terraform State Isolation, S3 Object Lock & VPCE PrincipalArn Lock

- **Status:** Accepted
- **Date:** 2026-12-24

## Context
Drills must tear down all billable compute and VPC Interface Endpoints immediately after execution, yet historical recovery evidence must remain immutable and immune to accidental `terraform destroy` or compromised cleanroom credentials (MITRE ATT&CK T1490).

## Options Considered
1. **Single Terraform root module** with `prevent_destroy` on the S3 bucket.
2. **Two separate Terraform states** (`infra/evidence` long-lived + `infra/cleanroom` ephemeral) with S3 Object Lock (`GOVERNANCE` in dev with explicit retention-bypass Deny; `COMPLIANCE` in prod), `BucketOwnerEnforced`, and an S3 Gateway VPCE (`$0`) restricted by `aws:PrincipalArn`.

## Decision
Adopt **Option 2**. Separating state guarantees `terraform destroy` in `infra/cleanroom` can never touch the Evidence Vault. Using `Principal: "*"` with `ArnEquals` on `aws:PrincipalArn` avoids S3's IAM role-ID freeze bug when ephemeral roles are recreated across drills, while covering both `/runs/*` and `/ssm-logs/*`.

## Residual Risk & Revisit Triggers
- **Residual Risk:** `GOVERNANCE` mode permits bypass if an account administrator removes the explicit bucket Deny and passes `x-amz-bypass-governance-retention: true`.
- **Revisit Triggers:** Enable **`COMPLIANCE` mode** and deploy the Evidence Vault in a dedicated Security/Audit AWS account with AWS Organizations SCPs before production regulatory audits (ISO 27001 A.8.13 / SOC 2 A1.3).
