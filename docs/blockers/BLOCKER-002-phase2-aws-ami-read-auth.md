# BLOCKER REPORT

**Blocker ID:** BLOCKER-002  
**Phase:** 2 — Regional AWS AMI identity verification  
**Component:** `packer/validator-ami.pkr.hcl` (`source_ami_id` real `ap-south-1` pin)  
**Severity:** Medium (blocks Phase 2 exit)  
**Status:** OPEN — awaiting explicit owner authorization  
**Affected functionality:** Read-only AWS STS/SSM/EC2 metadata lookup in `ap-south-1`  

### Actual problem

Phase 2 requires resolving and verifying the official Amazon Linux 2023 ARM64 AMI ID in `ap-south-1` (owner `137112412989`). No AWS API call or credential lookup is currently authorized.

### Reproduction

Proposed read-only commands (NOT executed):
1. `aws sts get-caller-identity --output json`
2. `aws ssm get-parameter --region ap-south-1 --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64 --query Parameter.Value --output text`
3. `aws ec2 describe-images --region ap-south-1 --owners 137112412989 --image-ids <RESOLVED_AMI_ID> --output json`

### Error output

None (not executed — authorization gate).

### Root cause

Explicit owner authorization is required before any AWS API operation, even read-only.

### Work already attempted

- Prepared the exact commands, expected output schema, redaction procedure, and local follow-on `packer validate` command.
- Verified static Packer configuration (`1.16.3`, `amazon v1.3.3`) and AWS CLI `2.44.5` ARM64 ZIP SHA-256 locally using a synthetic placeholder AMI ID.

### Required owner action

Provide explicit written authorization to execute the three read-only `ap-south-1` STS/SSM/EC2 commands above (₹0 estimated cost, no resource creation or Packer build).

### Recommended solution

Authorize the exact three read-only commands above so the real AMI ID can be verified, redacted, and validated statically with Packer.

### Resume prompt

`I explicitly authorize Phase 2 read-only AWS commands in ap-south-1 ONLY: sts get-caller-identity, ssm get-parameter for /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64, and ec2 describe-images constrained to owner 137112412989. No resource creation, modification, Packer build, or spend is authorized.`

### Work that can continue

Local offline tests, documentation, and review-pack preparation.
