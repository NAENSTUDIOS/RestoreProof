"""Unit tests for RestoreProof v6.1-RC1 AWS Control Plane, Orphan Reaper, ASL, and Teardown Auditor (zero AWS calls)."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lambdas import orphan_reaper
from lambdas.orchestrator import (
    build_create_snapshots_request,
    build_create_volume_request,
    build_evidence_manifest,
    build_ssm_validation_command,
    build_validator_launch_request,
    dispatch_action,
    evaluate_snapshot_poll,
    extract_cleanup_targets,
    parse_snapshot_set,
    parse_ssm_compact_result,
)
from lambdas.orphan_reaper import (
    discover_active_run_ids,
    discover_live_candidates,
    evaluate_candidates,
    lambda_handler as reaper_handler,
)
from scripts.teardown_audit import (
    ALL_RESOURCE_CLASSES,
    build_ami_deregister_request,
    collect_live_direct_inventory,
    evaluate_teardown_inventory,
    subtract_inventory_baseline,
    main as teardown_main,
)
from scripts.verify_evidence import verify_manifest_dict

ROOT = Path(__file__).resolve().parents[1]


def _valid_ssm_payload(run_id: str = "run-1", expected_wm: int = 200, recovered_wm: int = 250) -> dict:
    return {
        "schema_version": "restoreproof.ssm_result.v1",
        "status": "PASS",
        "run_id": run_id,
        "expected_watermark": expected_wm,
        "recovered_watermark": recovered_wm,
        "recovered_row_count": recovered_wm,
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
        "log_s3_key": f"ssm-logs/{run_id}/validation.log",
        "evidence_provenance": "aws_cleanroom_ssm_validator",
        "pg_crash_recovery_seconds": 4.0,
        "validation_scan_seconds": 6.0,
    }


class _FakeEC2:
    def __init__(self, *, cleanup_verified: bool = True, retain_root_volume: bool = False) -> None:
        self.terminated: list[str] = []
        self.detached: list[str] = []
        self.deleted_vols: list[str] = []
        self.deleted_snaps: list[str] = []
        self.attached: list[tuple[str, str, str]] = []
        self._vol_counter = 0
        self.cleanup_verified = cleanup_verified
        self.retain_root_volume = retain_root_volume
        self.volumes_attached = False

    def create_snapshots(self, **_kwargs):
        start_time = datetime.now(timezone.utc)
        return {
            "Snapshots": [
                {"SnapshotId": "snap-pgdata1", "VolumeId": "vol-src-data", "State": "pending", "StartTime": start_time, "Tags": [{"Key": "VolumeRole", "Value": "pgdata"}]},
                {"SnapshotId": "snap-pgwal1", "VolumeId": "vol-src-wal", "State": "pending", "StartTime": start_time, "Tags": [{"Key": "VolumeRole", "Value": "pgwal"}]},
            ]
        }

    def describe_snapshots(self, **kwargs):
        if kwargs.get("SnapshotIds") and self.deleted_snaps and self.cleanup_verified:
            return {"Snapshots": []}
        now = datetime.now(timezone.utc) - timedelta(hours=3)
        return {
            "Snapshots": [
                {
                    "SnapshotId": "snap-pgdata1",
                    "State": "completed",
                    "StartTime": now,
                    "Tags": [
                        {"Key": "Project", "Value": "RestoreProof"},
                        {"Key": "OwnerLayer", "Value": "RestoreProofWorkflow"},
                        {"Key": "RunId", "Value": "run-old"},
                    ],
                },
                {
                    "SnapshotId": "snap-pgwal1",
                    "State": "completed",
                    "StartTime": now,
                    "Tags": [
                        {"Key": "Project", "Value": "RestoreProof"},
                        {"Key": "OwnerLayer", "Value": "RestoreProofWorkflow"},
                        {"Key": "RunId", "Value": "run-old"},
                    ],
                },
            ]
        }

    def run_instances(self, **_kwargs):
        return {
            "Instances": [
                {
                    "InstanceId": "i-cleanroom1",
                    "RootDeviceName": "/dev/xvda",
                    "BlockDeviceMappings": [{"DeviceName": "/dev/xvda", "Ebs": {"VolumeId": "vol-val-root-1"}}],
                }
            ]
        }

    def create_volume(self, **_kwargs):
        self._vol_counter += 1
        return {"VolumeId": f"vol-restored-{self._vol_counter}"}

    def attach_volume(self, VolumeId: str, InstanceId: str, Device: str):
        self.attached.append((VolumeId, InstanceId, Device))
        self.volumes_attached = True

    def terminate_instances(self, InstanceIds: list[str]):
        self.terminated.extend(InstanceIds)

    def detach_volume(self, VolumeId: str, **_kwargs):
        self.detached.append(VolumeId)

    def delete_volume(self, VolumeId: str):
        self.deleted_vols.append(VolumeId)

    def delete_snapshot(self, SnapshotId: str):
        self.deleted_snaps.append(SnapshotId)

    def describe_instances(self, **kwargs):
        if kwargs.get("InstanceIds"):
            state = "terminated" if (self.terminated and self.cleanup_verified) else "running"
            return {
                "Reservations": [
                    {
                        "Instances": [
                            {
                                "InstanceId": "i-cleanroom1",
                                "State": {"Name": state},
                                "RootDeviceName": "/dev/xvda",
                                "BlockDeviceMappings": [
                                    {"DeviceName": "/dev/xvda", "Ebs": {"VolumeId": "vol-val-root-1"}}
                                ],
                            }
                        ]
                    }
                ]
            }
        return {"Reservations": []}

    def describe_volumes(self, **kwargs):
        if kwargs.get("VolumeIds"):
            vols = []
            for vid in kwargs["VolumeIds"]:
                if vid == "vol-val-root-1":
                    if self.terminated and self.cleanup_verified and not self.retain_root_volume:
                        continue
                    vols.append({"VolumeId": vid, "State": "available" if self.terminated else "in-use"})
                else:
                    if self.deleted_vols and self.cleanup_verified:
                        continue
                    vstate = "in-use" if self.volumes_attached else "available"
                    vols.append({"VolumeId": vid, "State": vstate})
            return {"Volumes": vols}
        return {"Volumes": []}


class _FakeSSM:
    def describe_instance_information(self, **_kwargs):
        return {"InstanceInformationList": [{"InstanceId": "i-cleanroom1", "PingStatus": "Online"}]}

    def send_command(self, **_kwargs):
        return {"Command": {"CommandId": "cmd-123"}}

    def get_command_invocation(self, **_kwargs):
        return {
            "Status": "Success",
            "StandardOutputContent": json.dumps(_valid_ssm_payload("run-1", 200, 250)),
            "StandardErrorContent": "",
        }


class _FakeS3:
    def __init__(self, *, log_length: int = 1024) -> None:
        self.puts: list[dict] = []
        self.heads: list[dict] = []
        self.store: dict[str, bytes] = {}
        self.log_length = log_length

    def head_object(self, **kwargs):
        self.heads.append(kwargs)
        return {"ContentLength": self.log_length}

    def get_object(self, **kwargs):
        import io
        key = kwargs["Key"]
        if key not in self.store:
            raise KeyError(f"NoSuchKey: {key}")
        return {"Body": io.BytesIO(self.store[key]), "VersionId": "v-fake-001", "ETag": '"fake-etag"'}

    def put_object(self, **kwargs):
        self.puts.append(kwargs)
        body = kwargs.get("Body", b"")
        self.store[kwargs["Key"]] = body if isinstance(body, (bytes, bytearray)) else str(body).encode("utf-8")
        return {"VersionId": "v-fake-001"}

    def get_object_retention(self, **_kwargs):
        return {"Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": "2099-01-01T00:00:00Z"}}


class _FakeSFN:
    def __init__(self, active_run_ids: list[str]) -> None:
        self._active = active_run_ids

    def list_executions(self, **_kwargs):
        return {"executions": [{"name": f"exec-{idx}", "executionArn": f"arn:exec:{rid}"} for idx, rid in enumerate(self._active)]}

    def describe_execution(self, executionArn: str):
        rid = executionArn.split(":")[-1]
        return {"input": json.dumps({"run_id": rid}), "status": "FAILED"}


class TestRestoreProofControlPlane(unittest.TestCase):
    def test_create_snapshots_excludes_boot_and_rejects_unimplemented_quiesced_mode(self) -> None:
        req = build_create_snapshots_request("i-source123", "run-01", "CRASH_CONSISTENT")
        self.assertTrue(req["InstanceSpecification"]["ExcludeBootVolume"])
        self.assertEqual(req["CopyTagsFromSource"], "volume")
        with self.assertRaises(ValueError):
            build_create_snapshots_request("i-source123", "run-01", "QUIESCED")
        self.assertNotIn("ExcludeDataVolumeIds", req["InstanceSpecification"])

    def test_validator_launch_forces_standard_cpu_credits_and_no_public_ip(self) -> None:
        req = build_validator_launch_request(
            ami_id="ami-123",
            subnet_id="subnet-priv",
            security_group_id="sg-val",
            instance_profile_name="rp-prof",
            run_id="run-02",
        )
        self.assertEqual(req["CreditSpecification"]["CpuCredits"], "standard")
        self.assertFalse(req["NetworkInterfaces"][0]["AssociatePublicIpAddress"])
        self.assertEqual(req["MetadataOptions"]["HttpTokens"], "required")

    def test_ssm_command_configures_s3_offload_and_enforces_24kb_guard(self) -> None:
        cmd = build_ssm_validation_command("i-val1", "run-03", "vol-data", "vol-wal", "rp-evidence", 200)
        self.assertEqual(cmd["OutputS3BucketName"], "rp-evidence")
        self.assertEqual(cmd["OutputS3KeyPrefix"], "ssm-logs/run-03")
        self.assertIn("--evidence-bucket rp-evidence", cmd["Parameters"]["commands"][0])
        with self.assertRaises(ValueError):
            parse_ssm_compact_result("x" * 24000, "")
        parsed = parse_ssm_compact_result(
            json.dumps(_valid_ssm_payload("run-03", 200, 200)),
            "",
            expected_run_id="run-03",
            expected_watermark=200,
        )
        self.assertEqual(parsed["status"], "PASS")

    def test_evidence_manifest_uses_strict_v1_schema_and_passes_offline_verifier(self) -> None:
        m_pass = build_evidence_manifest(
            run_id="run-04",
            snapshot_mode="CRASH_CONSISTENT",
            rto_started_at="2026-12-24T00:00:00Z",
            rto_completed_at="2026-12-24T00:04:10Z",
            rto_seconds=250.0,
            expected_watermark=200,
            recovered_watermark=200,
            checksum_status="PASS",
            cleanup_status="VERIFIED_ZERO_ORPHANS",
            pg_is_in_recovery_final=False,
            cluster_state_post_shutdown="shut down",
            data_page_checksum_version=1,
            pg_checksums_exit_code=0,
            pg_checksums_bad_checksums=0,
            amcheck_bt_errors=0,
            amcheck_heapam_rows=0,
            contiguous_rows_verified=True,
            payload_hashes_verified=True,
            payload_hash_mismatch_count=0,
            amcheck_status="PASS",
            log_s3_verified=True,
        )
        self.assertEqual(m_pass["schema_version"], "restoreproof.evidence.v1")
        self.assertEqual(m_pass["verdict"], "PASS")
        self.assertEqual(len(m_pass["evidence_sha256"]), 64)
        self.assertEqual(m_pass["evidence_sha256"], m_pass["manifest_sha256"])
        verified = verify_manifest_dict(m_pass)
        self.assertEqual(verified["status"], "VERIFIED_PASS")
        self.assertEqual(verified["exit_code"], 0)

        m_fail = build_evidence_manifest(
            run_id="run-05",
            snapshot_mode="CRASH_CONSISTENT",
            rto_started_at="2026-12-24T00:00:00Z",
            rto_completed_at="2026-12-24T00:04:10Z",
            rto_seconds=250.0,
            expected_watermark=200,
            recovered_watermark=199,
            checksum_status="PASS",
            cleanup_status="VERIFIED_ZERO_ORPHANS",
            pg_is_in_recovery_final=False,
            cluster_state_post_shutdown="shut down",
            data_page_checksum_version=1,
            pg_checksums_exit_code=0,
            pg_checksums_bad_checksums=0,
            amcheck_bt_errors=0,
            amcheck_heapam_rows=0,
            contiguous_rows_verified=True,
            payload_hashes_verified=True,
            payload_hash_mismatch_count=0,
            amcheck_status="PASS",
            log_s3_verified=True,
        )
        self.assertEqual(m_fail["verdict"], "FAIL")

    def test_orphan_reaper_protects_active_runs_and_classifies_root_volumes(self) -> None:
        candidates = [
            {"id": "i-src", "resource_type": "cleanroom_validator_instance", "tags": {"Project": "RestoreProof", "OwnerLayer": "RestoreProofWorkflow", "Role": "SourceWorkload", "RunId": "r1"}, "age_minutes": 999},
            {"id": "bkt-ev", "resource_type": "s3_bucket", "tags": {"Project": "RestoreProof", "OwnerLayer": "RestoreProofWorkflow", "RunId": "r1"}, "age_minutes": 999},
            {"id": "i-active", "resource_type": "cleanroom_validator_instance", "tags": {"Project": "RestoreProof", "OwnerLayer": "RestoreProofWorkflow", "Role": "CleanroomValidator", "RunId": "r-live"}, "age_minutes": 300},
            {"id": "i-stale", "resource_type": "cleanroom_validator_instance", "tags": {"Project": "RestoreProof", "OwnerLayer": "RestoreProofWorkflow", "Role": "CleanroomValidator", "RunId": "r3"}, "age_minutes": 180},
            {"id": "vol-root", "resource_type": "validator_root_volume", "tags": {"Project": "RestoreProof", "OwnerLayer": "RestoreProofWorkflow", "Role": "CleanroomValidatorRoot", "RunId": "r3"}, "age_minutes": 180},
            {"id": "snap-stale", "resource_type": "ephemeral_drill_snapshot", "tags": {"Project": "RestoreProof", "OwnerLayer": "RestoreProofWorkflow", "RunId": "r3"}, "age_minutes": 180},
        ]
        now = datetime.now(timezone.utc)
        old = now - timedelta(hours=3)
        terminal_arn = "arn:aws:states:ap-south-1:123456789012:execution:rp:run3"
        terminal_lease = orphan_reaper.build_run_lease_record(
            "r3", "TERMINAL_FAILURE", execution_arn=terminal_arn, lease_ttl_seconds=60, now_utc=old
        )
        plan = evaluate_candidates(
            candidates, stale_threshold_minutes=120.0, active_run_ids={"r-live"},
            run_leases={"r3": terminal_lease}, now_utc=now,
            verified_non_running_execution_arns={terminal_arn},
        )
        self.assertEqual([c["id"] for c in plan["to_delete"]], ["i-stale", "vol-root", "snap-stale"])
        self.assertEqual(len(plan["skipped"]), 3)
        self.assertIn("r-live", discover_active_run_ids(_FakeSFN(["r-live"]), "arn:aws:states:ap-south-1:123:stateMachine:rp"))

        class _RootVolEC2(_FakeEC2):
            def describe_volumes(self, **_kwargs):
                return {
                    "Volumes": [
                        {
                            "VolumeId": "vol-root-1",
                            "State": "available",
                            "CreateTime": datetime.now(timezone.utc) - timedelta(hours=3),
                            "Tags": [
                                {"Key": "Project", "Value": "RestoreProof"},
                                {"Key": "OwnerLayer", "Value": "RestoreProofWorkflow"},
                                {"Key": "Role", "Value": "CleanroomValidatorRoot"},
                                {"Key": "RunId", "Value": "run-old"},
                            ],
                        }
                    ]
                }

        live_cands = discover_live_candidates(_RootVolEC2(), datetime.now(timezone.utc))
        root_cand = next(c for c in live_cands if c["id"] == "vol-root-1")
        self.assertEqual(root_cand["resource_type"], "validator_root_volume")

    def test_orphan_reaper_live_eventbridge_discovery_and_execution(self) -> None:
        import io, os
        ec2 = _FakeEC2()

        class _LeaseS3:
            def list_objects_v2(self, **_kwargs):
                return {"IsTruncated": False, "Contents": [{"Key": "leases/run-old.json"}]}

            def get_object(self, **_kwargs):
                return {"Body": io.BytesIO(json.dumps(orphan_reaper.build_run_lease_record(
                    "run-old", "TERMINAL_FAILURE",
                    execution_arn="arn:aws:states:ap-south-1:123456789012:execution:rp:run-old",
                    lease_ttl_seconds=60,
                    now_utc=datetime.now(timezone.utc) - timedelta(hours=3),
                )).encode())}

        os.environ["LEASE_BUCKET"] = "rp-ev"
        os.environ["STATE_MACHINE_ARN"] = "arn:aws:states:ap-south-1:123456789012:stateMachine:rp"
        try:
            res = reaper_handler({}, None, ec2_client=ec2, sfn_client=_FakeSFN([]), s3_client=_LeaseS3())
        finally:
            os.environ.pop("LEASE_BUCKET", None)
            os.environ.pop("STATE_MACHINE_ARN", None)
        self.assertEqual(res["to_delete_count"], 2)
        self.assertEqual(sorted(ec2.deleted_snaps), ["snap-pgdata1", "snap-pgwal1"])

    def test_step_functions_asl_is_fully_async_with_cleanup_verification(self) -> None:
        asl = json.loads((ROOT / "statemachine" / "restoreproof_drill.asl.json").read_text(encoding="utf-8"))
        cleanup_fail = asl["States"]["CleanupCleanroomOnFailure"]
        self.assertEqual(cleanup_fail["Parameters"]["payload.$"], "$")
        for required_state in (
            "CreateMultiVolumeSnapshots",
            "CheckSnapshotStatus",
            "LaunchCleanroomValidator",
            "PollCleanroomReady",
            "AttachCleanroomVolumes",
            "PollSsmReady",
            "StartCleanroomValidation",
            "PollCleanroomValidation",
            "CleanupCleanroomOnSuccess",
            "VerifyCleanupComplete",
            "WriteImmutableEvidence",
            "VerifyFailureCleanupComplete",
        ):
            self.assertIn(required_state, asl["States"], required_state)
            self.assertLessEqual(asl["States"][required_state]["TimeoutSeconds"], 60)

    def test_orchestrator_end_to_end_all_async_actions_and_verified_cleanup(self) -> None:
        ec2, ssm, s3 = _FakeEC2(), _FakeSSM(), _FakeS3()
        execution_arn = "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:run-1"
        env = {
            "AVAILABILITY_ZONE": "ap-south-1a",
            "VALIDATOR_AMI_ID": "ami-123",
            "CLEANROOM_SUBNET_ID": "subnet-1",
            "CLEANROOM_SG_ID": "sg-1",
            "VALIDATOR_PROFILE_NAME": "prof-1",
            "EVIDENCE_BUCKET": "rp-ev",
        }
        early_targets = extract_cleanup_targets({"reason": "CLEANUP_FAILURE", "payload": {"run_id": "run-early"}})
        self.assertIsNone(early_targets["validator_instance_id"])
        self.assertEqual(early_targets["volume_ids"], [])

        snap_res = dispatch_action(
            {"action": "create_snapshots", "run_id": "run-1", "execution_arn": execution_arn, "source_instance_id": "i-src", "snapshot_mode": "CRASH_CONSISTENT"},
            ec2, ssm, s3, env,
        )
        poll_snap = dispatch_action({"action": "check_snapshots", "run_id": "run-1", "snapshot_result": snap_res}, ec2, ssm, s3, env)
        self.assertEqual(poll_snap["state"], "COMPLETED")

        cr_res = dispatch_action({"action": "launch_cleanroom", "run_id": "run-1", "execution_arn": execution_arn, "snapshot_result": snap_res}, ec2, ssm, s3, env)
        self.assertEqual(len(ec2.attached), 0)
        self.assertEqual(cr_res["pgdata_volume_id"], "vol-restored-1")
        self.assertEqual(cr_res["validator_root_volume_id"], "vol-val-root-1")

        ready_res = dispatch_action({"action": "poll_cleanroom_ready", "run_id": "run-1", "cleanroom_result": cr_res}, ec2, ssm, s3, env)
        self.assertTrue(ready_res["ready"])

        att_res = dispatch_action({"action": "attach_cleanroom_volumes", "run_id": "run-1", "cleanroom_result": cr_res}, ec2, ssm, s3, env)
        self.assertTrue(att_res["attached_requested"])
        self.assertEqual(len(ec2.attached), 2)

        ssm_ready = dispatch_action({"action": "poll_ssm_ready", "run_id": "run-1", "cleanroom_result": cr_res}, ec2, ssm, s3, env)
        self.assertTrue(ssm_ready["ready"])
        self.assertTrue(ssm_ready["ssm_online"])

        val_disp = dispatch_action(
            {"action": "start_validation", "run_id": "run-1", "cleanroom_result": cr_res, "expected_watermark": 200},
            ec2, ssm, s3, env,
        )
        val_res = dispatch_action(
            {
                "action": "poll_validation",
                "run_id": "run-1",
                "expected_watermark": 200,
                "cleanroom_result": cr_res,
                "validation_dispatch": val_disp,
            },
            ec2, ssm, s3, env,
        )
        self.assertEqual(val_res["invocation_status"], "Success")
        self.assertTrue(val_res["diagnostic_log_s3_verified"])
        self.assertEqual(len(s3.heads), 1)

        clean_res = dispatch_action(
            {"action": "cleanup_cleanroom", "execution_arn": execution_arn, "reason": "CLEANUP_SUCCESS", "payload": {"run_id": "run-1", "snapshot_result": snap_res, "cleanroom_result": cr_res}},
            ec2, ssm, s3, env,
        )
        verify_clean = dispatch_action(
            {"action": "verify_cleanup", "execution_arn": execution_arn, "payload": {"run_id": "run-1", "snapshot_result": snap_res, "cleanroom_result": cr_res, "cleanup_result": clean_res}},
            ec2, ssm, s3, env,
        )
        self.assertTrue(verify_clean["verified_zero_orphans"])
        self.assertEqual(verify_clean["cleanup_status"], "VERIFIED_ZERO_ORPHANS")
        self.assertIn("vol-val-root-1", verify_clean["tracked_volume_ids"])

        ev_res = dispatch_action(
            {
                "action": "write_evidence",
                "run_id": "run-1",
                "execution_arn": execution_arn,
                "snapshot_mode": "CRASH_CONSISTENT",
                "expected_watermark": 200,
                "snapshot_result": snap_res,
                "cleanroom_result": cr_res,
                "validation_result": val_res,
                "cleanup_result": clean_res,
                "cleanup_verification": verify_clean,
            },
            ec2, ssm, s3, env,
        )
        self.assertEqual(ev_res["verdict"], "PASS")
        run_puts = [p for p in s3.puts if p["Key"] == "runs/run-1/evidence_manifest.json"]
        lease_puts = [p for p in s3.puts if p["Key"] == "leases/run-1.json"]
        journal_puts = [p for p in s3.puts if p["Key"] == "journals/run-1/create_snapshots.json"]
        self.assertEqual(len(run_puts), 1)
        self.assertGreaterEqual(len(lease_puts), 4)
        self.assertGreaterEqual(len(journal_puts), 2)
        written_manifest = json.loads(run_puts[0]["Body"].decode("utf-8"))
        self.assertEqual(written_manifest["schema_version"], "restoreproof.evidence.v1")
        self.assertEqual(verify_manifest_dict(written_manifest)["status"], "VERIFIED_PASS")

    def test_snapshot_set_validation_requires_one_coordinated_distinct_data_wal_pair(self) -> None:
        start_time = datetime.now(timezone.utc)

        def valid_pair() -> list[dict]:
            return [
                {"SnapshotId": "snap-data", "VolumeId": "vol-data", "State": "pending", "StartTime": start_time, "Tags": [{"Key": "VolumeRole", "Value": "pgdata"}]},
                {"SnapshotId": "snap-wal", "VolumeId": "vol-wal", "State": "pending", "StartTime": start_time, "Tags": [{"Key": "VolumeRole", "Value": "pgwal"}]},
            ]

        valid_result = parse_snapshot_set({"Snapshots": valid_pair()})
        self.assertEqual(valid_result["pgdata_snapshot_id"], "snap-data")
        self.assertEqual(valid_result["pgwal_snapshot_id"], "snap-wal")
        self.assertEqual(set(valid_result["source_volume_map"]), {"vol-data", "vol-wal"})
        self.assertEqual(valid_result["snapshot_start_time"], start_time.strftime("%Y-%m-%dT%H:%M:%SZ"))

        with self.assertRaisesRegex(ValueError, "entered error state"):
            bad = valid_pair()
            bad[0]["State"] = "error"
            parse_snapshot_set({"Snapshots": bad})

        with self.assertRaisesRegex(ValueError, "cardinality"):
            parse_snapshot_set({"Snapshots": valid_pair()[:1]})

        with self.assertRaisesRegex(ValueError, "StartTime"):
            bad = valid_pair()
            bad[1]["StartTime"] = start_time + timedelta(seconds=1)
            parse_snapshot_set({"Snapshots": bad})

        with self.assertRaisesRegex(ValueError, "StartTime"):
            bad = valid_pair()
            del bad[0]["StartTime"]
            parse_snapshot_set({"Snapshots": bad})

        with self.assertRaisesRegex(ValueError, "source VolumeId"):
            bad = valid_pair()
            del bad[1]["VolumeId"]
            parse_snapshot_set({"Snapshots": bad})

        with self.assertRaisesRegex(ValueError, "Duplicate source VolumeId"):
            bad = valid_pair()
            bad[1]["VolumeId"] = bad[0]["VolumeId"]
            parse_snapshot_set({"Snapshots": bad})

        with self.assertRaisesRegex(ValueError, "Duplicate SnapshotId"):
            bad = valid_pair()
            bad[1]["SnapshotId"] = bad[0]["SnapshotId"]
            parse_snapshot_set({"Snapshots": bad})

        with self.assertRaisesRegex(ValueError, "unsupported state"):
            bad = valid_pair()
            bad[0]["State"] = "future-unknown-state"
            parse_snapshot_set({"Snapshots": bad})

        self.assertEqual(evaluate_snapshot_poll([{"SnapshotId": "s1", "State": "pending"}])["state"], "PENDING")
        self.assertEqual(build_create_volume_request("s1", "ap-south-1a", "r1", "pgdata")["VolumeType"], "gp3")

    def test_teardown_audit_pagination_eni_inventory_and_include_untagged(self) -> None:
        self.assertEqual(build_ami_deregister_request("ami-123")["DeleteAssociatedSnapshots"], True)

        class _PaginatedEC2:
            def __init__(self) -> None:
                self.captured_filters: list[list[dict]] = []

            def get_paginator(self, op_name: str):
                def _pages():
                    if op_name == "describe_network_interfaces":
                        return [
                            {"NetworkInterfaces": [{"NetworkInterfaceId": "eni-1"}]},
                            {"NetworkInterfaces": [{"NetworkInterfaceId": "eni-2"}]},
                        ]
                    return [{}]

                class _P:
                    def paginate(_self, **kwargs):
                        self.captured_filters.append(kwargs.get("Filters", []))
                        return iter(_pages())

                return _P()

            def describe_images(self, **_kwargs):
                return {"Images": []}

        fake_ec2 = _PaginatedEC2()
        inv = collect_live_direct_inventory("ap-south-1", "RestoreProof", ec2_client=fake_ec2, include_untagged=True)
        self.assertEqual(inv["network_interfaces"], ["eni-1", "eni-2"])
        self.assertFalse(any(f.get("Name") == "tag:Project" for fl in fake_ec2.captured_filters for f in fl))

        report = evaluate_teardown_inventory(
            {"ec2_instances": [], "network_interfaces": ["eni-orphan"], "s3_buckets": ["rp-ev"]},
            declared_exceptions={"rp-ev"},
        )
        self.assertFalse(report["teardown_clean"])
        self.assertEqual(report["unexpected_orphans"], {"network_interfaces": ["eni-orphan"]})
        self.assertIn("network_interfaces", report["queried_resource_classes"])
        self.assertIn("lambda_functions", report["unverified_resource_classes"])

        with tempfile.TemporaryDirectory() as tmp:
            clean_file = Path(tmp) / "clean.json"
            complete_inventory = {resource_type: [] for resource_type in ALL_RESOURCE_CLASSES}
            complete_inventory["s3_buckets"] = ["rp-ev"]
            clean_file.write_text(json.dumps(complete_inventory), encoding="utf-8")
            self.assertEqual(teardown_main(["--inventory-json", str(clean_file), "--declared-exception", "rp-ev"]), 0)
            dirty_file = Path(tmp) / "dirty.json"
            dirty_file.write_text(json.dumps({"network_interfaces": ["eni-leak"]}), encoding="utf-8")
            self.assertEqual(teardown_main(["--inventory-json", str(dirty_file)]), 2)

    def test_untagged_teardown_inventory_uses_complete_baseline_delta(self) -> None:
        baseline = {resource_type: [] for resource_type in ALL_RESOURCE_CLASSES}
        baseline["ec2_instances"] = ["i-preexisting"]
        current = {resource_type: list(ids) for resource_type, ids in baseline.items()}
        current["ec2_instances"] = ["i-preexisting", "i-new"]

        delta = subtract_inventory_baseline(current, baseline)
        self.assertEqual(set(delta), set(ALL_RESOURCE_CLASSES))
        self.assertEqual(delta["ec2_instances"], ["i-new"])
        self.assertTrue(all(ids == [] for key, ids in delta.items() if key != "ec2_instances"))

        incomplete = dict(baseline)
        incomplete.pop("iam_roles")
        with self.assertRaisesRegex(ValueError, "Baseline must contain exactly all"):
            subtract_inventory_baseline(current, incomplete)

        missing_current = dict(current)
        missing_current.pop("iam_roles")
        with self.assertRaisesRegex(ValueError, "Current inventory must contain exactly all"):
            subtract_inventory_baseline(missing_current, baseline)

        extra_current = dict(current)
        extra_current["untracked_resource_class"] = []
        with self.assertRaisesRegex(ValueError, "Current inventory must contain exactly all"):
            subtract_inventory_baseline(extra_current, baseline)

        duplicated = {resource_type: list(ids) for resource_type, ids in baseline.items()}
        duplicated["ec2_instances"] = ["i-preexisting", "i-preexisting"]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            subtract_inventory_baseline(current, duplicated)

        with tempfile.TemporaryDirectory() as tmp:
            baseline_file = Path(tmp) / "baseline.json"
            current_file = Path(tmp) / "current.json"
            baseline_file.write_text(json.dumps({key: [] for key in ALL_RESOURCE_CLASSES}), encoding="utf-8")
            current_clean = {key: [] for key in ALL_RESOURCE_CLASSES}
            current_file.write_text(json.dumps(current_clean), encoding="utf-8")
            self.assertEqual(
                teardown_main([
                    "--inventory-json", str(current_file),
                    "--include-untagged",
                    "--baseline-json", str(baseline_file),
                ]),
                0,
            )

            current_dirty = {key: [] for key in ALL_RESOURCE_CLASSES}
            current_dirty["network_interfaces"] = ["eni-new"]
            current_file.write_text(json.dumps(current_dirty), encoding="utf-8")
            self.assertEqual(
                teardown_main([
                    "--inventory-json", str(current_file),
                    "--include-untagged",
                    "--baseline-json", str(baseline_file),
                ]),
                2,
            )

        with tempfile.TemporaryDirectory() as tmp:
            incomplete_scope = Path(tmp) / "would-be-baseline.json"
            with self.assertRaises(SystemExit):
                teardown_main([
                    "--live",
                    "--save-inventory-json", str(incomplete_scope),
                ])
            self.assertFalse(incomplete_scope.exists())

        with tempfile.TemporaryDirectory() as tmp:
            existing_baseline = Path(tmp) / "baseline.json"
            existing_baseline.write_text("preserve-me", encoding="utf-8")
            with self.assertRaises(SystemExit):
                teardown_main([
                    "--live",
                    "--include-untagged",
                    "--save-inventory-json", str(existing_baseline),
                ])
            self.assertEqual(existing_baseline.read_text(encoding="utf-8"), "preserve-me")

    def test_teardown_inventory_covers_vpc_iam_budgets_s3_and_eventbridge_targets(self) -> None:
        class _PagedClient:
            def __init__(self, pages: dict[str, list[dict]]) -> None:
                self.pages = pages

            def get_paginator(self, operation: str):
                class _Paginator:
                    def paginate(_self, **_kwargs):
                        return iter(self.pages.get(operation, [{}]))
                return _Paginator()

        class _EC2(_PagedClient):
            def __init__(self) -> None:
                super().__init__({
                    "describe_instances": [{"Reservations": []}],
                    "describe_volumes": [{"Volumes": []}],
                    "describe_snapshots": [{"Snapshots": []}],
                    "describe_vpcs": [{"Vpcs": [{"VpcId": "vpc-rp", "IsDefault": False}]}],
                    "describe_subnets": [
                        {"Subnets": [{"SubnetId": "subnet-rp-1"}]},
                        {"Subnets": [{"SubnetId": "subnet-rp-2"}]},
                    ],
                    "describe_route_tables": [{"RouteTables": [{"RouteTableId": "rtb-rp", "Associations": [{"RouteTableAssociationId": "rtbassoc-rp"}]}]}],
                    "describe_internet_gateways": [{"InternetGateways": [{"InternetGatewayId": "igw-rp"}]}],
                    "describe_security_groups": [{"SecurityGroups": [{"GroupId": "sg-rp", "GroupName": "restoreproof"}, {"GroupId": "sg-default", "GroupName": "default"}]}],
                    "describe_security_group_rules": [{"SecurityGroupRules": [{"SecurityGroupRuleId": "sgr-rp-1"}]}],
                    "describe_network_acls": [{"NetworkAcls": [{"NetworkAclId": "acl-rp", "IsDefault": False}]}],
                    "describe_vpc_endpoints": [{"VpcEndpoints": []}],
                    "describe_nat_gateways": [{"NatGateways": []}],
                    "describe_addresses": [{"Addresses": []}],
                    "describe_images": [{"Images": []}],
                    "describe_network_interfaces": [{"NetworkInterfaces": []}],
                })

        class _Events(_PagedClient):
            def __init__(self) -> None:
                super().__init__({
                    "list_rules": [{"Rules": [{"Name": "RestoreProof-Reaper"}]}],
                    "list_targets_by_rule": [{"Targets": [{"Id": "reaper-target", "Arn": "arn:aws:lambda:ap-south-1:123456789012:function:RestoreProofReaper"}]}],
                })

        class _IAM(_PagedClient):
            def __init__(self) -> None:
                super().__init__({
                    "list_roles": [{"Roles": [{"RoleName": "RestoreProofRole", "Tags": []}, {"RoleName": "UnrelatedRole", "Tags": []}]}],
                    "list_policies": [{"Policies": [{"PolicyName": "RestoreProofPolicy", "Arn": "arn:aws:iam::123456789012:policy/RestoreProofPolicy"}]}],
                    "list_instance_profiles": [{"InstanceProfiles": [{"InstanceProfileName": "RestoreProofProfile"}]}],
                    "list_open_id_connect_providers": [{"OpenIDConnectProviderList": [{"Arn": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"}]}],
                })

        class _Lambda(_PagedClient):
            def __init__(self) -> None:
                super().__init__({"list_functions": [{"Functions": [{"FunctionName": "RestoreProofReaper"}]}]})

        class _SFN(_PagedClient):
            def __init__(self) -> None:
                super().__init__({"list_state_machines": [{"stateMachines": [{"name": "RestoreProofDrill", "stateMachineArn": "arn:aws:states:ap-south-1:123456789012:stateMachine:RestoreProofDrill"}]}]})

        class _Logs(_PagedClient):
            def __init__(self) -> None:
                super().__init__({"describe_log_groups": [{"logGroups": [{"logGroupName": "/aws/lambda/RestoreProofReaper"}]}]})

        class _CW(_PagedClient):
            def __init__(self) -> None:
                super().__init__({"describe_alarms": [{"MetricAlarms": [{"AlarmName": "RestoreProofAlarm"}]}]})

        class _Budgets(_PagedClient):
            def __init__(self) -> None:
                super().__init__({"describe_budgets": [{"Budgets": [{"BudgetName": "RestoreProofMonthly"}]}]})

        class _STS:
            def get_caller_identity(self) -> dict:
                return {"Account": "123456789012"}

        class _S3:
            def list_buckets(self) -> dict:
                return {"Buckets": [{"Name": "restoreproof-evidence"}, {"Name": "unrelated-bucket"}]}

            def get_bucket_location(self, Bucket: str) -> dict:
                return {"LocationConstraint": "ap-south-1" if Bucket == "restoreproof-evidence" else "us-east-1"}

            def get_bucket_tagging(self, Bucket: str) -> dict:
                return {"TagSet": [{"Key": "Project", "Value": "RestoreProof"}]}

        inventory = collect_live_direct_inventory(
            "ap-south-1",
            "RestoreProof",
            ec2_client=_EC2(),
            lambda_client=_Lambda(),
            sfn_client=_SFN(),
            events_client=_Events(),
            logs_client=_Logs(),
            cw_client=_CW(),
            iam_client=_IAM(),
            s3_client=_S3(),
            budgets_client=_Budgets(),
            sts_client=_STS(),
        )
        self.assertEqual(inventory["subnets"], ["subnet-rp-1", "subnet-rp-2"])
        self.assertEqual(inventory["route_tables"], ["rtb-rp"])
        self.assertEqual(inventory["route_table_associations"], ["rtbassoc-rp"])
        self.assertEqual(inventory["default_security_groups"], ["sg-default"])
        self.assertEqual(inventory["security_group_rules"], ["sgr-rp-1"])
        self.assertEqual(inventory["internet_gateways"], ["igw-rp"])
        self.assertEqual(inventory["security_groups"], ["sg-rp"])
        self.assertEqual(inventory["network_acls"], ["acl-rp"])
        self.assertEqual(inventory["eventbridge_targets"], [
            "RestoreProof-Reaper/reaper-target:arn:aws:lambda:ap-south-1:123456789012:function:RestoreProofReaper"
        ])
        self.assertEqual(inventory["iam_roles"], ["RestoreProofRole"])
        self.assertEqual(inventory["iam_policies"], ["arn:aws:iam::123456789012:policy/RestoreProofPolicy"])
        self.assertEqual(inventory["iam_instance_profiles"], ["RestoreProofProfile"])
        self.assertEqual(inventory["iam_oidc_providers"], ["arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"])
        self.assertEqual(inventory["aws_budgets"], ["RestoreProofMonthly"])
        self.assertEqual(inventory["s3_buckets"], ["restoreproof-evidence"])
        self.assertTrue(set(ALL_RESOURCE_CLASSES).issubset(inventory))

    def test_teardown_pagination_fallback_uses_next_token_and_rejects_token_cycles(self) -> None:
        from scripts.teardown_audit import _paginate

        class TokenClient:
            def __init__(self) -> None:
                self.calls = []

            def list_items(self, **kwargs):
                self.calls.append(dict(kwargs))
                token = kwargs.get("NextToken")
                if token is None:
                    return {"Items": ["one"], "NextToken": "page-2"}
                return {"Items": ["two"]}

        client = TokenClient()
        pages = _paginate(client, "list_items")
        self.assertEqual([p["Items"][0] for p in pages], ["one", "two"])
        self.assertEqual(client.calls, [{}, {"NextToken": "page-2"}])

        class CyclingClient:
            def list_items(self, **kwargs):
                return {"Items": [], "NextToken": "repeat"}

        with self.assertRaisesRegex(RuntimeError, "repeated pagination token"):
            _paginate(CyclingClient(), "list_items")

        class MarkerClient:
            def __init__(self) -> None:
                self.calls = []

            def list_items(self, **kwargs):
                self.calls.append(dict(kwargs))
                if "Marker" not in kwargs:
                    return {"Items": ["first"], "IsTruncated": True, "Marker": "marker-2"}
                return {"Items": ["second"], "IsTruncated": False}

        marker_client = MarkerClient()
        marker_pages = _paginate(marker_client, "list_items")
        self.assertEqual([p["Items"][0] for p in marker_pages], ["first", "second"])
        self.assertEqual(marker_client.calls, [{}, {"Marker": "marker-2"}])

        class TruncatedWithoutMarker:
            def list_items(self, **_kwargs):
                return {"Items": [], "IsTruncated": True}

        with self.assertRaisesRegex(RuntimeError, "IsTruncated=true without a continuation Marker"):
            _paginate(TruncatedWithoutMarker(), "list_items")

    def test_teardown_audit_is_not_clean_when_any_resource_class_is_unverified(self) -> None:
        report = evaluate_teardown_inventory({"ec2_instances": []})
        self.assertFalse(report["teardown_clean"])
        self.assertTrue(report["unverified_resource_classes"])

    def test_teardown_audit_propagates_vpc_inventory_api_errors(self) -> None:
        class _VpcFailureEC2:
            def get_paginator(self, op_name: str):
                class _P:
                    def paginate(_self, **_kwargs):
                        if op_name == "describe_vpcs":
                            raise RuntimeError("AccessDenied: describe_vpcs denied")
                        return iter([{}])
                return _P()

        with self.assertRaisesRegex(RuntimeError, "describe_vpcs denied"):
            collect_live_direct_inventory("ap-south-1", "RestoreProof", ec2_client=_VpcFailureEC2())

    def test_poll_validation_handles_invocation_does_not_exist(self) -> None:
        class RaceSsm:
            def get_command_invocation(self, **_kw):
                err = Exception("InvocationDoesNotExist")
                err.response = {"Error": {"Code": "InvocationDoesNotExist"}}
                raise err

        res = dispatch_action(
            {"action": "poll_validation", "validation_dispatch": {"command_id": "cmd-1", "instance_id": "i-1"}},
            ec2_client=None,
            ssm_client=RaceSsm(),
            s3_client=None,
            env={},
        )
        self.assertEqual(res["invocation_status"], "Pending")
        self.assertEqual(res["poll_count"], 1)


if __name__ == "__main__":
    unittest.main()
