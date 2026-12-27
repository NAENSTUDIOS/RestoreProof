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
      "Resource": "*",
      "Condition": {
        "StringEquals": {
          "ec2:Region": "ap-south-1"
        }
      }
    }
  ]
}
```

### Follow-on local Packer static-validation procedure (after AMI ID is verified; zero AWS, no build)

```powershell
$env:PACKER_PLUGIN_PATH = (Join-Path (Get-Location).Path ".tools/packer-plugins")
$pk = ".\.tools\bin\packer-1.16.3\packer.exe"
$amiId = "<VERIFIED_AP_SOUTH_1_AL2023_ARM64_AMI_ID>"
& $pk fmt -check packer/validator-ami.pkr.hcl
& $pk validate `
  -var="source_ami_id=$amiId" `
  -var="source_ami_owner=137112412989" `
  -var="aws_cli_version=2.44.5" `
  -var="aws_cli_zip_sha256=6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b" `
  -var="postgres_image=postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85" `
  -var="git_commit=$(git rev-parse HEAD)" `
  packer/validator-ami.pkr.hcl
```

### Administrator Troubleshooting Checklist (do NOT bypass explicit denies)

Before retrying, verify:
1. The policy above is attached to the **exact same principal** that succeeded in `aws sts get-caller-identity`.
2. Check whether it is attached directly or via an IAM group/role.
3. Verify the principal's **permissions boundary** permits both actions.
4. Check for any **AWS Organizations Service Control Policy (SCP)** denying `ssm:GetParameter` or `ec2:DescribeImages` in `ap-south-1`.
5. Check for any **explicit `Deny`** statement in identity, group, role, or boundary policies.
6. If using an assumed role, verify no **session policy** strips either permission.
7. Confirm the SSM resource ARN matches `arn:aws:ssm:ap-south-1::parameter/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64` **character-for-character** (note the empty account field `::` for public parameters).
8. Confirm the `ec2:Region` condition equals `ap-south-1`.

### Latest CI baseline

- Commit `69613f9e857cd41ff71ca40c320a13d118b74084`: GitHub Actions [Run #223](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52096440351) (`52096440351`) — **SUCCESS**.
- Prior commit `ce336489d10d9fe4b65bac2e7c0a56ffeaba3405`: GitHub Actions [Run #221](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52091887055) (`52091887055`) — **SUCCESS**.

### Recommended solution

Attach the minimal `ap-south-1`-scoped policy above to the intended Phase 2 reader principal (or confirm the intended read-only profile), then re-run the already-authorized Phase 2 read-only commands.

### Resume prompt

`I have granted ssm:GetParameter (on the AL2023 ARM64 public parameter) and ec2:DescribeImages to the active AWS principal. Re-run the authorized Phase 2 read-only ap-south-1 lookup and static Packer validation (no build, no spend, redact account IDs).`

### Work that can continue

Phase 1 is **CLOSED (5/5)**. Local offline engineering, documentation, and Phase 3 review-pack preparation remain unaffected.
