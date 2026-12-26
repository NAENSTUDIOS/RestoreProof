# RestoreProof One-Time Bootstrap: S3 Remote State Bucket + Split GitHub OIDC Roles (Plan vs Apply)
# Run ONCE locally before enabling GitHub Actions ephemeral-ops.yml (zero hardcoded secrets).
# v6.2-Hardening-RC1: Account-pinned global IAM/Budgets, mandatory IAM permissions boundary,
# explicit deny on boundary removal, iam:PassedToService restriction, and non-wildcard OIDC sub.

terraform {
  required_version = ">= 1.10.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }
}

provider "aws" {
  region = var.aws_region
  default_tags {
    tags = {
      Project     = "RestoreProof"
      OwnerLayer  = "RestoreProofBootstrap"
      ManagedBy   = "Terraform"
      Environment = "bootstrap"
    }
  }
}

data "aws_caller_identity" "current" {}

variable "aws_region" {
  type    = string
  default = "ap-south-1"
}

variable "github_repo" {
  type        = string
  description = "GitHub repository in 'owner/repo' format (metadata reference; exact OIDC sub claims are passed explicitly below)"
}

variable "github_oidc_sub_plan" {
  type        = string
  description = "Exact verified GitHub Actions OIDC 'sub' claim for the aws-ephemeral-plan environment (e.g., repo:OWNER@ID/REPO@ID:environment:aws-ephemeral-plan)"
  validation {
    condition     = length(trimspace(var.github_oidc_sub_plan)) > 0 && !strcontains(var.github_oidc_sub_plan, "*") && !strcontains(var.github_oidc_sub_plan, "?") && startswith(var.github_oidc_sub_plan, "repo:")
    error_message = "github_oidc_sub_plan must be an exact non-wildcard GitHub OIDC 'sub' claim starting with 'repo:'."
  }
}

variable "github_oidc_sub_apply" {
  type        = string
  description = "Exact verified GitHub Actions OIDC 'sub' claim for the aws-ephemeral-drill environment (e.g., repo:OWNER@ID/REPO@ID:environment:aws-ephemeral-drill)"
  validation {
    condition     = length(trimspace(var.github_oidc_sub_apply)) > 0 && !strcontains(var.github_oidc_sub_apply, "*") && !strcontains(var.github_oidc_sub_apply, "?") && startswith(var.github_oidc_sub_apply, "repo:")
    error_message = "github_oidc_sub_apply must be an exact non-wildcard GitHub OIDC 'sub' claim starting with 'repo:'."
  }
}

variable "tf_state_bucket_name" {
  type        = string
  description = "Globally unique S3 bucket name for Terraform remote state + native S3 lockfiles"
}

# --- 1. Encrypted, Versioned S3 Bucket for Terraform Remote State ---
resource "aws_s3_bucket" "tf_state" {
  #checkov:skip=CKV_AWS_144:Cross-region replication duplicates Terraform state and creates ongoing replication/storage charges; this dev state bucket remains versioned in ap-south-1 and is protected by access controls.
  #checkov:skip=CKV2_AWS_62:S3 event notifications require an additional destination/consumer and are not part of the state-locking architecture; native S3 lockfiles and version history are used.
  #checkov:skip=CKV_AWS_18:Server access logging requires a destination bucket and additional retained writes; access is constrained by public-access block and IAM, while this dev stack preserves zero recurring storage overhead.
  #checkov:skip=CKV_AWS_145:SSE-S3 (AES256) is selected deliberately to encrypt state without introducing a customer-managed KMS key or KMS request charges.
  bucket = var.tf_state_bucket_name
}

resource "aws_s3_bucket_public_access_block" "tf_state" {
  bucket                  = aws_s3_bucket.tf_state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "tf_state" {
  bucket = aws_s3_bucket.tf_state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "tf_state" {
  bucket = aws_s3_bucket.tf_state.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Abort incomplete multipart state uploads only; preserve all prior state object versions for rollback.
resource "aws_s3_bucket_lifecycle_configuration" "tf_state" {
  bucket = aws_s3_bucket.tf_state.id
  rule {
    id     = "abort-incomplete-multipart-uploads"
    status = "Enabled"
    filter {
      prefix = ""
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

# --- 2. GitHub Actions OIDC Identity Provider ---
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
  thumbprint_list = [
    "6938fd4d98bab03faadb97b34396831e3780aea1",
    "1c58a3a8518e8759bf075b76b750d4f2df264fcd"
  ]
}

# --- 2b. Mandatory Permissions Boundary for All Terraform-Created RestoreProof Workload Roles ---
resource "aws_iam_policy" "restoreproof_permissions_boundary" {
  name        = "restoreproof-workload-permissions-boundary"
  description = "Mandatory permissions boundary preventing privilege escalation by any RestoreProof workload role created via Terraform OIDC."
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowScopedRegionalWorkloadServices"
        Effect = "Allow"
        Action = [
          "ec2:*",
          "s3:GetObject",
          "s3:GetObjectVersion",
          "s3:PutObject",
          "s3:PutObjectRetention",
          "s3:AbortMultipartUpload",
          "s3:ListBucket",
          "s3:ListBucketVersions",
          "s3:GetEncryptionConfiguration",
          "s3:HeadBucket",
          "ssm:SendCommand",
          "ssm:GetCommandInvocation",
          "ssm:DescribeInstanceInformation",
          "ssm:UpdateInstanceInformation",
          "ssm:GetDocument",
          "ssm:ListInstanceAssociations",
          "ssm:UpdateInstanceAssociationStatus",
          "ssmmessages:CreateControlChannel",
          "ssmmessages:CreateDataChannel",
          "ssmmessages:OpenControlChannel",
          "ssmmessages:OpenDataChannel",
          "states:StartExecution",
          "states:DescribeExecution",
          "states:ListExecutions",
          "lambda:InvokeFunction",
          "logs:CreateLogStream",
          "logs:PutLogEvents",
          "cloudwatch:PutMetricData"
        ]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:RequestedRegion" = var.aws_region
          }
        }
      },
      {
        Sid    = "DenyPrivilegeEscalationAndEvidenceDestruction"
        Effect = "Deny"
        Action = [
          "iam:CreateUser",
          "iam:CreateAccessKey",
          "iam:CreateRole",
          "iam:AttachRolePolicy",
          "iam:PutRolePolicy",
          "iam:CreatePolicyVersion",
          "iam:DeleteRolePermissionsBoundary",
          "iam:UpdateAssumeRolePolicy",
          "organizations:*",
          "account:*",
          "s3:DeleteObject",
          "s3:DeleteObjectVersion",
          "s3:BypassGovernanceRetention"
        ]
        Resource = "*"
      }
    ]
  })
}

# --- 3. Read-Only Plan Role (Locked to Exact Verified Plan OIDC Subject) ---
data "aws_iam_policy_document" "plan_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [var.github_oidc_sub_plan]
    }
  }
}

resource "aws_iam_role" "terraform_plan" {
  name               = "RestoreProofTerraformPlanRole"
  assume_role_policy = data.aws_iam_policy_document.plan_trust.json
}

resource "aws_iam_role_policy_attachment" "plan_readonly" {
  role       = aws_iam_role.terraform_plan.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

resource "aws_iam_role_policy" "plan_state_lock" {
  name = "RestoreProofPlanStateLock"
  role = aws_iam_role.terraform_plan.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = [aws_s3_bucket.tf_state.arn, "${aws_s3_bucket.tf_state.arn}/*"]
      }
    ]
  })
}

# --- 4. Gated Apply/Destroy Role (Locked to Exact Verified Drill OIDC Subject) ---
data "aws_iam_policy_document" "apply_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [var.github_oidc_sub_apply]
    }
  }
}

resource "aws_iam_role" "terraform_apply" {
  name               = "RestoreProofTerraformApplyRole"
  assume_role_policy = data.aws_iam_policy_document.apply_trust.json
}

resource "aws_iam_role_policy" "apply_scoped" {
  name = "RestoreProofApplyScopedPolicy"
  role = aws_iam_role.terraform_apply.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "RemoteState"
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = [aws_s3_bucket.tf_state.arn, "${aws_s3_bucket.tf_state.arn}/*"]
      },
      {
        Sid    = "RestoreProofRegionalInfrastructure"
        Effect = "Allow"
        Action = [
          "ec2:*",
          "s3:*",
          "lambda:*",
          "states:*",
          "events:*",
          "logs:*",
          "cloudwatch:*",
          "ssm:*"
        ]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:RequestedRegion" = var.aws_region
          }
        }
      },
      {
        Sid    = "RestoreProofCreateRoleWithMandatoryBoundary"
        Effect = "Allow"
        Action = [
          "iam:CreateRole",
          "iam:PutRolePermissionsBoundary"
        ]
        Resource = [
          "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/restoreproof-*"
        ]
        Condition = {
          StringEquals = {
            "iam:PermissionsBoundary" = aws_iam_policy.restoreproof_permissions_boundary.arn
          }
        }
      },
      {
        Sid    = "RestoreProofScopedGlobalIAM"
        Effect = "Allow"
        Action = [
          "iam:DeleteRole",
          "iam:GetRole",
          "iam:UpdateAssumeRolePolicy",
          "iam:TagRole",
          "iam:UntagRole",
          "iam:ListRoleTags",
          "iam:PutRolePolicy",
          "iam:GetRolePolicy",
          "iam:DeleteRolePolicy",
          "iam:ListRolePolicies",
          "iam:AttachRolePolicy",
          "iam:DetachRolePolicy",
          "iam:ListAttachedRolePolicies",
          "iam:CreateInstanceProfile",
          "iam:DeleteInstanceProfile",
          "iam:GetInstanceProfile",
          "iam:AddRoleToInstanceProfile",
          "iam:RemoveRoleFromInstanceProfile",
          "iam:ListInstanceProfilesForRole",
          "iam:TagInstanceProfile",
          "iam:UntagInstanceProfile"
        ]
        Resource = [
          "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/restoreproof-*",
          "arn:aws:iam::${data.aws_caller_identity.current.account_id}:instance-profile/restoreproof-*"
        ]
      },
      {
        Sid      = "RestoreProofScopedPassRole"
        Effect   = "Allow"
        Action   = ["iam:PassRole"]
        Resource = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/restoreproof-*"]
        Condition = {
          StringEquals = {
            "iam:PassedToService" = [
              "ec2.amazonaws.com",
              "lambda.amazonaws.com",
              "states.amazonaws.com",
              "events.amazonaws.com"
            ]
          }
        }
      },
      {
        Sid    = "DenyPermissionsBoundaryRemovalOrTampering"
        Effect = "Deny"
        Action = [
          "iam:DeleteRolePermissionsBoundary",
          "iam:DeletePolicy",
          "iam:CreatePolicyVersion",
          "iam:SetDefaultPolicyVersion"
        ]
        Resource = [
          "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/restoreproof-*",
          aws_iam_policy.restoreproof_permissions_boundary.arn
        ]
      },
      {
        Sid    = "RestoreProofScopedGlobalBudgets"
        Effect = "Allow"
        Action = [
          "budgets:ViewBudget",
          "budgets:ModifyBudget",
          "budgets:CreateBudget",
          "budgets:DeleteBudget",
          "budgets:DescribeBudget",
          "budgets:DescribeBudgets",
          "budgets:ListTagsForResource",
          "budgets:TagResource",
          "budgets:UntagResource"
        ]
        Resource = [
          "arn:aws:budgets::${data.aws_caller_identity.current.account_id}:budget/restoreproof-*"
        ]
      }
    ]
  })
}

output "tf_state_bucket" {
  value = aws_s3_bucket.tf_state.bucket
}

output "aws_terraform_plan_role_arn" {
  value = aws_iam_role.terraform_plan.arn
}

output "aws_terraform_apply_role_arn" {
  value = aws_iam_role.terraform_apply.arn
}

output "restoreproof_permissions_boundary_arn" {
  value = aws_iam_policy.restoreproof_permissions_boundary.arn
}
