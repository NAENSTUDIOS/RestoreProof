# RestoreProof Cleanroom Validator AMI (Packer HCL2 — v6.2-Hardening-RC1)
# Enforces explicit pinned source AMI ID (no implicit most_recent fallback), AL2023 arm64,
# IMDSv2 (v2.0), encrypted boot volume, standard T4g CPU credits, pinned AWS CLI v2,
# no uncontrolled full-system package upgrades, immutable PG17 digest, SSM Agent >= 3.3.40.0,
# and full provenance manifest in /etc/restoreproof/ami-manifest.json.

packer {
  required_version = ">= 1.16.3"
  required_plugins {
    amazon = {
      version = "= 1.3.3"
      source  = "github.com/hashicorp/amazon"
    }
  }
}

variable "aws_region" {
  type    = string
  default = "ap-south-1"
}

variable "source_ami_id" {
  type        = string
  description = "Mandatory pinned AL2023 ARM64 source AMI ID for reproducible release builds (no implicit most_recent fallback)."

  validation {
    condition     = can(regex("^ami-[0-9a-f]{8,17}$", var.source_ami_id))
    error_message = "Source AMI ID must be an explicit pinned AWS AMI ID (e.g. ami-0123456789abcdef0)."
  }
}

variable "source_ami_owner" {
  type        = string
  default     = "137112412989"
  description = "Expected AWS account ID owning the pinned AL2023 base AMI (Amazon official AL2023 owner)."
}

variable "postgres_image" {
  type        = string
  default     = "postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85"
  description = "Immutable PostgreSQL 17 Debian Bookworm image digest verified in the zero-AWS integration job."

  validation {
    condition     = can(regex("^postgres:17-bookworm@sha256:[0-9a-f]{64}$", var.postgres_image))
    error_message = "A verified 64-character PostgreSQL 17 Bookworm SHA-256 digest is required (no mutable tag defaults allowed)."
  }
}

variable "aws_cli_version" {
  type        = string
  default     = "2.44.5"
  description = "Pinned AWS CLI v2 version installed and verified on the validator AMI."

  validation {
    condition     = can(regex("^2\\.[0-9]+\\.[0-9]+$", var.aws_cli_version))
    error_message = "AWS CLI version must be an explicit pinned 2.x.y semantic version."
  }
}

variable "aws_cli_zip_sha256" {
  type        = string
  default     = "6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b"
  description = "Verified SHA-256 of the pinned AWS CLI v2.44.5 ARM64 installer ZIP; revalidate before any future pin update."

  validation {
    condition     = can(regex("^[0-9a-f]{64}$", var.aws_cli_zip_sha256))
    error_message = "AWS CLI ZIP SHA-256 must be a verified 64-character lowercase hexadecimal digest."
  }
}

variable "git_commit" {
  type        = string
  default     = "uncommitted"
  description = "Exact Git commit SHA recorded into /etc/restoreproof/ami-manifest.json."
}

variable "packer_version" {
  type        = string
  default     = "1.16.3"
  description = "Packer CLI version recorded in build provenance manifest."
}

source "amazon-ebs" "validator" {
  region = var.aws_region
  # RP-RC3-008: Enforce BOTH explicit pinned AMI ID and AWS owner account (most_recent = false prevents silent drift)
  source_ami_filter {
    filters = {
      image-id     = var.source_ami_id
      architecture = "arm64"
    }
    owners      = [var.source_ami_owner]
    most_recent = false
  }
  instance_type            = "t4g.small"
  ami_name                 = "restoreproof-validator-al2023-arm64-{{timestamp}}"
  ssh_username             = "ec2-user"
  enable_unlimited_credits = false # Prevents T4g Unlimited surplus billing
  imds_support             = "v2.0"
  encrypt_boot             = true
  force_deregister         = false
  force_delete_snapshot    = false # Applies to snapshots of AMIs forcibly deregistered; RestoreProof retains its AMI lifecycle explicitly.

  tags = {
    Project     = "RestoreProof"
    Role        = "CleanroomValidatorAMI"
    ManagedBy   = "Packer"
    RetainedBy  = "ExplicitAMIException"
    SourceAmiId = var.source_ami_id
    GitCommit   = var.git_commit
  }
}

build {
  sources = ["source.amazon-ebs.validator"]

  provisioner "file" {
    source      = "${path.root}/../scripts/restoreproof_validate.sh"
    destination = "/tmp/restoreproof_validate.sh"
  }

  provisioner "file" {
    source      = "${path.root}/../scripts/resolve_ebs_device.py"
    destination = "/tmp/resolve_ebs_device.py"
  }

  provisioner "file" {
    source      = "${path.root}/../scripts/check_mounts.sh"
    destination = "/tmp/check_mounts.sh"
  }

  provisioner "file" {
    source      = "${path.root}/../scripts/verify_row_stream.py"
    destination = "/tmp/verify_row_stream.py"
  }

  provisioner "file" {
    source      = "${path.root}/../scripts/dump_recovered_rows.sh"
    destination = "/tmp/dump_recovered_rows.sh"
  }

  provisioner "shell" {
    inline = [
      "set -euo pipefail",
      # No uncontrolled full-system package upgrades: install only required runtime packages from the pinned AL2023 releasever snapshot.
      "sudo dnf install -y --setopt=install_weak_deps=False docker python3 nvme-cli amazon-ssm-agent unzip",
      "sudo systemctl enable docker amazon-ssm-agent",
      "sudo systemctl start docker",
      # Install pinned AWS CLI v2 ARM64 release and verify exact version
      "curl -fsSL \"https://awscli.amazonaws.com/awscli-exe-linux-aarch64-${var.aws_cli_version}.zip\" -o /tmp/awscliv2.zip",
      "echo \"${var.aws_cli_zip_sha256}  /tmp/awscliv2.zip\" | sha256sum -c -",
      "unzip -q /tmp/awscliv2.zip -d /tmp/awscli-install",
      "sudo /tmp/awscli-install/aws/install --update",
      "rm -rf /tmp/awscliv2.zip /tmp/awscli-install",
      "command -v aws >/dev/null",
      "AWS_CLI_OUT=$(aws --version 2>&1)",
      "echo \"Installed AWS CLI: $${AWS_CLI_OUT}\"",
      "echo \"$${AWS_CLI_OUT}\" | grep -q \"aws-cli/${var.aws_cli_version} \"",
      # Install and syntax-verify baked scripts
      "sudo install -m 0755 /tmp/restoreproof_validate.sh /usr/local/bin/restoreproof_validate.sh",
      "sudo install -m 0755 /tmp/resolve_ebs_device.py /usr/local/bin/resolve_ebs_device.py",
      "sudo install -m 0755 /tmp/check_mounts.sh /usr/local/bin/check_restoreproof_mounts.sh",
      "sudo install -m 0755 /tmp/verify_row_stream.py /usr/local/bin/verify_row_stream.py",
      "sudo install -m 0755 /tmp/dump_recovered_rows.sh /usr/local/bin/dump_recovered_rows.sh",
      "rm -f /tmp/restoreproof_validate.sh /tmp/resolve_ebs_device.py /tmp/check_mounts.sh /tmp/verify_row_stream.py /tmp/dump_recovered_rows.sh",
      "bash -n /usr/local/bin/restoreproof_validate.sh /usr/local/bin/check_restoreproof_mounts.sh /usr/local/bin/dump_recovered_rows.sh",
      "python3 -m py_compile /usr/local/bin/resolve_ebs_device.py /usr/local/bin/verify_row_stream.py",
      "python3 /usr/local/bin/resolve_ebs_device.py --help >/dev/null",
      # Pull immutable SHA-256 pinned PostgreSQL 17 image
      "sudo docker pull '${var.postgres_image}'",
      # Assert SSM Agent >= 3.3.40.0 (required for ssmmessages-only private cleanroom without ec2messages)
      "SSM_VER=$(rpm -q --qf '%%{VERSION}' amazon-ssm-agent)",
      "echo \"Installed amazon-ssm-agent version: $${SSM_VER}\"",
      "python3 -c \"import sys; v=tuple(int(x) for x in '$${SSM_VER}'.split('.')[:3]); assert v >= (3,3,40), f'SSM agent {v} < 3.3.40'\"",
      # Record full build provenance manifest
      "sudo mkdir -p /etc/restoreproof",
      <<-EOPY
      python3 - <<'PYMANIFEST'
import hashlib, json, os, platform, subprocess
from datetime import datetime, timezone

def _cmd(args):
    return subprocess.check_output(args, stderr=subprocess.STDOUT, text=True).strip()

def _sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()

manifest = {
    "schema_version": "restoreproof.ami_manifest.v1",
    "source_ami_id": "${var.source_ami_id}",
    "source_ami_owner_expected": "${var.source_ami_owner}",
    "aws_cli_zip_sha256": "${var.aws_cli_zip_sha256}",
    "aws_region": "${var.aws_region}",
    "os_release": open("/etc/os-release", encoding="utf-8").read().splitlines()[0],
    "architecture": platform.machine(),
    "kernel_version": platform.release(),
    "docker_version": _cmd(["docker", "--version"]),
    "postgres_image": "${var.postgres_image}",
    "ssm_agent_version": _cmd(["rpm", "-q", "--qf", "%%{VERSION}", "amazon-ssm-agent"]),
    "aws_cli_version": _cmd(["aws", "--version"]),
    "python_version": platform.python_version(),
    "installed_packages": {
        pkg: _cmd(["rpm", "-q", "--qf", "%%{VERSION}-%%{RELEASE}", pkg])
        for pkg in ("docker", "python3", "nvme-cli", "amazon-ssm-agent")
    },
    "packer_version": "${var.packer_version}",
    "git_commit": "${var.git_commit}",
    "baked_script_sha256": {
        "restoreproof_validate.sh": _sha256("/usr/local/bin/restoreproof_validate.sh"),
        "resolve_ebs_device.py": _sha256("/usr/local/bin/resolve_ebs_device.py"),
        "check_restoreproof_mounts.sh": _sha256("/usr/local/bin/check_restoreproof_mounts.sh"),
        "verify_row_stream.py": _sha256("/usr/local/bin/verify_row_stream.py"),
        "dump_recovered_rows.sh": _sha256("/usr/local/bin/dump_recovered_rows.sh"),
    },
    "build_timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
}
with open("/tmp/ami-manifest.json", "w", encoding="utf-8") as fh:
    json.dump(manifest, fh, indent=2, sort_keys=True)
PYMANIFEST
      EOPY
      ,
      "sudo mv /tmp/ami-manifest.json /etc/restoreproof/ami-manifest.json",
      "sudo chmod 0644 /etc/restoreproof/ami-manifest.json"
    ]
  }
}
