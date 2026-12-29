# BLOCKER REPORT

**Blocker ID:** BLOCKER-002  
**Phase:** 2 — Regional AWS AMI identity verification  
**Region:** `ap-south-1` (Mumbai)  
**Severity:** Medium (blocks Phase 2 exit)  
**Status:** OPEN — SSM `GetParameter` previously returned `AccessDeniedException`  
**Additional AWS spend:** ₹0; Phase 2 is limited to the already-approved read-only lookups.

## Actual problem

The owner authorized the Phase 2 read-only sequence. The prior run of `aws sts get-caller-identity` succeeded, but `aws ssm get-parameter` failed with `AccessDeniedException` because the active principal lacked `ssm:GetParameter` on the public AL2023 ARM64 parameter. The EC2 image metadata lookup was not attempted after the SSM failure.

No alternate profile, credentials inspection, AMI guess, Packer build or mutating AWS action is an acceptable workaround.

## Exact least-privilege administrator policy

A standalone, attachable policy document is provided at [`docs/phase2/phase2-read-only-iam-policy.json`](../phase2/phase2-read-only-iam-policy.json). It grants only:

- `ssm:GetParameter` on the exact regional public parameter ARN.
- `ec2:DescribeImages` with `Resource: "*"` (Describe APIs do not support resource-level permissions), conditioned on `ec2:Region = ap-south-1`.

Attach this policy to the **same intended read-only principal** that will run the lookup. Do not grant `ssm:*`, `ec2:*`, `iam:*`, resource creation, or mutation permissions. Do not bypass an SCP, permissions boundary, session policy or explicit Deny.

The SSM resource ARN is:

```text
arn:aws:ssm:ap-south-1::parameter/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64
```

## Prepared read-only verification helper

The repository now contains [`scripts/verify_phase2_ami.ps1`](../../scripts/verify_phase2_ami.ps1). It is opt-in and exits without AWS calls unless `-ExecuteReadOnlyLookups` is supplied. After the administrator confirms policy attachment and the owner confirms the prior read-only authorization is still active, run from the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify_phase2_ami.ps1 -ExecuteReadOnlyLookups
```

The helper invokes only:
1. `sts:GetCallerIdentity` (it does not record the account ID or caller ARN).
2. `ssm:GetParameter` for the pinned AL2023 ARM64 public parameter in Mumbai.
3. `ec2:DescribeImages` for the returned image ID, constrained to official owner `137112412989` and the same region.

It fails closed unless the response contains exactly one image and its ID, owner, public status, ARM64 architecture, available state, machine image type, HVM virtualization, EBS root device and AL2023 ARM64 name all validate. It writes a redacted local JSON report under `artifacts/phase-2-ami/`. It does not run Packer, build an AMI, deploy, create snapshots or restore volumes.

**Helper CI status:** Run #279 passed its Windows PowerShell 5.1 parser and the 182-test Phase 2 helper/policy contract suite on branch head `f6adbb8d5568814dbf23c53581e94ca24791a007`. The final master/build/reviewer-document synchronization after that commit requires its own exact-head CI. The helper has **not** been executed against AWS, the IAM policy has **not** been attached, and Phase 2 remains blocked pending administrator/owner action.

## Prior reproduction (redacted)

```text
STS_OK=true AccountDigits=12 PrincipalType=iam-user (<REDACTED>)
SSM_EXIT=254
AccessDeniedException: no identity-based policy allows ssm:GetParameter
Resource: arn:aws:ssm:ap-south-1::<REDACTED>
```

## Administrator checklist

1. Confirm the exact principal from the owner's existing `aws sts get-caller-identity` result; do not ask for credentials.
2. Attach the standalone policy to that principal or its intended role/group.
3. Verify any permissions boundary permits both actions.
4. Check for SCPs or explicit Denies affecting SSM or EC2 in `ap-south-1`.
5. Check for session policies if the caller is an assumed role.
6. Confirm the SSM ARN matches character-for-character, including the empty account field `::`.
7. Confirm `ec2:Region` is exactly `ap-south-1`.

## After Phase 2 succeeds

1. Preserve the helper's redacted report and exact output.
2. Pin the verified AMI ID and owner `137112412989` in the Packer validation input.
3. Run only static `packer fmt -check` and `packer validate` using the verified AMI ID. Do not run `packer build`.
4. Re-run exact-head CI after any commit change.

## Current boundaries

- No IAM policy has been attached by this review.
- No AWS read helper was executed by this review.
- No alternate profile, credential inspection, or API fallback was used.
- No AWS resource was created or modified; ₹0 spent.
- Phases 3–7 remain separate gates; Phase 2 success does not authorize deployment.

**Resume prompt:** `The administrator attached docs/phase2/phase2-read-only-iam-policy.json to the intended read-only principal. Confirm owner authorization remains active, then run scripts/verify_phase2_ami.ps1 -ExecuteReadOnlyLookups. Do not build, deploy, or mutate AWS resources.`
