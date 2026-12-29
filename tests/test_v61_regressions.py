"""Comprehensive v6.1-RC1 regression test suite covering all 16 peer-reviewed findings (RP6-01 through RP6-16)."""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

import yaml

from app.core import make_payload, payload_digest
from lambdas.orchestrator import (
    dispatch_action,
    parse_snapshot_set,
    parse_ssm_compact_result,
)
from lambdas.orphan_reaper import (
    discover_active_run_ids,
    execute_reap_plan,
    lambda_handler as reaper_handler,
)
from scripts.generate_lockfiles import check_lockfiles
from scripts.teardown_audit import collect_live_direct_inventory, evaluate_teardown_inventory
from scripts.verify_evidence import compute_evidence_sha256, validate_v1_linear_chain

ROOT = Path(__file__).resolve().parents[1]


def _make_chain_manifest(run_id: str, seq: object, prev_hash: str) -> dict:
    m = {
        "schema_version": "restoreproof.evidence.v1",
        "execution_mode": "synthetic_fixture",
        "not_a_live_run": True,
        "run_id": run_id,
        "sequence_no": seq,
        "prev_evidence_sha256": prev_hash,
        "verdict": "PASS",
        "checks": {
            "pg_is_in_recovery_final": False,
            "cluster_state_post_shutdown": "shut down",
            "data_page_checksum_version": 1,
            "pg_checksums_exit_code": 0,
            "pg_checksums_bad_checksums": 0,
            "amcheck_bt_errors": 0,
            "amcheck_heapam_rows": 0,
            "watermark_expected_seq": 10,
            "watermark_recovered_seq": 10,
            "orphan_aws_resources": [],
        },
    }
    h = compute_evidence_sha256(m)
    m["evidence_sha256"] = h
    m["manifest_sha256"] = h
    return m


class TestV61Regressions(unittest.TestCase):
    def test_rp6_01_and_rp6_09_bootstrap_iam_split_and_non_wildcard_oidc_sub(self) -> None:
        bo = (ROOT / "infra" / "bootstrap-oidc" / "main.tf").read_text(encoding="utf-8")
        # Regional statement must remain locked to var.aws_region and not contain iam:* or budgets:*
        self.assertIn("RestoreProofRegionalInfrastructure", bo)
        self.assertIn("RestoreProofScopedGlobalIAM", bo)
        self.assertIn("RestoreProofScopedGlobalBudgets", bo)
        self.assertNotIn('"iam:*"', bo)
        self.assertNotIn('"budgets:*"', bo)
        self.assertIn("arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/restoreproof-*", bo)
        self.assertIn("arn:aws:budgets::${data.aws_caller_identity.current.account_id}:budget/restoreproof-*", bo)
        # Non-wildcard OIDC subjects
        self.assertIn('variable "github_oidc_sub_plan"', bo)
        self.assertIn('variable "github_oidc_sub_apply"', bo)
        self.assertIn('backend "s3" {}', bo)
        self.assertIn('!strcontains(var.github_oidc_sub_plan, "*")', bo)
        self.assertIn('!strcontains(var.github_oidc_sub_apply, "*")', bo)

    def test_rp6_02_ephemeral_ops_supplies_all_four_tf_vars_and_preflight(self) -> None:
        wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ephemeral-ops.yml").read_text(encoding="utf-8"))
        for job_name in ("terraform-plan", "terraform-execute"):
            steps = wf["jobs"][job_name]["steps"]
            preflight = next(s for s in steps if "Preflight" in s.get("name", ""))
            env = preflight["env"]
            for key in (
                "TF_STATE_BUCKET",
                "TF_VAR_evidence_bucket_name",
                "TF_VAR_evidence_bucket_arn",
                "TF_VAR_validator_ami_id",
                "TF_VAR_budget_alert_email",
            ):
                self.assertIn(key, env, f"{job_name} missing {key}")
            self.assertIn("generate_lockfiles.py --strict", preflight["run"])

    def test_rp6_03_strict_ssm_contract_rejects_bool_as_int_and_favorable_defaults(self) -> None:
        base = {
            "schema_version": "restoreproof.ssm_result.v1",
            "status": "PASS",
            "run_id": "run-1",
            "expected_watermark": 100,
            "recovered_watermark": 100,
            "recovered_row_count": 100,
            "contiguous_rows_verified": True,
            "payload_hashes_verified": True,
            "payload_hash_mismatch_count": 0,
            "pg_is_in_recovery_final": False,
            "cluster_state_post_shutdown": "shut down",
            "data_page_checksum_version": 1,
            "pg_checksums_exit_code": 0,
            "pg_checksums_bad_checksums": 0,
            "checksum_status": "PASS",
            "amcheck_status": "PASS",
            "amcheck_bt_errors": 0,
            "amcheck_heapam_rows": 0,
            "log_s3_key": "ssm-logs/run-1/validation.log",
            "evidence_provenance": "aws_cleanroom_ssm_validator",
            "pg_crash_recovery_seconds": 4.0,
            "validation_scan_seconds": 6.0,
        }
        # Valid passes
        parsed = parse_ssm_compact_result(json.dumps(base), "", expected_run_id="run-1", expected_watermark=100)
        self.assertEqual(parsed["status"], "PASS")

        # Bool passed as int must fail
        bad_bool = {**base, "data_page_checksum_version": True}
        with self.assertRaises(ValueError):
            parse_ssm_compact_result(json.dumps(bad_bool), "")

        # Contradictory PASS with bad checksum must fail
        bad_contra = {**base, "pg_checksums_bad_checksums": 1}
        with self.assertRaises(ValueError):
            parse_ssm_compact_result(json.dumps(bad_contra), "")

        # Mismatched run_id must fail
        with self.assertRaises(ValueError):
            parse_ssm_compact_result(json.dumps(base), "", expected_run_id="run-other")

        # Incomplete validation_result in write_evidence must fail (no favorable defaults)
        with self.assertRaises(ValueError):
            dispatch_action(
                {
                    "action": "write_evidence",
                    "run_id": "run-1",
                    "expected_watermark": 100,
                    "snapshot_result": {"rto_started_at": "2026-12-24T00:00:00Z"},
                    "validation_result": {"status": "PASS", "recovered_watermark": 100, "checksum_status": "PASS"},
                    "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": []},
                },
                ec2_client=None,
                ssm_client=None,
                s3_client=None,
                env={"EVIDENCE_BUCKET": "bkt"},
            )

    def test_rp6_04_validator_recomputes_canonical_payload_sha256(self) -> None:
        script = (ROOT / "scripts" / "restoreproof_validate.sh").read_text(encoding="utf-8")
        # RP-RC3-001: restoreproof_validate.sh must NOT use pipe+heredoc stdin collision; it invokes verify_row_stream.py --input
        self.assertNotIn("<<'PYVERIFY'", script)
        self.assertIn("dump_recovered_rows.sh", script)
        self.assertIn("verify_row_stream.py", script)
        self.assertIn("--input", script)
        self.assertEqual(len(re.findall(r"(?m)^trap .* EXIT$", script)), 1, "cleanup_resources EXIT trap must not be replaced")
        verifier = ROOT / "scripts" / "verify_row_stream.py"
        self.assertTrue(verifier.exists())

        p1 = make_payload("run-x", 1, "seed-a")
        h1 = payload_digest(p1)
        p2 = make_payload("run-x", 2, "seed-a")
        h2 = payload_digest(p2)

        intact_tsv = f"1\t{json.dumps(p1)}\t{h1}\n2\t{json.dumps(p2)}\t{h2}\n"
        out_ok = json.loads(subprocess.check_output(["python3", str(verifier), "2"], input=intact_tsv, text=True))
        self.assertTrue(out_ok["contiguous_rows_verified"])
        self.assertTrue(out_ok["payload_hashes_verified"])
        self.assertEqual(out_ok["payload_hash_mismatch_count"], 0)

        # Mutate payload value while keeping the valid 64-hex stored hash h2 -> MUST FAIL
        p2_mutated = {**p2, "value": "tampered-value"}
        mutated_tsv = f"1\t{json.dumps(p1)}\t{h1}\n2\t{json.dumps(p2_mutated)}\t{h2}\n"
        bad_proc = subprocess.run(["python3", str(verifier), "2"], input=mutated_tsv, text=True, capture_output=True)
        self.assertEqual(bad_proc.returncode, 2)
        out_bad = json.loads(bad_proc.stdout)
        self.assertFalse(out_bad["payload_hashes_verified"])
        self.assertEqual(out_bad["payload_hash_mismatch_count"], 1)

    def test_rp6_05_failure_cleanup_verification_loop_in_asl(self) -> None:
        asl = json.loads((ROOT / "statemachine" / "restoreproof_drill.asl.json").read_text(encoding="utf-8"))
        states = asl["States"]
        self.assertEqual(states["CleanupCleanroomOnFailure"]["Next"], "WaitForFailureCleanupVerification")
        self.assertEqual(states["WaitForFailureCleanupVerification"]["Next"], "VerifyFailureCleanupComplete")
        self.assertEqual(states["VerifyFailureCleanupComplete"]["Next"], "IsFailureCleanupVerified")
        choices = states["IsFailureCleanupVerified"]["Choices"]
        next_map = {c["Next"]: c for c in choices}
        self.assertIn("DrillFailed", next_map)
        self.assertIn("CleanupFailedAlert", next_map)
        self.assertEqual(states["IsFailureCleanupVerified"]["Default"], "WaitForFailureCleanupVerification")

    def test_rp6_06_retained_validator_root_volume_prevents_verified_zero_orphans(self) -> None:
        from tests.test_aws_control_plane import _FakeEC2  # noqa: PLC0415

        ec2 = _FakeEC2(cleanup_verified=True, retain_root_volume=True)
        ec2.terminate_instances(["i-cleanroom1"])
        ec2.delete_volume("vol-restored-1")
        ec2.delete_volume("vol-restored-2")
        ec2.delete_snapshot("snap-pgdata1")
        ec2.delete_snapshot("snap-pgwal1")

        res = dispatch_action(
            {
                "action": "verify_cleanup",
                "poll_state_key": "cleanup_verification",
                "payload": {
                    "run_id": "run-1",
                    "snapshot_result": {"snapshot_ids": ["snap-pgdata1", "snap-pgwal1"]},
                    "cleanroom_result": {
                        "validator_instance_id": "i-cleanroom1",
                        "validator_root_volume_id": "vol-val-root-1",
                        "pgdata_volume_id": "vol-restored-1",
                        "pgwal_volume_id": "vol-restored-2",
                        "volume_ids": ["vol-restored-1", "vol-restored-2"],
                    },
                },
            },
            ec2,
            None,
            None,
            {},
        )
        self.assertFalse(res["verified_zero_orphans"])
        self.assertEqual(res["cleanup_status"], "CLEANUP_PENDING")
        self.assertIn("vol-val-root-1", res["remaining_resources"])

    def test_rp6_07_unexpected_third_snapshot_fails_closed(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            parse_snapshot_set(
                {
                    "Snapshots": [
                        {"SnapshotId": "snap-1", "VolumeId": "vol-1", "State": "pending", "Tags": [{"Key": "VolumeRole", "Value": "pgdata"}]},
                        {"SnapshotId": "snap-2", "VolumeId": "vol-2", "State": "pending", "Tags": [{"Key": "VolumeRole", "Value": "pgwal"}]},
                        {"SnapshotId": "snap-3-extra", "VolumeId": "vol-3", "State": "pending", "Tags": [{"Key": "VolumeRole", "Value": "extra"}]},
                    ]
                }
            )
        self.assertIn("snap-3-extra", str(ctx.exception))

    def test_rp6_08_mandatory_vpce_writer_mode_gate(self) -> None:
        ev = (ROOT / "infra" / "evidence" / "main.tf").read_text(encoding="utf-8")
        self.assertIn('variable "evidence_writer_mode"', ev)
        self.assertIn('default     = "vpce_locked"', ev)
        self.assertIn("DenyValidatorWritesDuringBootstrap", ev)
        self.assertIn("DenyValidatorWritesOutsideApprovedVpce", ev)
        self.assertNotIn("enforce_vpce_write_lock", ev)

    def test_rp6_10_empty_diagnostic_log_in_s3_fails_closed(self) -> None:
        from tests.test_aws_control_plane import _FakeS3, _FakeSSM  # noqa: PLC0415

        with self.assertRaises(ValueError):
            dispatch_action(
                {
                    "action": "poll_validation",
                    "run_id": "run-1",
                    "expected_watermark": 200,
                    "validation_dispatch": {"command_id": "cmd-1", "instance_id": "i-1"},
                },
                ec2_client=None,
                ssm_client=_FakeSSM(),
                s3_client=_FakeS3(log_length=0),
                env={"EVIDENCE_BUCKET": "rp-ev"},
            )

    def test_local_recovery_scenario_runs_pg_amcheck_and_standalone_row_stream_verifier(self) -> None:
        scenario = (ROOT / "scripts" / "run_scenario.py").read_text(encoding="utf-8")
        self.assertIn('"pg_amcheck", "--all", "--install-missing"', scenario)
        self.assertIn('"verify_row_stream.py"', scenario)
        self.assertIn('"--input"', scenario)
        self.assertIn('"row_stream_verification": row_summary', scenario)
        self.assertIn('compose("--profile", "restore", "stop", "-t", "30", "restored-api", "restored-db")', scenario)

    def test_volume_copier_uses_versioned_pg_controldata_and_compose_escaped_shell_vars(self) -> None:
        compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        copier = compose[compose.index("  volume-copier:"):compose.index("\nvolumes:")]
        self.assertIn("/usr/lib/postgresql/17/bin/pg_controldata", copier)
        for name in ("EXPECTED_CLUSTER_STATE", "cluster_state", "data_uid_gid", "wal_uid_gid"):
            self.assertIn("$" + name, copier)
            self.assertIn("$$" + name, copier)
        self.assertNotIn("cluster_state=$(pg_controldata ", copier)

    def test_pg_checksums_reads_cluster_state_without_shell_pipeline(self) -> None:
        script = (ROOT / "scripts" / "pg_checksums.py").read_text(encoding="utf-8")
        self.assertIn('"/usr/lib/postgresql/17/bin/pg_controldata"', script)
        self.assertIn('r"^Database cluster state:\\s*(.+?)\\s*$"', script)
        self.assertNotIn("awk -F:", script)
        self.assertNotIn("sed -n", script)


    def test_local_recovery_scenario_calls_api_inside_compose_containers(self) -> None:
        scenario = (ROOT / "scripts" / "run_scenario.py").read_text(encoding="utf-8")
        self.assertIn('"docker", "compose", "exec", "-T", service, "python", "-c", script', scenario)
        self.assertIn('wait_health("api")', scenario)
        self.assertIn('wait_health("restored-api")', scenario)
        self.assertNotIn("request_json(", scenario)
        self.assertIn('ports:', (ROOT / "compose.yaml").read_text(encoding="utf-8"))
        self.assertIn('"127.0.0.1:8000:8000"', (ROOT / "compose.yaml").read_text(encoding="utf-8"))


    def test_rp6_11_and_rp6_12_ps1_restored_db_and_bootstrap_lockfile_check(self) -> None:
        ps1 = (ROOT / "scripts" / "run_local_demo.ps1").read_text(encoding="utf-8")
        self.assertIn("py scripts/pg_checksums.py restored-db", ps1)
        self.assertIn("bash /usr/local/bin/check_restoreproof_mounts.sh", ps1)
        self.assertNotIn("py scripts/pg_checksums.py db\n", ps1)
        self.assertIn("[switch]$ExportPdf", ps1)

        locks = check_lockfiles()
        self.assertIn("terraform_bootstrap_oidc_lock", locks)
        self.assertIn("packer_template_present", locks)

    def test_rp6_13_shared_negative_chain_corpus_python_and_js_parity(self) -> None:
        g = _make_chain_manifest("r1", 1, "0" * 64)
        m2 = _make_chain_manifest("r2", 2, g["evidence_sha256"])
        m3 = _make_chain_manifest("r3", 3, m2["evidence_sha256"])

        # Negative cases
        bad_bool = [g, _make_chain_manifest("r2", True, g["evidence_sha256"])]
        bad_fork = [g, m2, _make_chain_manifest("r3-fork", 3, g["evidence_sha256"])]
        bad_dup_run = [g, _make_chain_manifest("r1", 2, g["evidence_sha256"])]
        bad_island = [g, _make_chain_manifest("r2", 2, "a" * 64)]
        cyc = _make_chain_manifest("r2", 2, g["evidence_sha256"])
        cyc["prev_evidence_sha256"] = cyc["evidence_sha256"]
        bad_cycle = [g, cyc]

        # 1. Verify in Python
        self.assertTrue(validate_v1_linear_chain([g, m2, m3])["intact"])
        for case_name, chain in (
            ("bool_seq", bad_bool),
            ("fork", bad_fork),
            ("dup_run_id", bad_dup_run),
            ("island", bad_island),
            ("self_cycle", bad_cycle),
        ):
            with self.subTest(lang="python", case=case_name):
                self.assertFalse(validate_v1_linear_chain(chain)["intact"])

        # 2. Extract verifyHashChain from web/index.html and verify exact parity in Node.js
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        m_fn = re.search(r"(function verifyHashChain\(artifacts\)\s*\{.*?\n      \})", html, re.DOTALL)
        self.assertIsNotNone(m_fn)
        js_harness = (
            "function shortHash(h){return String(h).slice(0,12);}\n"
            + m_fn.group(1)
            + "\nconst payload = JSON.parse(require('fs').readFileSync(0,'utf8'));"
            + "\nconst out = {};"
            + "\nfor (const [k, arr] of Object.entries(payload)) {"
            + "\n  const arts = arr.map((d,i)=>({name:`f${i}.json`, data:d}));"
            + "\n  out[k] = verifyHashChain(arts).intact;"
            + "\n}"
            + "\nconsole.log(JSON.stringify(out));"
        )
        cases = {
            "valid": [g, m2, m3],
            "bool_seq": bad_bool,
            "fork": bad_fork,
            "dup_run_id": bad_dup_run,
            "island": bad_island,
            "self_cycle": bad_cycle,
        }
        js_out = json.loads(subprocess.check_output(["node", "-e", js_harness], input=json.dumps(cases), text=True))
        self.assertTrue(js_out["valid"])
        for neg in ("bool_seq", "fork", "dup_run_id", "island", "self_cycle"):
            self.assertFalse(js_out[neg], f"JS verifyHashChain failed to reject {neg}")

    def test_rp6_14_teardown_audit_covers_control_plane_and_reports_unverified(self) -> None:
        class _Dummy:
            def __init__(self, data):
                self._data = data

            def __getattr__(self, name):
                if name == "get_paginator":
                    raise AttributeError(name)
                return lambda **_kw: self._data

        inv = collect_live_direct_inventory(
            "ap-south-1",
            "RestoreProof",
            ec2_client=_Dummy({}),
            lambda_client=_Dummy({"Functions": [{"FunctionName": "restoreproof-orchestrator-dev"}]}),
            sfn_client=_Dummy({"stateMachines": [{"name": "restoreproof-drill-dev", "stateMachineArn": "arn:sm"}]}),
            events_client=_Dummy({"Rules": [{"Name": "restoreproof-reaper-schedule"}]}),
            logs_client=_Dummy({"logGroups": [{"logGroupName": "/aws/lambda/restoreproof-orchestrator-dev"}]}),
            cw_client=_Dummy({"MetricAlarms": [{"AlarmName": "restoreproof-sfn-failed"}]}),
        )
        rep = evaluate_teardown_inventory(inv)
        self.assertTrue({
            "iam_roles",
            "iam_policies",
            "iam_instance_profiles",
            "iam_oidc_providers",
            "aws_budgets",
            "s3_buckets",
        }.issubset(set(rep["unverified_resource_classes"])))
        self.assertFalse(rep["teardown_clean"])
        self.assertIn("lambda_functions", rep["unexpected_orphans"])
        self.assertIn("sfn_state_machines", rep["unexpected_orphans"])

    def test_rp6_15_poll_counter_persists_across_multiple_iterations(self) -> None:
        class _PendingEC2:
            def describe_snapshots(self, **_kw):
                return {"Snapshots": [{"SnapshotId": "s1", "State": "pending"}]}

        state: dict = {"run_id": "run-1", "snapshot_result": {"snapshot_ids": ["s1"]}}
        for expected_count in (1, 2, 3):
            res = dispatch_action(
                {
                    "action": "check_snapshots",
                    "poll_state_key": "snapshot_poll",
                    "snapshot_result": state["snapshot_result"],
                    "payload": state,
                },
                _PendingEC2(),
                None,
                None,
                {},
            )
            self.assertEqual(res["poll_count"], expected_count)
            state["snapshot_poll"] = res

    def test_rp6_16_reaper_uses_describe_execution_input_rejects_candidates_and_handles_not_found(self) -> None:
        class _MismatchNameSFN:
            def list_executions(self, **_kw):
                return {"executions": [{"name": "uuid-exec-999", "executionArn": "arn:aws:states:ap-south-1:1:execution:rp:uuid-exec-999"}]}

            def describe_execution(self, executionArn: str):
                return {"input": json.dumps({"run_id": "rp-real-run-42"})}

        active = discover_active_run_ids(_MismatchNameSFN(), "arn:aws:states:ap-south-1:1:stateMachine:rp")
        self.assertIn("rp-real-run-42", active)
        self.assertNotIn("uuid-exec-999", active)

        with self.assertRaises(ValueError):
            reaper_handler({"candidates": []}, None)

        class _NotFoundEC2:
            def detach_volume(self, **_kw):
                raise RuntimeError("InvalidVolume.NotFound")

            def delete_volume(self, **_kw):
                raise RuntimeError("InvalidVolume.NotFound")

        res = execute_reap_plan(
            _NotFoundEC2(),
            {"to_delete": [{"id": "vol-gone", "resource_type": "restored_ebs_volume"}], "skipped": []},
        )
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["already_gone"], ["vol-gone"])


if __name__ == "__main__":
    unittest.main()
