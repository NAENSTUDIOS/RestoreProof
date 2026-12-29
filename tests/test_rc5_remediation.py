from __future__ import annotations

import base64
import io
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import jsonschema

from lambdas import orchestrator
from scripts import generate_lockfiles

ROOT = Path(__file__).resolve().parents[1]


class MemoryS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def get_object(self, Bucket: str, Key: str) -> dict:
        if Key not in self.objects:
            raise KeyError(Key)
        return {"Body": io.BytesIO(self.objects[Key]), "ETag": '"test-etag"'}

    def put_object(self, Bucket: str, Key: str, Body: bytes, **_kwargs) -> dict:
        self.objects[Key] = Body
        return {"ETag": '"test-etag"'}


class ConditionalRaceS3:
    """S3 test double that injects a concurrent writer between GET and conditional PUT."""
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.version = 0
        self.race_once = False
        self.put_conditions: list[dict[str, str]] = []

    def _etag(self) -> str:
        return f'"etag-{self.version}"'

    def get_object(self, Bucket: str, Key: str) -> dict:
        if Key not in self.objects:
            raise KeyError(Key)
        return {"Body": io.BytesIO(self.objects[Key]), "ETag": self._etag()}

    def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs) -> dict:
        self.put_conditions.append({k: str(kwargs[k]) for k in ("IfMatch", "IfNoneMatch") if k in kwargs})
        if kwargs.get("IfNoneMatch") == "*" and Key in self.objects:
            raise RuntimeError("PreconditionFailed: object already exists")
        if "IfMatch" in kwargs and kwargs["IfMatch"] != self._etag():
            raise RuntimeError("PreconditionFailed: ETag changed")
        if self.race_once and "IfMatch" in kwargs:
            self.race_once = False
            current = json.loads(self.objects[Key].decode("utf-8"))
            current["resource_ids"]["concurrent_writer_volume"] = "vol-raced"
            self.objects[Key] = json.dumps(current, sort_keys=True).encode("utf-8")
            self.version += 1
            raise RuntimeError("PreconditionFailed: simulated concurrent update")
        self.objects[Key] = Body
        self.version += 1
        return {"ETag": self._etag()}


class RC5ShellAndVerifierTests(unittest.TestCase):
    def test_dump_recovered_rows_uses_psql_stdin_variables_and_propagates_failure(self) -> None:
        helper = ROOT / "scripts" / "dump_recovered_rows.sh"
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            bin_dir = work / "bin"
            bin_dir.mkdir()
            args_log = work / "docker.args"
            stdin_log = work / "docker.stdin"
            docker = bin_dir / "docker"
            docker.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'printf "%s\\n" "$@" > "$DOCKER_ARGS_LOG"\n'
                'cat > "$DOCKER_STDIN_LOG"\n'
                'if [[ "${DOCKER_EXIT_CODE:-0}" != "0" ]]; then exit "$DOCKER_EXIT_CODE"; fi\n'
                'printf \'1\\t{"id":1}\\t%s\\n\' "$(printf \'%s\' \'{}\' | sha256sum | awk \'{print $1}\')"\n',
                encoding="utf-8",
            )
            docker.chmod(0o755)
            output = work / "rows.tsv"
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "DOCKER_ARGS_LOG": str(args_log),
                "DOCKER_STDIN_LOG": str(stdin_log),
            }
            good = subprocess.run(
                ["bash", str(helper), "rp-container", "restoreproof_bootstrap", "run-123", str(output)],
                env=env,
                text=True,
                capture_output=True,
            )
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertIn("-i", args_log.read_text(encoding="utf-8").splitlines())
            args = args_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("run_id=run-123", args)
            self.assertNotIn("-c", args)
            sql = stdin_log.read_text(encoding="utf-8")
            self.assertIn("WHERE run_id = :'run_id'", sql)
            self.assertIn("ORDER BY sequence ASC", sql)
            self.assertTrue(output.read_text(encoding="utf-8").startswith("1\t"))
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
            else:
                helper_src = helper.read_text(encoding="utf-8")
                self.assertIn("umask 077", helper_src)
                self.assertIn('chmod 0600 "$OUTPUT_FILE"', helper_src)

            env["DOCKER_EXIT_CODE"] = "23"
            failed = subprocess.run(
                ["bash", str(helper), "rp-container", "restoreproof_bootstrap", "run-123", str(output)],
                env=env,
                text=True,
                capture_output=True,
            )
            self.assertEqual(failed.returncode, 23)

    def test_validator_cleanup_trap_is_not_overwritten_by_row_temp_cleanup(self) -> None:
        script = (ROOT / "scripts" / "restoreproof_validate.sh").read_text(encoding="utf-8")
        traps = [line for line in script.splitlines() if line.startswith("trap ") and " EXIT" in line]
        self.assertEqual(len(traps), 1, traps)
        self.assertIn("cleanup_resources EXIT", traps[0])
        self.assertIn('if [[ -n "$ROWS_TMP_FILE" ]]; then rm -f "$ROWS_TMP_FILE"', script)
        self.assertIn('bash "$DUMP_ROWS_SCRIPT"', script)
        self.assertNotIn(' -c \\\n  "SELECT sequence, payload::text', script)

    def test_row_stream_verifier_exit_code_is_nonzero_for_every_invalid_stream(self) -> None:
        verifier = ROOT / "scripts" / "verify_row_stream.py"
        good_payload = '{"id":1}'
        good_hash = __import__("hashlib").sha256(b'{"id":1}').hexdigest()
        cases = {
            "valid": (f"1\t{good_payload}\t{good_hash}\n", 1, 0),
            "bad_digest": (f"1\t{good_payload}\t{'0' * 64}\n", 1, 2),
            "gap": (f"1\t{good_payload}\t{good_hash}\n3\t{good_payload}\t{good_hash}\n", 3, 2),
            "malformed": ("1\t{bad-json}\t" + good_hash + "\n", 1, 2),
            "empty_expected": ("", 1, 2),
        }
        with tempfile.TemporaryDirectory() as td:
            for name, (content, watermark, expected_rc) in cases.items():
                path = Path(td) / f"{name}.tsv"
                path.write_text(content, encoding="utf-8")
                proc = subprocess.run(
                    ["python", str(verifier), str(watermark), "--input", str(path)],
                    text=True,
                    capture_output=True,
                )
                with self.subTest(name=name):
                    self.assertEqual(proc.returncode, expected_rc, proc.stderr)
                    self.assertTrue(proc.stdout.strip())
                    summary = json.loads(proc.stdout)
                    if expected_rc:
                        self.assertTrue("failed" in proc.stderr.lower())
                        self.assertFalse(summary["contiguous_rows_verified"] and summary["payload_hashes_verified"])


class RC5LeaseAndSSMContractTests(unittest.TestCase):
    def test_durable_lease_updates_preserve_execution_arn_and_merge_resource_ids(self) -> None:
        s3 = MemoryS3()
        cfg = {"LEASE_BUCKET": "lease-bucket"}
        execution_arn = "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:run-123"

        orchestrator._persist_run_lease(
            s3, cfg, "run-123", "CREATED", execution_arn=execution_arn,
            resource_ids={"snapshot_ids": ["snap-data", "snap-wal"]},
        )
        orchestrator._persist_run_lease(
            s3, cfg, "run-123", "ACTIVE",
            resource_ids={"validator_instance_id": "i-validator", "volume_ids": ["vol-data", "vol-wal"]},
        )
        orchestrator._persist_run_lease(s3, cfg, "run-123", "TERMINAL_SUCCESS")

        record = json.loads(s3.objects["leases/run-123.json"].decode("utf-8"))
        self.assertEqual(record["execution_arn"], execution_arn)
        self.assertEqual(record["resource_ids"]["snapshot_ids"], ["snap-data", "snap-wal"])
        self.assertEqual(record["resource_ids"]["validator_instance_id"], "i-validator")
        self.assertEqual(record["resource_ids"]["volume_ids"], ["vol-data", "vol-wal"])
        self.assertEqual(record["state"], "TERMINAL_SUCCESS")
        self.assertTrue(record["reaper_eligible"])

    def test_durable_lease_uses_compare_and_swap_and_retries_concurrent_updates(self) -> None:
        s3 = ConditionalRaceS3()
        cfg = {"LEASE_BUCKET": "lease-bucket"}
        execution_arn = "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:run-cas"

        orchestrator._persist_run_lease(
            s3, cfg, "run-cas", "CREATED", execution_arn=execution_arn,
            resource_ids={"snapshot_ids": ["snap-data", "snap-wal"]},
        )
        self.assertEqual(s3.put_conditions[0], {"IfNoneMatch": "*"})

        s3.race_once = True
        orchestrator._persist_run_lease(
            s3, cfg, "run-cas", "ACTIVE", resource_ids={"validator_instance_id": "i-validator"}
        )
        record = json.loads(s3.objects["leases/run-cas.json"].decode("utf-8"))
        self.assertEqual(record["resource_ids"]["concurrent_writer_volume"], "vol-raced")
        self.assertEqual(record["resource_ids"]["validator_instance_id"], "i-validator")
        self.assertEqual(record["resource_ids"]["snapshot_ids"], ["snap-data", "snap-wal"])
        self.assertEqual(record["execution_arn"], execution_arn)
        self.assertEqual(record["state"], "ACTIVE")
        self.assertTrue(any("IfMatch" in condition for condition in s3.put_conditions))

    def test_durable_lease_rejects_missing_or_changed_execution_arn(self) -> None:
        s3 = MemoryS3()
        cfg = {"LEASE_BUCKET": "lease-bucket"}
        with self.assertRaisesRegex(RuntimeError, "no Step Functions execution ARN"):
            orchestrator._persist_run_lease(s3, cfg, "run-no-arn", "CREATED")
        execution_arn = "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:run-123"
        orchestrator._persist_run_lease(s3, cfg, "run-123", "CREATED", execution_arn=execution_arn)
        with self.assertRaisesRegex(RuntimeError, "immutable execution_arn"):
            orchestrator._persist_run_lease(
                s3, cfg, "run-123", "ACTIVE",
                execution_arn="arn:aws:states:ap-south-1:123456789012:execution:other:run-123",
            )

    def test_every_orchestrator_task_receives_step_functions_execution_id(self) -> None:
        asl = json.loads((ROOT / "statemachine" / "restoreproof_drill.asl.json").read_text(encoding="utf-8"))
        tasks = [
            (name, state)
            for name, state in asl["States"].items()
            if state.get("Type") == "Task" and state.get("Resource") == "${orchestrator_lambda_arn}"
        ]
        self.assertGreater(len(tasks), 0)
        for name, state in tasks:
            with self.subTest(state=name):
                self.assertEqual(state.get("Parameters", {}).get("execution_arn.$"), "$$.Execution.Id")

    def test_ssm_timing_contract_rejects_missing_null_bool_nan_infinity_and_negative(self) -> None:
        base = {
            "schema_version": "restoreproof.ssm_result.v1",
            "status": "FAIL",
            "run_id": "run-ssm-time",
            "expected_watermark": 10,
            "recovered_watermark": 9,
            "recovered_row_count": 9,
            "contiguous_rows_verified": False,
            "payload_hashes_verified": False,
            "payload_hash_mismatch_count": 1,
            "pg_is_in_recovery_final": False,
            "data_page_checksum_version": 1,
            "pg_checksums_exit_code": 1,
            "pg_checksums_bad_checksums": 1,
            "checksum_status": "FAIL",
            "amcheck_status": "FAIL",
            "amcheck_bt_errors": 1,
            "amcheck_heapam_rows": 0,
            "cluster_state_post_shutdown": "shut down",
            "log_s3_key": "ssm-logs/run-ssm-time/validation.log",
            "log_uploaded": True,
            "evidence_provenance": "aws_cleanroom_ssm_validator",
            "pg_crash_recovery_seconds": 5.0,
            "validation_scan_seconds": 12.0,
        }
        parsed = orchestrator.parse_ssm_compact_result(json.dumps(base), "", expected_run_id="run-ssm-time")
        self.assertEqual(parsed["validation_scan_seconds"], 12.0)

        # Duplicate keys and non-finite constants must not be silently accepted at the SSM evidence boundary.
        duplicate_timing = json.dumps(base)[:-1] + ', "validation_scan_seconds": 0.0}'
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            orchestrator.parse_ssm_compact_result(duplicate_timing, "")
        non_finite_timing = json.dumps(base).replace('"validation_scan_seconds": 12.0', '"validation_scan_seconds": NaN')
        with self.assertRaisesRegex(ValueError, "Non-finite JSON constant"):
            orchestrator.parse_ssm_compact_result(non_finite_timing, "")
        for field in ("pg_crash_recovery_seconds", "validation_scan_seconds"):
            missing = {**base}
            del missing[field]
            with self.subTest(field=field, case="missing"), self.assertRaises(ValueError):
                orchestrator.parse_ssm_compact_result(json.dumps(missing), "")
            for bad in (None, True, -0.1, float("nan"), float("inf")):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    orchestrator.parse_ssm_compact_result(json.dumps({**base, field: bad}), "")

        schema = json.loads((ROOT / "schemas" / "ssm_result.v1.schema.json").read_text(encoding="utf-8"))
        jsonschema.validate(base, schema)
        # JSON Schema operates on JSON values; NaN/Infinity are rejected by the strict
        # runtime JSON parser above because they are not valid JSON numeric tokens.
        for bad in (None, True, -1):
            with self.subTest(schema_value=bad), self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate({**base, "pg_crash_recovery_seconds": bad}, schema)

    def test_packer_shell_runtime_variables_are_escaped_from_hcl_interpolation(self) -> None:
        template = (ROOT / "packer" / "validator-ami.pkr.hcl").read_text(encoding="utf-8")
        self.assertIn("$${AWS_CLI_OUT}", template)
        self.assertIn("$${SSM_VER}", template)
        self.assertIn("${var.aws_cli_version}", template)
        self.assertIn("${path.root}", template)

    def test_packer_pins_current_aws_cli_v2_and_requires_exact_sha256(self) -> None:
        template = (ROOT / "packer" / "validator-ami.pkr.hcl").read_text(encoding="utf-8")
        version_block = template[template.index('variable "aws_cli_version"'):template.index('variable "aws_cli_zip_sha256"')]
        digest_block = template[template.index('variable "aws_cli_zip_sha256"'):template.index('variable "git_commit"')]
        self.assertIn('default     = "2.44.5"', version_block)
        self.assertIn("regex", version_block)
        self.assertIn("var.aws_cli_version", version_block)
        self.assertIn('default     = "6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b"', digest_block)
        self.assertIn("^[0-9a-f]{64}$", digest_block)
        postgres_block = template[template.index('variable "postgres_image"'):template.index('variable "aws_cli_version"')]
        pinned_postgres = "postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85"
        self.assertIn(f'default     = "{pinned_postgres}"', postgres_block)
        env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn(f"POSTGRES_IMAGE={pinned_postgres}", env_example)
        self.assertIn("awscli.amazonaws.com/awscli-exe-linux-aarch64-", template)

    def test_lockfile_checker_rejects_mutable_or_missing_packer_artifact_pins(self) -> None:
        template = (ROOT / "packer" / "validator-ami.pkr.hcl").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as td:
            pkr = Path(td) / "validator-ami.pkr.hcl"
            pkr.write_text(template, encoding="utf-8")
            self.assertTrue(generate_lockfiles._valid_packer_artifact_pins(pkr))

            mutable_image = template.replace(
                "postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85",
                "postgres:17-bookworm",
            )
            pkr.write_text(mutable_image, encoding="utf-8")
            self.assertFalse(generate_lockfiles._valid_packer_artifact_pins(pkr))

            missing_hash = template.replace(
                'default     = "6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b"',
                "",
            )
            pkr.write_text(missing_hash, encoding="utf-8")
            self.assertFalse(generate_lockfiles._valid_packer_artifact_pins(pkr))
    def test_packer_template_escapes_literal_rpm_queryformat_directives_and_pins_cli_version(self) -> None:
        template = (ROOT / "packer" / "validator-ami.pkr.hcl").read_text(encoding="utf-8")
        self.assertIn('required_version = ">= 1.16.3"', template)
        self.assertIn('default     = "1.16.3"', template)
        self.assertIn("%%{VERSION}", template)
        self.assertIn("%%{RELEASE}", template)
        escaped = template.replace("%%{VERSION}", "").replace("%%{RELEASE}", "")
        self.assertNotIn("%{VERSION}", escaped)
        self.assertNotIn("%{RELEASE}", escaped)

    def test_lockfile_checker_rejects_selected_provider_version_outside_constraint(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for sub in ("bootstrap-oidc", "evidence", "cleanroom"):
                (root / "infra" / sub).mkdir(parents=True)
            (root / "packer").mkdir(parents=True)
            (root / "packer" / "validator-ami.pkr.hcl").write_text(
                'packer {\n required_plugins {\n amazon = {\n source = "github.com/hashicorp/amazon"\n version = "= 1.3.3"\n }\n }\n}\n'
                'variable "aws_cli_version" { default = "2.44.5" }\n'
                'variable "aws_cli_zip_sha256" { default = "6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b" }\n'
                'variable "postgres_image" { default = "postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85" }\n',
                encoding="utf-8",
            )
            (root / "requirements.lock").write_text(
                "fastapi==0.115.0 --hash=sha256:" + "a" * 64 + "\n", encoding="utf-8"
            )
            digest = base64.b64encode(b"x" * 32).decode("ascii")
            invalid_lock = (
                'provider "registry.terraform.io/hashicorp/aws" {\n'
                '  version = "6.3.0"\n'
                '  constraints = "~> 5.80"\n'
                '  hashes = [\n'
                f'    "h1:{digest}",\n'
                '  ]\n}\n'
            )
            for sub in ("bootstrap-oidc", "evidence", "cleanroom"):
                (root / "infra" / sub / ".terraform.lock.hcl").write_text(invalid_lock, encoding="utf-8")
            report = generate_lockfiles.check_lockfiles(repo_root=root)
            self.assertFalse(report["terraform_bootstrap_oidc_lock"])
            self.assertFalse(report["terraform_evidence_lock"])
            self.assertFalse(report["terraform_cleanroom_lock"])
            self.assertFalse(report["all_valid"])


class RC5LockfileValidationTests(unittest.TestCase):
    def test_lockfile_checker_rejects_fabricated_or_malformed_contents(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for sub in ("bootstrap-oidc", "evidence", "cleanroom"):
                (root / "infra" / sub).mkdir(parents=True)
            (root / "packer").mkdir(parents=True)
            pkr = root / "packer" / "validator-ami.pkr.hcl"
            pkr.write_text(
                "packer {\n  required_plugins {\n    amazon = {\n      source = \"github.com/hashicorp/amazon\"\n      version = \"= 1.3.3\"\n    }\n  }\n}\nvariable \"aws_cli_version\" {\n  default = \"2.44.5\"\n}\nvariable \"aws_cli_zip_sha256\" {\n  default = \"6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b\"\n}\nvariable \"postgres_image\" {\n  default = \"postgres:17-bookworm@sha256:d37cf83f425854e3332fe14def56d7f1562ee512fe7b7888b9754e3b62d32a85\"\n}\nbuild {\n  sources = [\"source.amazon-ebs.validator\"]\n  provisioner \"shell\" {\n    inline = [\n      \"echo ${var.aws_cli_zip_sha256} | sha256sum -c -\",\n      \"aws ${var.aws_cli_version}\",\n      \"docker pull ${var.postgres_image}\"\n    ]\n  }\n}\n",
                encoding="utf-8",
            )
            (root / "requirements.lock").write_text("fastapi==0.115.0 --hash=sha256:" + "a" * 64 + "\n", encoding="utf-8")
            valid_h1 = base64.b64encode(b"x" * 32).decode("ascii")
            valid_zh = "b" * 64
            terraform_lock = (
                'provider "registry.terraform.io/hashicorp/aws" {\n'
                '  version = "6.3.0"\n'
                '  constraints = "~> 6.3.0"\n'
                '  hashes = [\n'
                f'    "h1:{valid_h1}",\n'
                f'    "zh:{valid_zh}",\n'
                '  ]\n}\n'
            )
            for sub in ("bootstrap-oidc", "evidence", "cleanroom"):
                (root / "infra" / sub / ".terraform.lock.hcl").write_text(terraform_lock, encoding="utf-8")

            self.assertTrue(generate_lockfiles.check_lockfiles(root)["all_valid"])

            # Substring-only/fabricated HCL, malformed hashes, and wrong providers all fail.
            bad_tf = [
                'provider "registry.terraform.io/hashicorp/aws" { hashes = ["h1:abc"] }',
                'provider "registry.terraform.io/hashicorp/random" { version = "3.0.0" constraints = "= 3.0.0" hashes = ["zh:' + "c" * 64 + '"] }',
                'provider "registry.terraform.io/hashicorp/aws" { version = "not-a-version" constraints = "= 6.3.0" hashes = ["zh:' + "c" * 64 + '"] }',
            ]
            for bad in bad_tf:
                (root / "infra" / "cleanroom" / ".terraform.lock.hcl").write_text(bad, encoding="utf-8")
                with self.subTest(bad=bad):
                    self.assertFalse(generate_lockfiles.check_lockfiles(root)["terraform_cleanroom_lock"])
            (root / "infra" / "cleanroom" / ".terraform.lock.hcl").write_text(terraform_lock, encoding="utf-8")

            (root / "requirements.lock").write_text("fastapi==0.115.0 --hash=sha256:abc\n", encoding="utf-8")
            self.assertFalse(generate_lockfiles.check_lockfiles(root)["requirements_lock"])
            (root / "requirements.lock").write_text("fastapi==0.115.0 --hash=sha256:" + "a" * 64 + "\n", encoding="utf-8")

            pkr.write_text(pkr.read_text(encoding="utf-8").replace("= 1.3.3", "~> 1.3.3"), encoding="utf-8")
            self.assertFalse(generate_lockfiles.check_lockfiles(root)["packer_plugin_requirement"])
