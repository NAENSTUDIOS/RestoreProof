from __future__ import annotations

import json
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


class Phase2AmiReadOnlyScriptContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.script = (REPO_ROOT / "scripts" / "verify_phase2_ami.ps1").read_text(encoding="utf-8-sig")

    def test_script_requires_explicit_read_only_invocation(self) -> None:
        self.assertIn("[switch]$ExecuteReadOnlyLookups", self.script)
        self.assertIn("if (-not $ExecuteReadOnlyLookups)", self.script)
        self.assertIn("no AWS calls were made", self.script)

    def test_only_the_three_authorized_read_only_actions_are_invoked(self) -> None:
        self.assertIn('"sts", "get-caller-identity"', self.script)
        self.assertIn('"ssm", "get-parameter"', self.script)
        self.assertIn('"ec2", "describe-images"', self.script)
        self.assertIn('"sts:GetCallerIdentity"', self.script)
        self.assertIn('"ssm:GetParameter"', self.script)
        self.assertIn('"ec2:DescribeImages"', self.script)

    def test_region_parameter_and_owner_are_pinned(self) -> None:
        self.assertIn('$Region = "ap-south-1"', self.script)
        self.assertIn('$ExpectedOwnerId = "137112412989"', self.script)
        self.assertIn('/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64', self.script)

    def test_ami_validation_is_fail_closed(self) -> None:
        for required in (
            "image_id_matches_parameter",
            "owner_is_official",
            "architecture_is_arm64",
            "state_is_available",
            "image_is_public",
            "image_type_is_machine",
            "virtualization_is_hvm",
            "root_device_is_ebs",
            "name_matches_al2023_arm64",
            "throw (\"AMI metadata failed validation checks:",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.script)

    def test_report_redacts_caller_identity_and_never_claims_live_restore(self) -> None:
        self.assertIn("account_id_recorded = $false", self.script)
        self.assertIn("caller_arn_recorded = $false", self.script)
        self.assertIn("packer_build_performed = $false", self.script)
        self.assertIn("live_restore_performed = $false", self.script)

    def test_administrator_policy_is_exact_and_read_only(self) -> None:
        policy_path = REPO_ROOT / "docs" / "phase2" / "phase2-read-only-iam-policy.json"
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        statements = policy["Statement"]
        self.assertEqual(len(statements), 2)
        self.assertEqual(statements[0]["Action"], "ssm:GetParameter")
        self.assertEqual(
            statements[0]["Resource"],
            "arn:aws:ssm:ap-south-1::parameter/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64",
        )
        self.assertEqual(statements[1]["Action"], "ec2:DescribeImages")
        self.assertEqual(statements[1]["Resource"], "*")
        self.assertEqual(
            statements[1]["Condition"]["StringEquals"]["ec2:Region"],
            "ap-south-1",
        )
        self.assertFalse(any("Effect" not in statement for statement in statements))

    def test_script_has_no_mutating_aws_command_tokens(self) -> None:
        forbidden = (
            "run-instances",
            "create-snapshots",
            "create-volume",
            "delete-snapshot",
            "delete-volume",
            "terminate-instances",
            "deregister-image",
            "modify-instance",
            "put-parameter",
            "terraform apply",
            "terraform destroy",
        )
        lower = self.script.lower()
        for token in forbidden:
            with self.subTest(token=token):
                self.assertNotIn(token, lower)


if __name__ == "__main__":
    unittest.main()
