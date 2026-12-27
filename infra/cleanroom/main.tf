# RestoreProof — Ephemeral Cleanroom & Orchestration Stack (v1.1 Audited)
# Zero NAT Gateways, zero IGW in cleanroom, cpu_credits = "standard", 7-day log retention,
# dedicated least-privilege Reaper IAM role, tag-scoped EC2 mutations, and SSM S3 encryption read.

terraform {
  required_version = ">= 1.10.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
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
      StateLayer  = "cleanroom-ephemeral"
      Environment = var.environment
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_prefix_list" "s3" {
  name = "com.amazonaws.${var.aws_region}.s3"
}

# --- 1. private, internet-isolated cleanroom VPC (0 IGW, 0 NAT, 0 Route to Source VPC) ---
resource "aws_vpc" "cleanroom" {
  #checkov:skip=CKV2_AWS_11:VPC Flow Logs require an always-on delivery/storage path and create recurring spend; the cleanroom is ephemeral, isolated, and has no NAT/IGW. AWS control-plane audit evidence is retained separately.
  cidr_block           = "10.99.0.0/24"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "restoreproof-cleanroom-vpc" }
}

# Explicitly remove the AWS-created default allow-all security group rules.
resource "aws_default_security_group" "cleanroom" {
  vpc_id  = aws_vpc.cleanroom.id
  ingress = []
  egress  = []
  tags    = { Name = "restoreproof-cleanroom-default-deny" }
}

resource "aws_subnet" "cleanroom_private" {
  vpc_id                  = aws_vpc.cleanroom.id
  cidr_block              = "10.99.0.0/26"
  availability_zone       = var.availability_zone
  map_public_ip_on_launch = false
  tags                    = { Name = "restoreproof-cleanroom-private" }
}

resource "aws_route_table" "cleanroom_private" {
  vpc_id = aws_vpc.cleanroom.id
  tags   = { Name = "restoreproof-cleanroom-rt" }
}

resource "aws_route_table_association" "cleanroom_private" {
  subnet_id      = aws_subnet.cleanroom_private.id
  route_table_id = aws_route_table.cleanroom_private.id
}

# Allow-only Security Groups (no default allow-all egress)
resource "aws_security_group" "vpce" {
  name        = "restoreproof-vpce-sg"
  description = "Allows HTTPS 443 strictly from cleanroom validator SG"
  vpc_id      = aws_vpc.cleanroom.id
}

resource "aws_security_group" "validator" {
  name        = "restoreproof-validator-sg"
  description = "Private isolated validator: zero inbound, egress strictly to SSM endpoints and S3 prefix list"
  vpc_id      = aws_vpc.cleanroom.id
}

resource "aws_vpc_security_group_ingress_rule" "vpce_from_validator" {
  description                  = "Allow validator HTTPS ingress to the private SSM interface endpoints"
  security_group_id            = aws_security_group.vpce.id
  referenced_security_group_id = aws_security_group.validator.id
  from_port                    = 443
  to_port                      = 443
  ip_protocol                  = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "validator_to_vpce" {
  description                  = "Allow validator HTTPS egress only to approved private VPC interface endpoints"
  security_group_id            = aws_security_group.validator.id
  referenced_security_group_id = aws_security_group.vpce.id
  from_port                    = 443
  to_port                      = 443
  ip_protocol                  = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "validator_to_s3" {
  description       = "Allow validator HTTPS egress only to the regional S3 managed prefix list"
  security_group_id = aws_security_group.validator.id
  prefix_list_id    = data.aws_prefix_list.s3.id
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}

# RP-INFRA-02 & RP-INFRA-09: Free S3 Gateway Endpoint scoped strictly to evidence bucket + account,
# including s3:GetEncryptionConfiguration on bucket root required by SSM S3 log delivery on SSE-S3.
data "aws_iam_policy_document" "s3_vpce_policy" {
  statement {
    sid     = "AllowEvidencePrefixWrites"
    effect  = "Allow"
    actions = ["s3:PutObject", "s3:AbortMultipartUpload"]
    resources = [
      "${var.evidence_bucket_arn}/runs/*",
      "${var.evidence_bucket_arn}/ssm-logs/*"
    ]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }

  statement {
    sid       = "AllowEvidenceBucketEncryptionCheckForSSM"
    effect    = "Allow"
    actions   = ["s3:GetEncryptionConfiguration"]
    resources = [var.evidence_bucket_arn]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_vpc_endpoint" "s3_gateway" {
  vpc_id            = aws_vpc.cleanroom.id
  service_name      = "com.amazonaws.${var.aws_region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.cleanroom_private.id]
  policy            = data.aws_iam_policy_document.s3_vpce_policy.json
}

data "aws_iam_policy_document" "ssm_vpce_policy" {
  statement {
    sid       = "AllowValidatorSSMAccessOnly"
    effect    = "Allow"
    actions   = [
      "ssm:UpdateInstanceInformation",
      "ssm:GetDocument",
      "ssm:ListInstanceAssociations",
      "ssm:UpdateInstanceAssociationStatus",
      "ssmmessages:CreateControlChannel",
      "ssmmessages:CreateDataChannel",
      "ssmmessages:OpenControlChannel",
      "ssmmessages:OpenDataChannel",
    ]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["*"]
    }
    condition {
      test     = "ArnEquals"
      variable = "aws:PrincipalArn"
      values   = [aws_iam_role.validator.arn]
    }
  }
}

# Ephemeral SSM Interface Endpoints (ssm + ssmmessages ONLY; SSM Agent >= 3.3.40.0 needs no ec2messages)
resource "aws_vpc_endpoint" "ssm" {
  count               = var.enable_ssm_endpoints ? 1 : 0
  vpc_id              = aws_vpc.cleanroom.id
  service_name        = "com.amazonaws.${var.aws_region}.ssm"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = [aws_subnet.cleanroom_private.id]
  security_group_ids  = [aws_security_group.vpce.id]
  private_dns_enabled = true
  policy              = data.aws_iam_policy_document.ssm_vpce_policy.json
}

resource "aws_vpc_endpoint" "ssmmessages" {
  count               = var.enable_ssm_endpoints ? 1 : 0
  vpc_id              = aws_vpc.cleanroom.id
  service_name        = "com.amazonaws.${var.aws_region}.ssmmessages"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = [aws_subnet.cleanroom_private.id]
  security_group_ids  = [aws_security_group.vpce.id]
  private_dns_enabled = true
  policy              = data.aws_iam_policy_document.ssm_vpce_policy.json
}

# --- 2. Least-Privilege Validator IAM Role (RP-INFRA-02 & RP-INFRA-10) ---
data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "validator" {
  name               = "restoreproof-validator-role-${var.environment}"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

#checkov:skip=CKV_AWS_290:Two SSM Agent channel operations have no resource type or condition key in the AWS authorization reference; all other validator SSM operations are resource-scoped below.
#checkov:skip=CKV_AWS_355:CreateDataChannel and OpenControlChannel do not support resource-level permissions; only those required protocol actions retain Resource="*".
resource "aws_iam_role_policy" "validator_minimal" {
  name = "restoreproof-validator-minimal"
  role = aws_iam_role.validator.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # SSM Agent heartbeat, approved AWS-RunShellScript document, and instance association handshake.
        Sid    = "SSMAgentInstanceAndDocumentScoped"
        Effect = "Allow"
        Action = [
          "ssm:UpdateInstanceInformation",
          "ssm:GetDocument",
          "ssm:ListInstanceAssociations",
          "ssm:UpdateInstanceAssociationStatus"
        ]
        Resource = [
          "arn:aws:ec2:${var.aws_region}:${data.aws_caller_identity.current.account_id}:instance/*",
          "arn:aws:ssm:${var.aws_region}::document/AWS-RunShellScript",
          "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:association/*"
        ]
        Condition = {
          StringEquals = {
            "aws:RequestedRegion" = var.aws_region
          }
        }
      },
      {
        # CreateControlChannel is resource-less but supports ec2:SourceInstanceARN.
        Sid      = "SSMCreateControlChannelFromThisAccountInstances"
        Effect   = "Allow"
        Action   = ["ssmmessages:CreateControlChannel"]
        Resource = "*"
        Condition = {
          ArnLike = {
            "ec2:SourceInstanceARN" = "arn:aws:ec2:${var.aws_region}:${data.aws_caller_identity.current.account_id}:instance/*"
          }
        }
      },
      {
        # AWS service authorization reference defines no resource type/condition for these two channel operations.
        Sid      = "SSMMessageOperationsWithoutResourceSupport"
        Effect   = "Allow"
        Action   = ["ssmmessages:CreateDataChannel", "ssmmessages:OpenControlChannel"]
        Resource = "*"
      },
      {
        Sid      = "SSMOpenDataChannelToSessions"
        Effect   = "Allow"
        Action   = ["ssmmessages:OpenDataChannel"]
        Resource = "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:session/*"
      },
      {
        # Validator is strictly a routine diagnostic-log writer (ssm-logs/* only).
        # Final evidence manifest publication under runs/* is reserved exclusively for the Orchestrator Lambda.
        # Region ap-south-1 is passed explicitly to `aws s3 cp --region ap-south-1` (no s3:GetBucketLocation needed).
        Sid    = "ValidatorDiagnosticLogWriteOnly"
        Effect = "Allow"
        Action = ["s3:PutObject", "s3:AbortMultipartUpload"]
        Resource = [
          "${var.evidence_bucket_arn}/ssm-logs/*"
        ]
      },
      {
        Sid      = "EvidenceBucketEncryptionCheck"
        Effect   = "Allow"
        Action   = ["s3:GetEncryptionConfiguration"]
        Resource = var.evidence_bucket_arn
      }
    ]
  })
}

resource "aws_iam_instance_profile" "validator" {
  name = "restoreproof-validator-profile-${var.environment}"
  role = aws_iam_role.validator.name
}

# --- 3. Orchestrator & Dedicated Reaper IAM Roles + 7-Day Log Groups (RP-INFRA-01, RP-INFRA-07, RP-INFRA-14) ---
data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_cloudwatch_log_group" "orchestrator" {
  #checkov:skip=CKV_AWS_158:Customer-managed KMS keys create recurring charges; log groups use AWS-managed encryption at rest and contain no recovery payloads.
  #checkov:skip=CKV_AWS_338:Seven-day retention is a deliberate development cost guardrail; immutable run evidence is retained separately in the Object Lock evidence bucket.
  name              = "/aws/lambda/restoreproof-orchestrator-${var.environment}"
  retention_in_days = 7
}

resource "aws_cloudwatch_log_group" "reaper" {
  #checkov:skip=CKV_AWS_158:Customer-managed KMS keys create recurring charges; log groups use AWS-managed encryption at rest and contain no recovery payloads.
  #checkov:skip=CKV_AWS_338:Seven-day retention is a deliberate development cost guardrail; immutable run evidence is retained separately in the Object Lock evidence bucket.
  name              = "/aws/lambda/restoreproof-reaper-${var.environment}"
  retention_in_days = 7
}

resource "aws_cloudwatch_log_group" "sfn" {
  #checkov:skip=CKV_AWS_158:Customer-managed KMS keys create recurring charges; log groups use AWS-managed encryption at rest and contain no recovery payloads.
  #checkov:skip=CKV_AWS_338:Seven-day retention is a deliberate development cost guardrail; immutable run evidence is retained separately in the Object Lock evidence bucket.
  name              = "/aws/vendedlogs/states/restoreproof-drill-${var.environment}"
  retention_in_days = 7
}

resource "aws_iam_role" "orchestrator" {
  name               = "restoreproof-orchestrator-role-${var.environment}"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy" "orchestrator_policy" {
  name = "restoreproof-orchestrator-policy"
  role = aws_iam_role.orchestrator.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "Logs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.orchestrator.arn}:*"
      },
      {
        Sid    = "EC2ReadAndCreate"
        Effect = "Allow"
        Action = [
          "ec2:CreateSnapshots",
          "ec2:DescribeSnapshots",
          "ec2:CreateVolume",
          "ec2:DescribeVolumes",
          "ec2:RunInstances",
          "ec2:DescribeInstances",
          "ec2:DescribeInstanceStatus"
        ]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:RequestedRegion" = var.aws_region
          }
        }
      },
      {
        Sid      = "EC2TagOnCreateOnly"
        Effect   = "Allow"
        Action   = ["ec2:CreateTags"]
        Resource = "*"
        Condition = {
          StringEquals = {
            "ec2:CreateAction"    = ["RunInstances", "CreateVolume", "CreateSnapshots"]
            "aws:RequestedRegion" = var.aws_region
          }
        }
      },
      {
        Sid    = "EC2ScopedAttachAndCleanup"
        Effect = "Allow"
        Action = [
          "ec2:AttachVolume",
          "ec2:DetachVolume",
          "ec2:DeleteVolume",
          "ec2:DeleteSnapshot",
          "ec2:TerminateInstances"
        ]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:ResourceTag/Project"    = "RestoreProof"
            "aws:ResourceTag/OwnerLayer" = "RestoreProofWorkflow"
            "aws:RequestedRegion"        = var.aws_region
          }
        }
      },
      {
        Sid      = "PassValidatorProfileToEC2Only"
        Effect   = "Allow"
        Action   = "iam:PassRole"
        Resource = aws_iam_role.validator.arn
        Condition = {
          StringEquals = {
            "iam:PassedToService" = "ec2.amazonaws.com"
          }
        }
      },
      {
        Sid      = "SSMValidation"
        Effect   = "Allow"
        Action   = ["ssm:SendCommand", "ssm:GetCommandInvocation", "ssm:DescribeInstanceInformation"]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:RequestedRegion" = var.aws_region
          }
        }
      },
      {
        Sid    = "WriteManifestAndControlPlaneState"
        Effect = "Allow"
        Action = ["s3:PutObject"]
        Resource = [
          "${var.evidence_bucket_arn}/runs/*",
          "${var.evidence_bucket_arn}/ssm-logs/*",
          "${var.evidence_bucket_arn}/leases/*",
          "${var.evidence_bucket_arn}/journals/*"
        ]
      },
      {
        Sid    = "VerifyDiagnosticLogs"
        Effect = "Allow"
        Action = ["s3:GetObject"]
        Resource = [
          "${var.evidence_bucket_arn}/ssm-logs/*",
          "${var.evidence_bucket_arn}/leases/*",
          "${var.evidence_bucket_arn}/journals/*"
        ]
      },
      {
        Sid      = "VerifyPublishedEvidenceVersionsAndRetention"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:GetObjectVersion", "s3:GetObjectRetention"]
        Resource = ["${var.evidence_bucket_arn}/runs/*"]
      }
    ]
  })
}

# RP-INFRA-01: Dedicated least-privilege Reaper IAM role (no RunInstances, PassRole, SSM, or S3)
resource "aws_iam_role" "reaper" {
  name               = "restoreproof-reaper-role-${var.environment}"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy" "reaper_policy" {
  name = "restoreproof-reaper-policy"
  role = aws_iam_role.reaper.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReaperLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.reaper.arn}:*"
      },
      {
        Sid      = "ReaperDescribeOnly"
        Effect   = "Allow"
        Action   = ["ec2:DescribeInstances", "ec2:DescribeVolumes", "ec2:DescribeSnapshots"]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:RequestedRegion" = var.aws_region
          }
        }
      },
      {
        Sid    = "ReaperScopedDestroyOnly"
        Effect = "Allow"
        Action = [
          "ec2:TerminateInstances",
          "ec2:DetachVolume",
          "ec2:DeleteVolume",
          "ec2:DeleteSnapshot"
        ]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:ResourceTag/Project"    = "RestoreProof"
            "aws:ResourceTag/OwnerLayer" = "RestoreProofWorkflow"
            "aws:RequestedRegion"        = var.aws_region
          }
        }
      },
      {
        Sid      = "ReaperCheckActiveDrills"
        Effect   = "Allow"
        Action   = ["states:ListExecutions"]
        Resource = aws_sfn_state_machine.drill.arn
      },
      {
        Sid      = "ReaperDescribeActiveDrillInputs"
        Effect   = "Allow"
        Action   = ["states:DescribeExecution"]
        Resource = "${replace(aws_sfn_state_machine.drill.arn, ":stateMachine:", ":execution:")}:*"
      },
      {
        Sid      = "ReaperListRunLeases"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = var.evidence_bucket_arn
        Condition = {
          StringLike = {
            "s3:prefix" = ["leases/*"]
          }
        }
      },
      {
        Sid      = "ReaperReadRunLeases"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${var.evidence_bucket_arn}/leases/*"
      }
    ]
  })
}

data "archive_file" "orchestrator_zip" {
  type        = "zip"
  source_file = "${path.module}/../../lambdas/orchestrator.py"
  output_path = "${path.module}/.build/orchestrator.zip"
}

data "archive_file" "reaper_zip" {
  type        = "zip"
  source_file = "${path.module}/../../lambdas/orphan_reaper.py"
  output_path = "${path.module}/.build/reaper.zip"
}

resource "aws_lambda_function" "orchestrator" {
  #checkov:skip=CKV_AWS_116:Step Functions invokes this Lambda synchronously; retries and Catch states plus durable S3 leases are the recovery mechanism. Lambda DLQs apply to asynchronous invocation.
  #checkov:skip=CKV_AWS_117:This is a control-plane Lambda, not the isolated validator; VPC attachment would require additional endpoint/egress infrastructure and ongoing cost. It does not accept inbound network traffic.
  #checkov:skip=CKV_AWS_272:Lambda code signing requires an AWS Signer profile and signing workflow not available under the current zero-additional-spend constraint; deployable source is reviewable and pinned by Git commit/source hash.
  #checkov:skip=CKV_AWS_50:Active X-Ray tracing can create per-trace charges; structured CloudWatch logs and durable S3 evidence are retained instead.
  #checkov:skip=CKV_AWS_173:Environment variables contain resource identifiers/configuration only, not secrets; Lambda uses AWS-managed encryption at rest. A customer-managed KMS key is intentionally avoided for cost.
  function_name                  = "restoreproof-orchestrator-${var.environment}"
  role                           = aws_iam_role.orchestrator.arn
  handler                        = "orchestrator.lambda_handler"
  runtime                        = "python3.12"
  architectures                  = ["arm64"]
  timeout                        = 60
  memory_size                    = 256
  reserved_concurrent_executions = 5
  filename                       = data.archive_file.orchestrator_zip.output_path
  source_code_hash               = data.archive_file.orchestrator_zip.output_base64sha256
  environment {
    variables = {
      CLEANROOM_SUBNET_ID     = aws_subnet.cleanroom_private.id
      CLEANROOM_SG_ID         = aws_security_group.validator.id
      VALIDATOR_AMI_ID        = var.validator_ami_id
      VALIDATOR_PROFILE_NAME  = aws_iam_instance_profile.validator.name
      VALIDATOR_INSTANCE_TYPE = var.instance_type
      EVIDENCE_BUCKET         = var.evidence_bucket_name
      LEASE_BUCKET            = var.evidence_bucket_name
      AVAILABILITY_ZONE       = var.availability_zone
      CPU_CREDITS_MODE        = "standard"
    }
  }
}

resource "aws_lambda_function" "reaper" {
  #checkov:skip=CKV_AWS_116:EventBridge invokes this function asynchronously, but an SQS/SNS DLQ is deliberately omitted to avoid an additional billable queue/topic and storage/requests. The reaper is idempotent, fails closed on uncertain ownership, and the recurring six-hour sweep retries discovery/cleanup on later invocations.
  #checkov:skip=CKV_AWS_117:Reaper is a control-plane Lambda and must reach EC2/Step Functions/S3 APIs; attaching it to the isolated validator subnet would require endpoints/egress and add cost.
  #checkov:skip=CKV_AWS_272:Lambda code signing requires an AWS Signer profile and signing workflow not available under the current zero-additional-spend constraint; deployable source is pinned and reviewed.
  #checkov:skip=CKV_AWS_50:Active X-Ray tracing can create per-trace charges; structured CloudWatch logs and durable S3 reaper evidence are used instead.
  #checkov:skip=CKV_AWS_173:Environment variables contain resource identifiers/configuration only, not secrets; Lambda uses AWS-managed encryption at rest. A customer-managed KMS key is intentionally avoided for cost.
  function_name                  = "restoreproof-reaper-${var.environment}"
  role                           = aws_iam_role.reaper.arn
  handler                        = "orphan_reaper.lambda_handler"
  runtime                        = "python3.12"
  architectures                  = ["arm64"]
  timeout                        = 60
  memory_size                    = 128
  reserved_concurrent_executions = 1
  filename                       = data.archive_file.reaper_zip.output_path
  source_code_hash               = data.archive_file.reaper_zip.output_base64sha256
  environment {
    variables = {
      STALE_AGE_MINUTES = "120"
      AWS_REGION_NAME   = var.aws_region
      STATE_MACHINE_ARN = aws_sfn_state_machine.drill.arn
      LEASE_BUCKET      = var.evidence_bucket_name
    }
  }
}

# 6-hour EventBridge orphan reaper schedule
resource "aws_cloudwatch_event_rule" "reaper_6h" {
  name                = "restoreproof-orphan-reaper-6h-${var.environment}"
  schedule_expression = "rate(6 hours)"
}

resource "aws_cloudwatch_event_target" "reaper_6h" {
  rule = aws_cloudwatch_event_rule.reaper_6h.name
  arn  = aws_lambda_function.reaper.arn
}

resource "aws_lambda_permission" "allow_eventbridge_reaper" {
  statement_id  = "AllowExecutionFromEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.reaper.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.reaper_6h.arn
}

# --- 4. Step Functions Standard State Machine (Async Poll Loops + Error Logging) ---
data "aws_iam_policy_document" "sfn_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "sfn" {
  name               = "restoreproof-sfn-role-${var.environment}"
  assume_role_policy = data.aws_iam_policy_document.sfn_assume.json
}

resource "aws_iam_role_policy" "sfn_invoke" {
  name = "restoreproof-sfn-invoke-orchestrator"
  role = aws_iam_role.sfn.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "lambda:InvokeFunction"
        Resource = aws_lambda_function.orchestrator.arn
      },
      {
        Effect = "Allow"
        Action = [
          "logs:CreateLogDelivery",
          "logs:GetLogDelivery",
          "logs:UpdateLogDelivery",
          "logs:DeleteLogDelivery",
          "logs:ListLogDeliveries",
          "logs:PutResourcePolicy",
          "logs:DescribeResourcePolicies",
          "logs:DescribeLogGroups"
        ]
        Resource = "*"
      }
    ]
  })
}

resource "aws_sfn_state_machine" "drill" {
  #checkov:skip=CKV_AWS_284:Active X-Ray tracing can create per-trace charges; the development workflow preserves deterministic structured logs and immutable S3 evidence.
  #checkov:skip=CKV_AWS_285:Only ERROR-level execution events are logged and execution payloads are excluded to minimize log ingestion, cost, and exposure of operational data; full drill evidence is stored separately.
  depends_on = [aws_iam_role_policy.sfn_invoke, aws_cloudwatch_log_group.sfn]
  name       = "restoreproof-drill-${var.environment}"
  role_arn   = aws_iam_role.sfn.arn
  definition = templatefile("${path.module}/../../statemachine/restoreproof_drill.asl.json", {
    orchestrator_lambda_arn = aws_lambda_function.orchestrator.arn
  })
  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.sfn.arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }
}

# --- 5. AWS Budgets Alerts ($1 / $3 / $5 — Delayed Notification Guardrail, Not a Hard Cap) ---
resource "aws_budgets_budget" "monthly_guardrail" {
  name         = "restoreproof-monthly-guardrail-${var.environment}"
  budget_type  = "COST"
  limit_amount = "5"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = [20, 60, 100] # $1, $3, $5
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.budget_alert_email]
    }
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.budget_alert_email]
  }
}


# --- 6. CloudWatch Observability Alarms (AWS Free Tier, Destroyed with Cleanroom) ---
resource "aws_cloudwatch_metric_alarm" "sfn_executions_failed" {
  alarm_name          = "restoreproof-sfn-failed-${var.environment}"
  alarm_description   = "Triggers if any RestoreProof cleanroom drill execution fails."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ExecutionsFailed"
  namespace           = "AWS/States"
  period              = 300
  statistic           = "Sum"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  dimensions = {
    StateMachineArn = aws_sfn_state_machine.drill.arn
  }
}

resource "aws_cloudwatch_metric_alarm" "orchestrator_errors" {
  alarm_name          = "restoreproof-orchestrator-errors-${var.environment}"
  alarm_description   = "Triggers on any unhandled RestoreProof orchestrator Lambda error."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Sum"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  dimensions = {
    FunctionName = aws_lambda_function.orchestrator.function_name
  }
}

resource "aws_cloudwatch_metric_alarm" "reaper_errors" {
  alarm_name          = "restoreproof-reaper-errors-${var.environment}"
  alarm_description   = "Triggers on any unhandled RestoreProof orphan reaper Lambda error."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Sum"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  dimensions = {
    FunctionName = aws_lambda_function.reaper.function_name
  }
}

output "cleanroom_vpc_id" {
  value = aws_vpc.cleanroom.id
}

output "cleanroom_s3_vpce_id" {
  value = aws_vpc_endpoint.s3_gateway.id
}

output "validator_role_arn" {
  value = aws_iam_role.validator.arn
}

output "state_machine_arn" {
  value = aws_sfn_state_machine.drill.arn
}
