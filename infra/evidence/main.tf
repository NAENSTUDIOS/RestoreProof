# RestoreProof — Isolated Long-Lived Evidence State (v6.2-Hardening-RC3)
# Separate Terraform state from ephemeral cleanroom so `terraform destroy` on cleanroom
# never touches Object Lock GOVERNANCE versions.
# v6.2-Hardening-RC3: Separates `break_glass_evidence_admin_arns` (exempt from delete/retention
# deny) from `lifecycle_management_principal_arns` (exempt ONLY from lifecycle mutation deny)
# and orders `aws_s3_bucket_policy` after `aws_s3_bucket_lifecycle_configuration` to prevent
# Terraform lockout while keeping full WORM delete/retention protections intact.

terraform {
  required_version = ">= 1.10.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }
  # Remote S3 state with native lockfile; supply bucket/key/region/encrypt/use_lockfile via -backend-config
  backend "s3" {}
}

provider "aws" {
  region = var.aws_region
  default_tags {
    tags = {
      Project     = "RestoreProof"
      ManagedBy   = "Terraform"
      StateLayer  = "evidence-long-lived"
      Environment = var.environment
    }
  }
}

variable "aws_region" {
  type    = string
  default = "ap-south-1"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "evidence_bucket_name" {
  type        = string
  description = "Globally unique S3 bucket name for WORM RestoreProof evidence bundles"
}

variable "governance_retention_days" {
  type        = number
  default     = 7
  description = "Default GOVERNANCE retention in days (7d in dev to keep residual storage minimal; raise to 30d+ in prod)"
}

variable "evidence_writer_mode" {
  type        = string
  default     = "vpce_locked"
  description = "Mandatory evidence-writer policy gate: 'vpce_locked' (default, requires validator_role_arn + cleanroom_s3_vpce_id) or 'bootstrap_deny_writes' (initial bucket creation before cleanroom exists; explicitly denies all validator writes)."
  validation {
    condition     = contains(["vpce_locked", "bootstrap_deny_writes"], var.evidence_writer_mode)
    error_message = "evidence_writer_mode must be 'vpce_locked' or 'bootstrap_deny_writes'."
  }
}

variable "validator_role_arn" {
  type        = string
  default     = ""
  description = "Validator IAM role ARN to scope aws:SourceVpce write enforcement via aws:PrincipalArn (required in vpce_locked mode)"
}

variable "cleanroom_s3_vpce_id" {
  type        = string
  default     = ""
  description = "Cleanroom S3 Gateway Endpoint ID (vpce-...) restricting validator writes (required in vpce_locked mode)"
}

variable "break_glass_evidence_admin_arns" {
  type        = list(string)
  default     = []
  description = "Optional break-glass evidence admin ARNs exempt from the GOVERNANCE bypass and delete-marker deny statement (NEVER include ordinary Terraform or workflow roles)"
}

variable "lifecycle_management_principal_arns" {
  type        = list(string)
  default     = []
  description = "Optional Terraform/deployment principal ARNs exempt ONLY from DenyUnauthorizedLifecycleMutation (retains full delete/delete-version/retention-bypass deny)"
}

resource "aws_s3_bucket" "evidence" {
  #checkov:skip=CKV_AWS_144:Cross-region replication duplicates Object Lock evidence and creates ongoing replication/storage charges; the zero-spend dev design keeps the evidence vault in ap-south-1 with versioning and GOVERNANCE retention.
  #checkov:skip=CKV2_AWS_62:S3 event notifications require an additional destination/consumer and are not used by the evidence writer or verifier state machine.
  #checkov:skip=CKV_AWS_18:Access logging requires a separate destination and additional retained writes; the evidence objects themselves are versioned and Object Lock protected.
  #checkov:skip=CKV_AWS_145:SSE-S3 (AES256) is deliberately used to encrypt evidence at rest without customer-managed KMS key or request charges.
  bucket              = var.evidence_bucket_name
  object_lock_enabled = true
  force_destroy       = false
}

resource "aws_s3_bucket_ownership_controls" "evidence" {
  bucket = aws_s3_bucket.evidence.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_versioning" "evidence" {
  bucket = aws_s3_bucket.evidence.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_object_lock_configuration" "evidence" {
  bucket     = aws_s3_bucket.evidence.id
  depends_on = [aws_s3_bucket_versioning.evidence]
  rule {
    default_retention {
      mode = "GOVERNANCE"
      days = var.governance_retention_days
    }
  }
}

# AWS-managed AES256 (SSE-S3) — zero KMS CMK fee in dev
resource "aws_s3_bucket_server_side_encryption_configuration" "evidence" {
  bucket = aws_s3_bucket.evidence.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "evidence" {
  bucket                  = aws_s3_bucket.evidence.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Lifecycle rule strictly aborts incomplete multipart uploads only.
# IMPORTANT: No expiration rule is configured on runs/* or evidence/* so S3 Lifecycle
# can never place Delete Markers over Object Lock retained evidence versions.
resource "aws_s3_bucket_lifecycle_configuration" "evidence" {
  bucket = aws_s3_bucket.evidence.id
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

# Mandatory S3 bucket policy:
# - Enforce TLS
# - Deny s3:DeleteObject (delete-marker hiding), s3:DeleteObjectVersion, s3:BypassGovernanceRetention,
#   s3:PutObjectRetention, and s3:PutObjectLegalHold for all principals except break_glass_evidence_admin_arns
# - Deny s3:PutLifecycleConfiguration on the evidence bucket for all principals except
#   lifecycle_management_principal_arns (separated from break-glass delete exemptions, RC2-05)
# - Explicitly deny validator role from publishing final evidence manifests under /runs/*
# - Restrict validator writes on /ssm-logs/* strictly to the approved cleanroom S3 VPCE ('vpce_locked')
#   or deny all validator writes during bootstrap ('bootstrap_deny_writes')
data "aws_iam_policy_document" "evidence_bucket_policy" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]
    resources = [
      aws_s3_bucket.evidence.arn,
      "${aws_s3_bucket.evidence.arn}/*"
    ]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  statement {
    sid    = "DenyGovernanceBypassDeleteMarkersAndRetentionTampering"
    effect = "Deny"
    actions = [
      "s3:DeleteObject",
      "s3:DeleteObjectVersion",
      "s3:BypassGovernanceRetention",
      "s3:PutObjectRetention",
      "s3:PutObjectLegalHold"
    ]
    resources = ["${aws_s3_bucket.evidence.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    dynamic "condition" {
      for_each = length(var.break_glass_evidence_admin_arns) > 0 ? [1] : []
      content {
        test     = "ArnNotEquals"
        variable = "aws:PrincipalArn"
        values   = var.break_glass_evidence_admin_arns
      }
    }
  }

  statement {
    sid       = "DenyUnauthorizedLifecycleMutation"
    effect    = "Deny"
    actions   = ["s3:PutLifecycleConfiguration"]
    resources = [aws_s3_bucket.evidence.arn]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    dynamic "condition" {
      for_each = length(var.lifecycle_management_principal_arns) > 0 ? [1] : []
      content {
        test     = "ArnNotEquals"
        variable = "aws:PrincipalArn"
        values   = var.lifecycle_management_principal_arns
      }
    }
  }

  statement {
    sid     = "DenyValidatorFinalManifestPublication"
    effect  = "Deny"
    actions = ["s3:PutObject"]
    resources = [
      "${aws_s3_bucket.evidence.arn}/runs/*"
    ]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "ArnLike"
      variable = "aws:PrincipalArn"
      values   = ["arn:aws:iam::*:role/restoreproof-validator-*"]
    }
  }

  dynamic "statement" {
    for_each = var.evidence_writer_mode == "bootstrap_deny_writes" ? [1] : []
    content {
      sid     = "DenyValidatorWritesDuringBootstrap"
      effect  = "Deny"
      actions = ["s3:PutObject"]
      resources = [
        "${aws_s3_bucket.evidence.arn}/runs/*",
        "${aws_s3_bucket.evidence.arn}/ssm-logs/*"
      ]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
      condition {
        test     = "ArnLike"
        variable = "aws:PrincipalArn"
        values   = ["arn:aws:iam::*:role/restoreproof-validator-*"]
      }
    }
  }

  dynamic "statement" {
    for_each = var.evidence_writer_mode == "vpce_locked" ? [1] : []
    content {
      sid     = "DenyValidatorWritesOutsideApprovedVpce"
      effect  = "Deny"
      actions = ["s3:PutObject"]
      resources = [
        "${aws_s3_bucket.evidence.arn}/runs/*",
        "${aws_s3_bucket.evidence.arn}/ssm-logs/*"
      ]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
      condition {
        test     = "ArnEquals"
        variable = "aws:PrincipalArn"
        values   = [var.validator_role_arn]
      }
      condition {
        test     = "StringNotEquals"
        variable = "aws:SourceVpce"
        values   = [var.cleanroom_s3_vpce_id]
      }
    }
  }
}

resource "aws_s3_bucket_policy" "evidence" {
  lifecycle {
    precondition {
      condition = var.evidence_writer_mode == "bootstrap_deny_writes" || (
        length(trimspace(var.validator_role_arn)) > 0 &&
        startswith(var.validator_role_arn, "arn:aws:iam::") &&
        startswith(var.cleanroom_s3_vpce_id, "vpce-")
      )
      error_message = "evidence_writer_mode='vpce_locked' requires valid validator_role_arn (arn:aws:iam::...) and cleanroom_s3_vpce_id (vpce-...)."
    }
  }
  bucket = aws_s3_bucket.evidence.id
  policy = data.aws_iam_policy_document.evidence_bucket_policy.json
  depends_on = [
    aws_s3_bucket_public_access_block.evidence,
    aws_s3_bucket_lifecycle_configuration.evidence
  ]
}

output "evidence_bucket_name" {
  value = aws_s3_bucket.evidence.bucket
}

output "evidence_bucket_arn" {
  value = aws_s3_bucket.evidence.arn
}
