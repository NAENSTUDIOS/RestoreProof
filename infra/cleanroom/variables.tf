variable "aws_region" {
  type    = string
  default = "ap-south-1"
}

variable "availability_zone" {
  type    = string
  default = "ap-south-1a"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "evidence_bucket_name" {
  type        = string
  description = "Name of the separately managed S3 Object Lock evidence bucket"
}

variable "evidence_bucket_arn" {
  type        = string
  description = "ARN of the separately managed S3 Object Lock evidence bucket"
}

variable "validator_ami_id" {
  type        = string
  description = "Prebuilt known-good RestoreProof validator AMI ID (AL2023 arm64 + Postgres 17 + SSM >=3.3.40.0)"
}

variable "instance_type" {
  type        = string
  default     = "t4g.small"
  description = "ARM64 Graviton instance using cpu_credits=standard to prevent Unlimited surplus charges"
}

variable "enable_ssm_endpoints" {
  type        = bool
  default     = true
  description = "Create ephemeral ssm + ssmmessages interface endpoints only during active validation runs"
}

variable "budget_alert_email" {
  type        = string
  description = "Email address for $1 / $3 / $5 AWS Budgets notifications"
}
