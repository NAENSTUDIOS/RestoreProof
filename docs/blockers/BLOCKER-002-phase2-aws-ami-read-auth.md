# BLOCKER REPORT

**Blocker ID:** BLOCKER-002  
**Phase:** 2 — Regional AWS AMI identity verification  
**Component:** Active AWS IAM caller permissions for read-only `ap-south-1` SSM parameter lookup  
**Severity:** Medium (blocks Phase 2 exit)  
**Status:** OPEN — IAM permission denied (`AccessDeniedException`)  
**Affected functionality:** SSM resolution of `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64` in `ap-south-1`  

### Actual problem

The owner explicitly authorized the three read-only Phase 2 commands in `ap-south-1`. Command 1 (`aws sts get-caller-identity`) succeeded, but command 2 (`aws ssm get-parameter`) failed with `AccessDeniedException` because the active IAM user has no identity-based policy allowing `ssm:GetParameter` on that public parameter. Command 3 (`ec2:DescribeImages`) was not executed because no AMI ID could be resolved through the authorized SSM step.

### Reproduction

```powershell
aws sts get-caller-identity --output json
aws ssm get-parameter --region ap-south-1 --name "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64" --query "Parameter.Value" --output text
```

### Error output (redacted)

```text
STS_OK=true AccountDigits=12 PrincipalType=iam-user (<REDACTED>)
SSM_EXIT=254
An error occurred (AccessDeniedException) when calling the GetParameter operation:
User: arn:aws:iam::<REDACTED_ACCOUNT>:user/<REDACTED_USER> is not authorized to perform:
ssm:GetParameter on resource:
arn:aws:ssm:ap-south-1::parameter/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64
because no identity-based policy allows the ssm:GetParameter action
```

### Root cause

The currently configured AWS CLI principal lacks least-privilege read permissions for `ssm:GetParameter` on the official AL2023 ARM64 public parameter (and may also lack `ec2:DescribeImages`).

### Work already attempted

- Executed authorized `aws sts get-caller-identity` (succeeded; identity redacted).
- Executed authorized `aws ssm get-parameter` in `ap-south-1` (failed with exit `254`, `AccessDeniedException`).
- Did **not** bypass SSM via alternate `ec2:DescribeImages` filter calls, alternate profiles, or credential inspection.
- Did **not** guess an AMI ID or run `packer build`.
- Zero AWS resources created or modified; **₹0** spent.

### Required owner action

Attach a minimal read-only IAM policy (or switch to an authorized read-only role/profile) granting ONLY:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ResolveAL2023Arm64PublicParam",
      "Effect": "Allow",
      "Action": "ssm:GetParameter",
      "Resource": "arn:aws:ssm:ap-south-1::parameter/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
    },
    {
      "Sid": "VerifyOfficialAmiMetadata",
      "Effect": "Allow",
      "Action": "ec2:DescribeImages",
      "Resource": "*"
    }
  ]
}
```

### Recommended solution

Attach the minimal policy above to the intended Phase 2 reader principal (or confirm the intended read-only profile), then re-run the already-authorized Phase 2 read-only commands.

### Resume prompt

`I have granted ssm:GetParameter (on the AL2023 ARM64 public parameter) and ec2:DescribeImages to the active AWS principal. Re-run the authorized Phase 2 read-only ap-south-1 lookup and static Packer validation (no build, no spend, redact account IDs).`

### Work that can continue

Phase 1 is **CLOSED (5/5)**. Local offline engineering, documentation, and Phase 3 review-pack preparation remain unaffected.
