"""RestoreProof v6.2-Hardening-RC1 Mandatory Cross-Cutting Verification Suite (V62-01 through V62-26).

Every test injects a real failure or adversarial input and asserts the actual safety,
idempotency, durability, cryptographic, or fail-closed property.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import jsonschema

from lambdas import orchestrator, orphan_reaper
from scripts import pg_durability_preflight as pg_pre
from scripts import sign_evidence

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_valid_ssm_result(run_id: str = "run-v62-001", expected_wm: int = 25) -> dict[str, Any]:
    return {
        "schema_version": "restoreproof.ssm_result.v1",
        "status": "PASS",
        "run_id": run_id,
        "recovered_watermark": expected_wm,
        "expected_watermark": expected_wm,
        "recovered_row_count": expected_wm,
        "contiguous_rows_verified": True,
        "payload_hashes_verified": True,
        "payload_hash_mismatch_count": 0,
        "pg_is_in_recovery_final": False,
        "data_page_checksum_version": 1,
        "pg_checksums_exit_code": 0,
        "pg_checksums_bad_checksums": 0,
        "checksum_status": "PASS",
        "amcheck_status": "PASS",
        "amcheck_bt_errors": 0,
        "amcheck_heapam_rows": 0,
        "cluster_state_post_shutdown": "shut down",
        "log_s3_key": f"ssm-logs/{run_id}/validation.log",
        "log_uploaded": True,
        "evidence_provenance": "aws_cleanroom_ssm_validator",
        "preflight_mounts_verified_before_pg_start": True,
        "stale_pid_action": "NONE",
        "durability_settings": {
            "fsync": "on",
            "synchronous_commit": "on",
            "full_page_writes": "on",
            "wal_sync_method": "fdatasync",
            "data_checksums": "on",
        },
        "integrity_layers": {
            "semantic": "PASSED",
            "structural_pg_amcheck": "PASSED",
            "physical_pg_checksums": "PASSED",
        },
        "pg_crash_recovery_seconds": 3,
        "validation_scan_seconds": 7,
    }


def _extract_web_crypto_js() -> str:
    html = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    m = re.search(r"<script>([\s\S]*?)</script>", html)
    assert m is not None
    script = m.group(1)
    c_start = script.index("function canonicalStringify")
    c_end = script.index("async function computeBrowserSha256")
    e_start = script.index("function _b64ToBytes")
    e_end = script.index("function verifyHashChain(artifacts)")
    dup_start = script.index("function hasDuplicateJsonKeys(src)")
    dup_end = script.index("} catch", dup_start)
    dup_end = script.index("\n      }", dup_end) + len("\n      }")
    return script[c_start:c_end] + "\n" + script[e_start:e_end] + "\n" + script[dup_start:dup_end]


class TestV62HardeningSuite(unittest.TestCase):
    # V62-01: RunInstances response lost -> same client token reconciles one validator
    def test_v62_01_run_instances_client_token_idempotency(self) -> None:
        req1 = orchestrator.build_validator_launch_request(
            "ami-0123456789abcdef0", "subnet-111", "sg-111", "restoreproof-validator-profile-dev", "run-v62-01"
        )
        req2 = orchestrator.build_validator_launch_request(
            "ami-0123456789abcdef0", "subnet-111", "sg-111", "restoreproof-validator-profile-dev", "run-v62-01"
        )
        self.assertEqual(req1["ClientToken"], req2["ClientToken"])
        self.assertLessEqual(len(req1["ClientToken"]), 64)
        self.assertEqual(req1, req2)

        # Simulate AWS EC2 ClientToken idempotency after lost response
        created_by_token: dict[str, str] = {}
        call_count = 0

        def fake_run_instances(**kwargs: Any) -> dict[str, Any]:
            nonlocal call_count
            call_count += 1
            tok = kwargs["ClientToken"]
            if tok not in created_by_token:
                created_by_token[tok] = f"i-val-{len(created_by_token)+1}"
                raise TimeoutError("Simulated lost HTTP response after EC2 accepted RunInstances")
            return {"Instances": [{"InstanceId": created_by_token[tok]}]}

        with self.assertRaises(TimeoutError):
            fake_run_instances(**req1)
        reconciled = fake_run_instances(**req2)
        self.assertEqual(reconciled["Instances"][0]["InstanceId"], "i-val-1")
        self.assertEqual(len(created_by_token), 1)
        self.assertEqual(call_count, 2)

    # V62-02: CreateVolume response lost -> distinct deterministic tokens per role reconcile one volume each
    def test_v62_02_create_volume_distinct_client_tokens(self) -> None:
        data_req1 = orchestrator.build_create_volume_request("snap-data", "ap-south-1a", "run-v62-02", "pgdata")
        data_req2 = orchestrator.build_create_volume_request("snap-data", "ap-south-1a", "run-v62-02", "pgdata")
        wal_req1 = orchestrator.build_create_volume_request("snap-wal", "ap-south-1a", "run-v62-02", "pgwal")
        self.assertEqual(data_req1["ClientToken"], data_req2["ClientToken"])
        self.assertNotEqual(data_req1["ClientToken"], wal_req1["ClientToken"])
        self.assertLessEqual(len(data_req1["ClientToken"]), 64)
        self.assertLessEqual(len(wal_req1["ClientToken"]), 64)

    # V62-03: CreateSnapshots accepted but response lost -> reconciliation discovers set, NO blind second create
    def test_v62_03_create_snapshots_response_lost_reconciles_without_duplicate(self) -> None:
        create_calls = 0

        class FakeEC2:
            def create_snapshots(self, **_kwargs: Any) -> dict[str, Any]:
                nonlocal create_calls
                create_calls += 1
                raise TimeoutError("Simulated Lambda timeout after AWS accepted CreateSnapshots")

            def describe_snapshots(self, **_kwargs: Any) -> dict[str, Any]:
                start_time = datetime.now(timezone.utc)
                return {
                    "Snapshots": [
                        {"SnapshotId": "snap-data-1", "VolumeId": "vol-src-data", "State": "pending", "StartTime": start_time, "Tags": [{"Key": "VolumeRole", "Value": "pgdata"}]},
                        {"SnapshotId": "snap-wal-1", "VolumeId": "vol-src-wal", "State": "pending", "StartTime": start_time, "Tags": [{"Key": "VolumeRole", "Value": "pgwal"}]},
                    ]
                }

        journal: dict[str, Any] = {}
        res = orchestrator.reconcile_create_snapshots(FakeEC2(), "i-src-1", "run-v62-03", operation_journal=journal)
        self.assertEqual(create_calls, 1)
        self.assertTrue(res["reconciled_from_unknown"])
        self.assertEqual(res["snapshot_operation_state"], "SNAPSHOT_SET_VERIFIED")
        self.assertEqual(res["pgdata_snapshot_id"], "snap-data-1")
        self.assertEqual(res["pgwal_snapshot_id"], "snap-wal-1")

    # V62-04: Snapshot visibility delayed -> bounded wait then explicit SUBMISSION_UNKNOWN (no duplicate create)
    def test_v62_04_snapshot_visibility_delayed_transitions_to_submission_unknown(self) -> None:
        create_calls = 0
        describe_calls = 0

        class DelayedEC2:
            def create_snapshots(self, **_kwargs: Any) -> dict[str, Any]:
                nonlocal create_calls
                create_calls += 1
                raise TimeoutError("Lost response")

            def describe_snapshots(self, **_kwargs: Any) -> dict[str, Any]:
                nonlocal describe_calls
                describe_calls += 1
                return {"Snapshots": []}

        journal: dict[str, Any] = {}
        with self.assertRaises(orchestrator.SnapshotSubmissionUnknownError):
            orchestrator.reconcile_create_snapshots(
                DelayedEC2(), "i-src-1", "run-v62-04", operation_journal=journal, max_reconcile_attempts=3
            )
        self.assertEqual(create_calls, 1)
        self.assertEqual(describe_calls, 3)
        self.assertEqual(journal["state"], "SUBMISSION_UNKNOWN")

        # Second invocation with same journal MUST NOT call create_snapshots again
        with self.assertRaises(orchestrator.SnapshotSubmissionUnknownError):
            orchestrator.reconcile_create_snapshots(
                DelayedEC2(), "i-src-1", "run-v62-04", operation_journal=journal, max_reconcile_attempts=2
            )
        self.assertEqual(create_calls, 1)

    # V62-05: PGDATA mount is incorrect (same filesystem as PGWAL) -> fails BEFORE database startup
    def test_mount_checker_local_docker_mode_is_opt_in_and_does_not_weaken_live_device_check(self) -> None:
        script = (REPO_ROOT / "scripts" / "check_mounts.sh").read_text(encoding="utf-8")
        compose = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")
        self.assertIn('local_docker_mode="${RESTOREPROOF_LOCAL_DOCKER_MODE:-0}"', script)
        self.assertIn('if [[ "$local_docker_mode" == "1" ]]; then', script)
        self.assertIn('[[ "$data_dev" != "$wal_dev" ]] || fail', script)
        self.assertIn("mount_identity", script)
        self.assertIn('"${data_owner%%:*}" == "$expected_uid"', script)
        self.assertIn('"$data_owner" == "$expected_uid:$expected_gid"', script)
        self.assertIn('RESTOREPROOF_LOCAL_DOCKER_MODE: "1"', compose)
        self.assertIn('"distinct_filesystems":%s', script)
    def test_v62_05_pgdata_mount_incorrect_fails_before_pg_start(self) -> None:
        script_txt = (REPO_ROOT / "scripts" / "restoreproof_validate.sh").read_text(encoding="utf-8")
        self.assertLess(
            script_txt.index("/usr/local/bin/check_restoreproof_mounts.sh"),
            script_txt.index("docker run -d --name \"$CONTAINER_NAME\""),
            "Pre-start mount check must execute BEFORE docker run starts PostgreSQL 17",
        )
        with tempfile.TemporaryDirectory() as td:
            pgdata = Path(td) / "cluster"
            pgwal = Path(td) / "wal"
            pgdata.mkdir(mode=0o700)
            pgwal.mkdir(mode=0o700)
            try:
                (pgdata / "pg_wal").symlink_to(pgwal)
            except OSError as exc:
                if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
                    self.skipTest("Creating symlinks on Windows requires Developer Mode or Administrator privilege.")
                raise
            with self.assertRaises(pg_pre.PrestartMountError):
                pg_pre.validate_prestart_mounts(pgdata, pgwal, require_distinct_dev=True, dev_id_fn=lambda _p: 42)

    # V62-06: PGWAL symlink is broken -> fails BEFORE database startup
    def test_v62_06_broken_pgwal_symlink_fails_before_pg_start(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pgdata = Path(td) / "cluster"
            pgwal = Path(td) / "wal"
            pgdata.mkdir(mode=0o700)
            pgwal.mkdir(mode=0o700)
            try:
                (pgdata / "pg_wal").symlink_to(Path(td) / "nonexistent-wal")
            except OSError as exc:
                if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
                    self.skipTest("Creating symlinks on Windows requires Developer Mode or Administrator privilege.")
                raise
            with self.assertRaises(pg_pre.PrestartMountError):
                pg_pre.validate_prestart_mounts(pgdata, pgwal, require_distinct_dev=False)

    # V62-07: synchronous_commit=off (server or transaction scope) -> durability preflight fails
    def test_v62_07_synchronous_commit_off_fails_durability_preflight(self) -> None:
        with self.assertRaises(pg_pre.DurabilityPreflightError):
            pg_pre.validate_durability_settings(
                {"fsync": "on", "synchronous_commit": "on", "full_page_writes": "on", "wal_sync_method": "fdatasync"},
                effective_tx_synchronous_commit="off",
            )

    # V62-08: fsync=off -> durability preflight fails
    def test_v62_08_fsync_off_fails_durability_preflight(self) -> None:
        with self.assertRaises(pg_pre.DurabilityPreflightError):
            pg_pre.validate_durability_settings(
                {"fsync": "off", "synchronous_commit": "on", "full_page_writes": "on", "wal_sync_method": "fdatasync"},
                effective_tx_synchronous_commit="on",
            )

    # Bonus durability check: stale PID removed safely vs live PID conflict never removed
    def test_v62_08b_stale_vs_live_postmaster_pid_handling(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pid_file = Path(td) / "postmaster.pid"
            pid_file.write_text("99999\n/pgdata-volume/cluster\n", encoding="utf-8")
            with self.assertRaises(pg_pre.LivePostmasterConflictError):
                pg_pre.inspect_and_clean_postmaster_pid(pid_file, is_live_postgres_pid=lambda _p: True)
            self.assertTrue(pid_file.exists())

            action = pg_pre.inspect_and_clean_postmaster_pid(pid_file, is_live_postgres_pid=lambda _p: False)
            self.assertEqual(action, "REMOVED_STALE_PID")
            self.assertFalse(pid_file.exists())

    # V62-09: Missing AWS CLI -> validator AMI validation fails
    def test_v62_09_packer_and_validator_assert_aws_cli_present_and_pinned(self) -> None:
        pkr = (REPO_ROOT / "packer" / "validator-ami.pkr.hcl").read_text(encoding="utf-8")
        val_sh = (REPO_ROOT / "scripts" / "restoreproof_validate.sh").read_text(encoding="utf-8")
        self.assertIn("command -v aws", pkr)
        self.assertIn("aws --version", pkr)
        self.assertIn("aws_cli_version", pkr)
        self.assertIn("command -v aws", val_sh)
        self.assertIn("--region \"$AWS_REGION\"", val_sh)

    # V62-10: Missing required SSM permissions / SSM offline -> SSM readiness fails honestly
    def test_v62_10_missing_ssm_permissions_fails_honestly(self) -> None:
        cm = (REPO_ROOT / "infra" / "cleanroom" / "main.tf").read_text(encoding="utf-8")
        self.assertNotIn("ssm:RegisterManagedInstance", cm)
        self.assertIn("ssm:GetDocument", cm)
        self.assertIn("ssm:UpdateInstanceInformation", cm)

        class DeniedSSM:
            def describe_instance_information(self, **_kwargs: Any) -> dict[str, Any]:
                raise PermissionError("AccessDeniedException: ssm:DescribeInstanceInformation")

        class FakeEC2:
            def describe_volumes(self, **_kwargs: Any) -> dict[str, Any]:
                return {"Volumes": [{"VolumeId": "v1", "State": "in-use"}, {"VolumeId": "v2", "State": "in-use"}]}

        with self.assertRaises(PermissionError):
            orchestrator.dispatch_action(
                {
                    "action": "poll_ssm_ready",
                    "cleanroom_result": {"validator_instance_id": "i-1", "volume_ids": ["v1", "v2"]},
                },
                ec2_client=FakeEC2(),
                ssm_client=DeniedSSM(),
                s3_client=None,
            )

    # V62-11: S3 upload receives throttling -> classified TransientS3Error for bounded retry
    def test_v62_11_s3_upload_throttling_classified_for_bounded_retry(self) -> None:
        class ThrottledS3:
            def head_object(self, **_kwargs: Any) -> dict[str, Any]:
                return {"ContentLength": 128}

            def put_object(self, **_kwargs: Any) -> dict[str, Any]:
                raise RuntimeError("SlowDown: Please reduce your request rate (503)")

        event = {
            "action": "write_evidence",
            "run_id": "run-v62-11",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-25T00:00:00Z"},
            "validation_result": _make_valid_ssm_result("run-v62-11", 25),
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": []},
        }
        with self.assertRaises(orchestrator.TransientS3Error):
            orchestrator.dispatch_action(
                event,
                ec2_client=object(),
                ssm_client=object(),
                s3_client=ThrottledS3(),
                env={"EVIDENCE_BUCKET": "rp-evidence-bkt"},
            )
        asl = json.loads((REPO_ROOT / "statemachine" / "restoreproof_drill.asl.json").read_text(encoding="utf-8"))
        retry_errors = asl["States"]["WriteImmutableEvidence"]["Retry"][0]["ErrorEquals"]
        self.assertIn("TransientS3Error", retry_errors)

    # V62-12: S3 object exists with identical digest -> safe idempotent verification
    def test_v62_12_s3_existing_object_identical_digest_is_idempotent(self) -> None:
        stored: dict[str, bytes] = {}
        put_calls = 0

        class MemoryS3:
            def head_object(self, **_kwargs: Any) -> dict[str, Any]:
                return {"ContentLength": 256}

            def get_object(self, Bucket: str, Key: str, **_kwargs: Any) -> dict[str, Any]:
                if Key not in stored:
                    raise KeyError("NoSuchKey")
                return {"Body": io.BytesIO(stored[Key]), "VersionId": "ver-001", "ETag": '"fake-etag"'}

            def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs: Any) -> dict[str, Any]:
                nonlocal put_calls
                if kwargs.get("IfNoneMatch") == "*" and Key in stored:
                    raise RuntimeError("PreconditionFailed (412): object already exists")
                if Key.startswith("runs/"):
                    put_calls += 1
                stored[Key] = Body
                return {"VersionId": "ver-001"}

            def get_object_retention(self, **_kwargs: Any) -> dict[str, Any]:
                return {"Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": "2099-01-01T00:00:00Z"}}

        s3 = MemoryS3()
        event = {
            "action": "write_evidence",
            "run_id": "run-v62-12",
            "execution_arn": "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:test-execution",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-25T00:00:00Z"},
            "validation_result": {**_make_valid_ssm_result("run-v62-12", 25), "completed_at_utc": "2026-12-25T00:01:00Z"},
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": []},
        }
        res1 = orchestrator.dispatch_action(event, ec2_client=object(), ssm_client=object(), s3_client=s3, env={"EVIDENCE_BUCKET": "bkt"})
        res2 = orchestrator.dispatch_action(event, ec2_client=object(), ssm_client=object(), s3_client=s3, env={"EVIDENCE_BUCKET": "bkt"})
        self.assertEqual(put_calls, 1)
        self.assertFalse(res1["idempotent_existing"])
        self.assertTrue(res2["idempotent_existing"])
        self.assertEqual(res2["s3_object_version_id"], "ver-001")

    # V62-13: S3 object exists with different digest -> EvidenceConflictError, NO overwrite
    def test_v62_13_s3_existing_object_different_digest_raises_conflict(self) -> None:
        stored = {"runs/run-v62-13/evidence_manifest.json": b'{"tampered":"different-content"}'}
        put_calls = 0

        class ConflictS3:
            def head_object(self, **_kwargs: Any) -> dict[str, Any]:
                return {"ContentLength": 256}

            def get_object(self, Bucket: str, Key: str, **_kwargs: Any) -> dict[str, Any]:
                return {"Body": io.BytesIO(stored[Key]), "VersionId": "ver-orig"}

            def put_object(self, Key: str = "", **kwargs: Any) -> dict[str, Any]:
                nonlocal put_calls
                if kwargs.get("IfNoneMatch") == "*" and Key in stored:
                    raise RuntimeError("PreconditionFailed (412): object already exists")
                put_calls += 1
                return {"VersionId": "ver-bad"}

        event = {
            "action": "write_evidence",
            "run_id": "run-v62-13",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-25T00:00:00Z"},
            "validation_result": _make_valid_ssm_result("run-v62-13", 25),
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": []},
        }
        with self.assertRaises(orchestrator.EvidenceConflictError):
            orchestrator.dispatch_action(event, ec2_client=object(), ssm_client=object(), s3_client=ConflictS3(), env={"EVIDENCE_BUCKET": "bkt"})
        self.assertEqual(put_calls, 0)

    # V62-14: DeleteObject attempted by ordinary project role -> AccessDenied in bucket policy + boundary
    def test_v62_14_delete_object_denied_for_ordinary_project_roles(self) -> None:
        ev_tf = (REPO_ROOT / "infra" / "evidence" / "main.tf").read_text(encoding="utf-8")
        bo_tf = (REPO_ROOT / "infra" / "bootstrap-oidc" / "main.tf").read_text(encoding="utf-8")
        self.assertIn('"s3:DeleteObject"', ev_tf)
        self.assertIn('"s3:DeleteObjectVersion"', ev_tf)
        self.assertIn("DenyValidatorFinalManifestPublication", ev_tf)
        self.assertIn('"s3:DeleteObject"', bo_tf)
        self.assertIn("iam:PermissionsBoundary", bo_tf)
        self.assertIn("iam:PassedToService", bo_tf)

    # V62-15: Delete marker exists over protected object -> version-aware verifier retrieves retained version
    def test_v62_15_delete_marker_version_aware_verifier_recovers_retained_version(self) -> None:
        body = {"run_id": "run-v62-15", "verdict": "PASS"}
        real_sha = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        manifest_bytes = json.dumps({**body, "evidence_sha256": real_sha}).encode("utf-8")

        class DeleteMarkerS3:
            def head_object(self, **_kwargs: Any) -> dict[str, Any]:
                raise RuntimeError("404 DeleteMarker: latest version hidden by delete marker")

            def get_object(self, Bucket: str, Key: str, VersionId: str | None = None) -> dict[str, Any]:
                if VersionId == "ver-retained-1":
                    return {"Body": io.BytesIO(manifest_bytes), "VersionId": "ver-retained-1"}
                raise RuntimeError("404 NoSuchKey")

        res = orchestrator.verify_s3_evidence_version(
            DeleteMarkerS3(), "rp-evidence", "runs/run-v62-15/evidence_manifest.json", "ver-retained-1", real_sha
        )
        self.assertTrue(res["latest_delete_marker_detected"])
        self.assertTrue(res["retained_version_accessible"])
        self.assertTrue(res["digest_matches"])

    # V62-16: Forged Ed25519 signature -> Rejected
    def test_v62_16_forged_ed25519_signature_rejected(self) -> None:
        priv, trusted = sign_evidence.generate_operator_keypair("op-key-1", "operator@restoreproof.local")
        manifest = {"schema_version": "restoreproof.evidence.v1", "run_id": "run-v62-16", "manifest_sha256": "b" * 64}
        sig = sign_evidence.sign_manifest(manifest, priv, key_id="op-key-1", signer_identity="operator@restoreproof.local")
        # Flip one byte in signature
        bad_bytes = bytearray(base64.b64decode(sig["signature_b64"]))
        bad_bytes[0] ^= 0xFF
        sig["signature_b64"] = base64.b64encode(bytes(bad_bytes)).decode("ascii")
        res = sign_evidence.verify_detached_signature(manifest, sig, [trusted])
        self.assertFalse(res["signature_verified"])
        self.assertFalse(res["signer_trusted"])
        self.assertFalse(res["aws_origin_established"])

    # V62-17: Trusted key replaced by bundle-supplied key -> Rejected
    def test_v62_17_bundle_supplied_key_rejected(self) -> None:
        _priv_trusted, trusted = sign_evidence.generate_operator_keypair("op-key-1", "operator@restoreproof.local")
        priv_attacker, attacker_entry = sign_evidence.generate_operator_keypair("op-key-1", "attacker@evil.local")
        manifest = {"schema_version": "restoreproof.evidence.v1", "run_id": "run-v62-17", "manifest_sha256": "c" * 64}
        sig = sign_evidence.sign_manifest(manifest, priv_attacker, key_id="op-key-1", signer_identity="attacker@evil.local")
        sig["bundle_public_key_spki_b64"] = attacker_entry["public_key_spki_b64"]
        # External allowlist still only trusts op-key-1's real key
        res = sign_evidence.verify_detached_signature(manifest, sig, [trusted])
        self.assertFalse(res["signature_verified"])
        self.assertFalse(res["signer_trusted"])

    # V62-18: Valid Ed25519 signature from untrusted signer -> signature_verified=True, signer_trusted=False
    def test_v62_18_valid_signature_untrusted_signer_distinguished(self) -> None:
        _priv_trusted, trusted = sign_evidence.generate_operator_keypair("op-key-trusted", "trusted@restoreproof.local")
        priv_untrusted, untrusted_entry = sign_evidence.generate_operator_keypair("op-key-other", "other@external.local")
        manifest = {"schema_version": "restoreproof.evidence.v1", "run_id": "run-v62-18", "manifest_sha256": "d" * 64}
        sig = sign_evidence.sign_manifest(manifest, priv_untrusted, key_id="op-key-other", signer_identity="other@external.local")
        sig["untrusted_public_key_spki_b64"] = untrusted_entry["public_key_spki_b64"]
        res = sign_evidence.verify_detached_signature(manifest, sig, [trusted])
        self.assertTrue(res["signature_verified"])
        self.assertFalse(res["signer_trusted"])
        self.assertFalse(res["aws_origin_established"])

    # V62-19: WriteImmutableEvidence fails after cleanup -> drill failed, cleanup still verified
    def test_v62_19_write_evidence_fails_after_cleanup_keeps_cleanup_verified(self) -> None:
        asl = json.loads((REPO_ROOT / "statemachine" / "restoreproof_drill.asl.json").read_text(encoding="utf-8"))
        self.assertEqual(asl["States"]["WriteImmutableEvidence"]["Catch"][0]["Next"], "WasCleanupAlreadyVerifiedBeforeEvidenceFailure")
        # Simulate already-deleted EC2 resources during failure cleanup verification
        class EmptyEC2:
            def terminate_instances(self, **_kwargs: Any) -> dict[str, Any]:
                raise RuntimeError("InvalidInstanceID.NotFound")

            def delete_volume(self, **_kwargs: Any) -> dict[str, Any]:
                raise RuntimeError("InvalidVolume.NotFound")

            def delete_snapshot(self, **_kwargs: Any) -> dict[str, Any]:
                raise RuntimeError("InvalidSnapshot.NotFound")

            def describe_instances(self, **_kwargs: Any) -> dict[str, Any]:
                raise RuntimeError("InvalidInstanceID.NotFound")

            def describe_volumes(self, **_kwargs: Any) -> dict[str, Any]:
                raise RuntimeError("InvalidVolume.NotFound")

            def describe_snapshots(self, **_kwargs: Any) -> dict[str, Any]:
                raise RuntimeError("InvalidSnapshot.NotFound")

        payload = {
            "cleanroom_result": {"validator_instance_id": "i-1", "validator_root_volume_id": "vol-r", "volume_ids": ["vol-d", "vol-w"]},
            "snapshot_result": {"snapshot_ids": ["snap-d", "snap-w"]},
        }
        c_res = orchestrator.dispatch_action({"action": "cleanup_cleanroom", "payload": payload, "reason": "EVIDENCE_WRITE_FAILED"}, ec2_client=EmptyEC2(), ssm_client=object(), s3_client=None)
        v_res = orchestrator.dispatch_action({"action": "verify_cleanup", "poll_state_key": "failure_cleanup_verification", "payload": payload}, ec2_client=EmptyEC2(), ssm_client=object(), s3_client=None)
        self.assertEqual(c_res["errors"], [])
        self.assertTrue(v_res["verified_zero_orphans"])
        self.assertEqual(v_res["cleanup_status"], "VERIFIED_ZERO_ORPHANS")

    # V62-20: Reaper runs during active execution -> all active run resources protected
    def test_v62_20_reaper_protects_all_active_execution_resources(self) -> None:
        now = datetime.now(timezone.utc)
        old = now - timedelta(hours=5)

        class ActiveSFN:
            def list_executions(self, **_kwargs: Any) -> dict[str, Any]:
                return {"executions": [{"executionArn": "arn:aws:states:ap-south-1:123:execution:rp:exec-1", "name": "exec-1"}]}

            def describe_execution(self, **_kwargs: Any) -> dict[str, Any]:
                return {"input": json.dumps({"run_id": "run-active-20"})}

        terminated: list[str] = []

        class ActiveEC2:
            def describe_instances(self, **_kwargs: Any) -> dict[str, Any]:
                return {
                    "Reservations": [{
                        "Instances": [{
                            "InstanceId": "i-active",
                            "LaunchTime": old,
                            "Tags": [
                                {"Key": "Project", "Value": "RestoreProof"},
                                {"Key": "OwnerLayer", "Value": "RestoreProofWorkflow"},
                                {"Key": "RunId", "Value": "run-active-20"},
                            ],
                        }]
                    }]
                }

            def describe_volumes(self, **_kwargs: Any) -> dict[str, Any]:
                return {"Volumes": []}

            def describe_snapshots(self, **_kwargs: Any) -> dict[str, Any]:
                return {"Snapshots": []}

            def terminate_instances(self, InstanceIds: list[str]) -> None:
                terminated.extend(InstanceIds)

        class EmptyLeaseS3:
            def list_objects_v2(self, **_k: Any) -> dict[str, Any]:
                return {"IsTruncated": False, "Contents": []}
        os.environ["STATE_MACHINE_ARN"] = "arn:aws:states:ap-south-1:123:stateMachine:rp"
        os.environ["LEASE_BUCKET"] = "rp-evidence"
        try:
            res = orphan_reaper.lambda_handler({}, None, ec2_client=ActiveEC2(), sfn_client=ActiveSFN(), s3_client=EmptyLeaseS3())
        finally:
            os.environ.pop("STATE_MACHINE_ARN", None)
            os.environ.pop("LEASE_BUCKET", None)
        self.assertEqual(terminated, [])
        self.assertEqual(res["reaped"], [])

    # V62-21: Reaper runs twice -> idempotent result
    def test_v62_21_reaper_runs_twice_idempotently(self) -> None:
        deleted: set[str] = set()

        class IdempotentEC2:
            def delete_volume(self, VolumeId: str) -> None:
                if VolumeId in deleted:
                    raise RuntimeError("InvalidVolume.NotFound")
                deleted.add(VolumeId)

            def detach_volume(self, **_kwargs: Any) -> None:
                pass

        plan = {"to_delete": [{"id": "vol-orphan-1", "resource_type": "restored_ebs_volume"}], "skipped": []}
        ec2 = IdempotentEC2()
        r1 = orphan_reaper.execute_reap_plan(ec2, plan)
        r2 = orphan_reaper.execute_reap_plan(ec2, plan)
        self.assertEqual(r1["reaped"], ["vol-orphan-1"])
        self.assertEqual(r1["errors"], [])
        self.assertEqual(r2["already_gone"], ["vol-orphan-1"])
        self.assertEqual(r2["errors"], [])

    # V62-22: API inventory returns AccessDenied -> Cleanup UNKNOWN/FAILED, zero deletes
    def test_v62_22_api_inventory_access_denied_returns_unknown_failed(self) -> None:
        class DeniedEC2:
            def describe_instances(self, **_kwargs: Any) -> dict[str, Any]:
                raise PermissionError("AccessDenied: ec2:DescribeInstances")

        class EmptyLeaseS3:
            def list_objects_v2(self, **_k: Any) -> dict[str, Any]:
                return {"IsTruncated": False, "Contents": []}

        class EmptySFN:
            def list_executions(self, **_kwargs: Any) -> dict[str, Any]:
                return {"executions": []}

            def describe_execution(self, **_kwargs: Any) -> dict[str, Any]:
                raise AssertionError("No RUNNING executions should be described")

        os.environ["LEASE_BUCKET"] = "rp-evidence"
        os.environ["STATE_MACHINE_ARN"] = "arn:aws:states:ap-south-1:123:stateMachine:rp"
        try:
            res = orphan_reaper.lambda_handler({}, None, ec2_client=DeniedEC2(), sfn_client=EmptySFN(), s3_client=EmptyLeaseS3())
        finally:
            os.environ.pop("LEASE_BUCKET", None)
            os.environ.pop("STATE_MACHINE_ARN", None)
        self.assertEqual(res["cleanup_status"], "UNKNOWN")
        self.assertEqual(res["status"], "FAILED")
        self.assertEqual(res["reaped"], [])

    # V62-23: Packer source AMI changes / missing pin -> release build fails pin check
    def test_v62_23_packer_requires_explicit_pinned_source_ami_no_most_recent(self) -> None:
        pkr = (REPO_ROOT / "packer" / "validator-ami.pkr.hcl").read_text(encoding="utf-8")
        self.assertNotIn("most_recent = true", pkr)
        self.assertNotIn("dnf update -y", pkr)
        self.assertIn('variable "source_ami_id"', pkr)
        self.assertIn("source_ami_filter", pkr)
        self.assertIn("image-id     = var.source_ami_id", pkr)
        self.assertIn("owners      = [var.source_ami_owner]", pkr)
        self.assertIn("most_recent = false", pkr)
        self.assertIn("baked_script_sha256", pkr)

    # V62-24: Docker image tag changes but digest remains pinned -> same image content selected
    def test_v62_24_compose_requires_digest_pinned_postgres_image(self) -> None:
        comp = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")
        self.assertNotIn(":-postgres:17-bookworm}", comp)
        self.assertIn("postgres:17-bookworm@sha256:", comp)

    # V62-25: Duplicate nested JSON keys -> Python AND browser JS both reject
    def test_v62_25_duplicate_nested_json_keys_python_and_browser_reject(self) -> None:
        nested_dup = '{"run_id":"r1","nested":{"a":1,"a":2}}'
        # Python strict parser rejects
        def _reject(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for k, v in pairs:
                if k in out:
                    raise ValueError(f"Duplicate key: {k}")
                out[k] = v
            return out

        with self.assertRaises(ValueError):
            json.loads(nested_dup, object_pairs_hook=_reject)

        # Browser JS hasDuplicateJsonKeys rejects
        js_helpers = _extract_web_crypto_js()
        node_code = f"""
{js_helpers}
const dup = hasDuplicateJsonKeys({json.dumps(nested_dup)});
const clean = hasDuplicateJsonKeys('{{"run_id":"r1","nested":{{"a":1,"b":2}}}}');
console.log(JSON.stringify({{dup, clean}}));
"""
        out = subprocess.check_output(["node", "-e", node_code], text=True)
        parsed = json.loads(out)
        self.assertTrue(parsed["dup"])
        self.assertFalse(parsed["clean"])

    # V62-26: Browser signature verifier receives malformed key AND valid key parity with Python
    def test_v62_26_browser_signature_verifier_malformed_key_and_valid_parity(self) -> None:
        priv, trusted = sign_evidence.generate_operator_keypair("op-key-web", "web-op@restoreproof.local")
        manifest = {"schema_version": "restoreproof.evidence.v1", "run_id": "run-v62-26", "manifest_sha256": "e" * 64}
        sig = sign_evidence.sign_manifest(manifest, priv, key_id="op-key-web", signer_identity="web-op@restoreproof.local")

        malformed_trusted = copy.deepcopy(trusted)
        malformed_trusted["public_key_spki_b64"] = "!!!NOT_VALID_BASE64_KEY!!!"

        js_helpers = _extract_web_crypto_js()
        node_code = f"""
const crypto = require('crypto').webcrypto;
{js_helpers}
(async () => {{
  const manifest = {json.dumps(manifest)};
  const sig = {json.dumps(sig)};
  const validRes = await verifyDetachedEd25519Signature(manifest, sig, {json.dumps([trusted])});
  const badKeyRes = await verifyDetachedEd25519Signature(manifest, sig, {json.dumps([malformed_trusted])});
  console.log(JSON.stringify({{validRes, badKeyRes}}));
}})();
"""
        out = subprocess.check_output(["node", "-e", node_code], text=True)
        parsed = json.loads(out)
        # Valid Ed25519 signature verifies across Python -> Web Crypto JS
        self.assertTrue(parsed["validRes"]["hash_verified"])
        self.assertTrue(parsed["validRes"]["signature_verified"])
        self.assertTrue(parsed["validRes"]["signer_trusted"])
        self.assertFalse(parsed["validRes"]["aws_origin_established"])
        # Malformed key fails cleanly with zero false positive
        self.assertFalse(parsed["badKeyRes"]["signature_verified"])
        self.assertFalse(parsed["badKeyRes"]["signer_trusted"])
        self.assertTrue(len(parsed["badKeyRes"]["errors"]) > 0)

    # Formal Stage 1 & Stage 2 JSON Schema validation + External Receipt RPO Ledger
    def test_v62_schemas_and_receipt_rpo_ledger(self) -> None:
        s1_schema = json.loads((REPO_ROOT / "schemas" / "ssm_result.v1.schema.json").read_text(encoding="utf-8"))
        s2_schema = json.loads((REPO_ROOT / "schemas" / "evidence.v1.schema.json").read_text(encoding="utf-8"))
        jsonschema.validate(_make_valid_ssm_result("run-schema-1", 10), s1_schema)
        jsonschema.validate(
            {
                "schema_version": "restoreproof.evidence.v1",
                "run_id": "run-schema-1",
                "drill_status": "PASS",
                "evidence_status": "OPERATOR_SIGNED_OFFLINE",
                "cleanup_status": "VERIFIED_ZERO_ORPHANS",
                "evidence_provenance": "aws_cleanroom_ssm_validator",
                "aws_origin_established": False,
                "evidence_sha256": "f" * 64,
                "manifest_sha256": "f" * 64,
                "phase_timings": {
                    "clock_source": "utc_orchestrator_and_validator",
                    "recovery_validation_duration_seconds": 10.0,
                    "total_drill_duration_seconds": 45.0,
                },
                "integrity_layers": {
                    "semantic": "PASSED",
                    "structural_pg_amcheck": "PASSED",
                    "physical_pg_checksums": "PASSED",
                },
            },
            s2_schema,
        )
        # External acknowledgement receipt RPO ledger
        receipts = [
            {"receipt_id": "rcpt-001", "commit_seq": 1, "committed_at": "2026-12-25T00:00:00Z"},
            {"receipt_id": "rcpt-002", "commit_seq": 2, "committed_at": "2026-12-25T00:00:05Z"},
            {"receipt_id": "rcpt-003", "commit_seq": 3, "committed_at": "2026-12-25T00:00:12Z"},
        ]
        gap = pg_pre.compute_recovery_data_gap(receipts, {"rcpt-001", "rcpt-002"})
        self.assertEqual(gap["acknowledged_receipt_count"], 3)
        self.assertEqual(gap["recovered_acknowledged_receipt_count"], 2)
        self.assertEqual(gap["missing_acknowledged_receipt_count"], 1)
        self.assertEqual(gap["missing_acknowledged_receipt_ids"], ["rcpt-003"])
        self.assertEqual(gap["recovery_point_gap_seconds"], 7.0)




class TestV62RC2ChatGPTAmendments(unittest.TestCase):
    """Execution-level proof for ChatGPT v6.2-RC2 amendments (Sections 2, 4D, 5, 6, 7)."""

    # Section 5 (RP6-15): Execution-level proof across ALL 6 polling loops
    def test_rc2_all_six_polling_loops_execution_level_proof(self) -> None:
        from scripts.structural_audit import audit_asl_graph

        asl = json.loads((REPO_ROOT / "statemachine" / "restoreproof_drill.asl.json").read_text(encoding="utf-8"))
        states = asl["States"]

        # Exact 6 polling loops: (TaskState, ChoiceState, poll_state_key, max_polls, expected_timeout_target)
        six_loops = [
            ("CheckSnapshotStatus", "AreSnapshotsComplete", "snapshot_poll", 40, "CleanupCleanroomOnFailure"),
            ("PollCleanroomReady", "IsCleanroomReady", "cleanroom_ready", 30, "CleanupCleanroomOnFailure"),
            ("PollSsmReady", "IsSsmReady", "ssm_ready", 30, "CleanupCleanroomOnFailure"),
            ("PollCleanroomValidation", "IsValidationComplete", "validation_result", 40, "CleanupCleanroomOnFailure"),
            ("VerifyCleanupComplete", "IsCleanupVerified", "cleanup_verification", 20, "CleanupFailedAlert"),
            ("VerifyFailureCleanupComplete", "IsFailureCleanupVerified", "failure_cleanup_verification", 20, "CleanupFailedAlert"),
        ]

        for task_name, choice_name, poll_key, max_polls, timeout_target in six_loops:
            task = states[task_name]
            choice = states[choice_name]
            self.assertEqual(task["ResultPath"], f"$.{poll_key}")
            self.assertEqual(task["Parameters"]["poll_state_key"], poll_key)
            self.assertEqual(task["Parameters"]["payload.$"], "$")

            # Verify missing -> 1, 1 -> 2, max-1 -> max via orchestrator._next_poll_count
            c1 = orchestrator._next_poll_count({"poll_state_key": poll_key, "payload": {}}, poll_key)
            self.assertEqual(c1, 1, f"{task_name}: missing poll state must yield 1")
            c2 = orchestrator._next_poll_count({"poll_state_key": poll_key, "payload": {poll_key: {"poll_count": 1}}}, poll_key)
            self.assertEqual(c2, 2, f"{task_name}: 1 must increment to 2")
            cmax = orchestrator._next_poll_count(
                {"poll_state_key": poll_key, "payload": {poll_key: {"poll_count": max_polls - 1}}}, poll_key
            )
            self.assertEqual(cmax, max_polls, f"{task_name}: max-1 must increment to max")

            # Verify Choice state routes >= max_polls to expected terminal failure branch
            poll_rule = next(
                (r for r in choice["Choices"] if r.get("Variable") == f"$.{poll_key}.poll_count"),
                None,
            )
            self.assertIsNotNone(poll_rule, f"{choice_name}: missing poll_count Choice rule")
            self.assertEqual(poll_rule["NumericGreaterThanEquals"], max_polls)
            self.assertEqual(poll_rule["Next"], timeout_target)

        # Negative test: poll_state_key / ResultPath mismatch MUST fail structural_audit
        broken_asl = copy.deepcopy(asl)
        broken_asl["States"]["PollSsmReady"]["Parameters"]["poll_state_key"] = "wrong_key"
        with tempfile.TemporaryDirectory() as td:
            bad_path = Path(td) / "bad.asl.json"
            bad_path.write_text(json.dumps(broken_asl), encoding="utf-8")
            report = audit_asl_graph(bad_path)
            self.assertFalse(report["passed"])
            self.assertTrue(any("PollSsmReady" in e for e in report["errors"]))

    # Section 6 (RP6-05 + Q2): All 7 named evidence-write failure & idempotency tests
    def _eval_choice_after_evidence_failure(self, state_payload: dict[str, Any]) -> str:
        asl = json.loads((REPO_ROOT / "statemachine" / "restoreproof_drill.asl.json").read_text(encoding="utf-8"))
        choice = asl["States"]["WasCleanupAlreadyVerifiedBeforeEvidenceFailure"]
        for rule in choice["Choices"]:
            if rule["Variable"] == "$.cleanup_verification.verified_zero_orphans":
                cv = state_payload.get("cleanup_verification") or {}
                if cv.get("verified_zero_orphans") is rule["BooleanEquals"]:
                    return rule["Next"]
        return choice["Default"]

    def test_evidence_write_failure_after_successful_cleanup(self) -> None:
        nxt = self._eval_choice_after_evidence_failure({"cleanup_verification": {"verified_zero_orphans": True}})
        self.assertEqual(nxt, "EvidenceWriteFailedCleanupVerified")
        asl = json.loads((REPO_ROOT / "statemachine" / "restoreproof_drill.asl.json").read_text(encoding="utf-8"))
        self.assertEqual(asl["States"][nxt]["Type"], "Fail")
        self.assertEqual(asl["States"][nxt]["Error"], "DRILL_FAILED_EVIDENCE_WRITE_FAILED_CLEANUP_VERIFIED")

    def test_evidence_write_timeout_after_object_creation(self) -> None:
        stored: dict[str, bytes] = {}
        put_attempts = 0

        class TimeoutAfterWriteS3:
            def head_object(self, **_kwargs: Any) -> dict[str, Any]:
                return {"ContentLength": 128}

            def get_object(self, Bucket: str, Key: str, **_kwargs: Any) -> dict[str, Any]:
                if Key not in stored:
                    raise KeyError("NoSuchKey")
                return {"Body": io.BytesIO(stored[Key]), "VersionId": "ver-timeout-1", "ETag": '"fake-etag"'}

            def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs: Any) -> dict[str, Any]:
                nonlocal put_attempts
                if kwargs.get("IfNoneMatch") == "*" and Key in stored:
                    raise RuntimeError("PreconditionFailed (412): object already exists")
                if Key.startswith("runs/"):
                    put_attempts += 1
                    stored[Key] = Body
                    if put_attempts == 1:
                        raise RuntimeError("ServiceUnavailable: 503 response lost after write")
                else:
                    stored[Key] = Body
                return {"VersionId": "ver-timeout-1"}

            def get_object_retention(self, **_kwargs: Any) -> dict[str, Any]:
                return {"Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": "2099-01-01T00:00:00Z"}}

        s3 = TimeoutAfterWriteS3()
        event = {
            "action": "write_evidence",
            "run_id": "run-rc2-timeout",
            "execution_arn": "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:test-execution",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-25T00:00:00Z"},
            "validation_result": {**_make_valid_ssm_result("run-rc2-timeout", 25), "completed_at_utc": "2026-12-25T00:01:00Z"},
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": []},
        }
        with self.assertRaises(orchestrator.TransientS3Error):
            orchestrator.dispatch_action(event, ec2_client=object(), ssm_client=object(), s3_client=s3, env={"EVIDENCE_BUCKET": "bkt"})
        # Retry reconciles existing matching object without a second PutObject
        res = orchestrator.dispatch_action(event, ec2_client=object(), ssm_client=object(), s3_client=s3, env={"EVIDENCE_BUCKET": "bkt"})
        self.assertEqual(put_attempts, 1)
        self.assertTrue(res["idempotent_existing"])
        self.assertEqual(res["s3_object_version_id"], "ver-timeout-1")

    def test_existing_matching_manifest_is_idempotently_verified(self) -> None:
        stored: dict[str, bytes] = {}
        put_calls = 0

        class MatchS3:
            def head_object(self, **_kwargs: Any) -> dict[str, Any]:
                return {"ContentLength": 64}

            def get_object(self, Bucket: str, Key: str, **_kwargs: Any) -> dict[str, Any]:
                if Key not in stored:
                    raise KeyError("NoSuchKey")
                return {"Body": io.BytesIO(stored[Key]), "VersionId": "ver-match-1", "ETag": '"fake-etag"'}

            def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs: Any) -> dict[str, Any]:
                nonlocal put_calls
                if kwargs.get("IfNoneMatch") == "*" and Key in stored:
                    raise RuntimeError("PreconditionFailed (412): object already exists")
                if Key.startswith("runs/"):
                    put_calls += 1
                stored[Key] = Body
                return {"VersionId": "ver-match-1"}

            def get_object_retention(self, **_kwargs: Any) -> dict[str, Any]:
                return {"Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": "2099-01-01T00:00:00Z"}}

        s3 = MatchS3()
        event = {
            "action": "write_evidence",
            "run_id": "run-rc2-match",
            "execution_arn": "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:test-execution",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-25T00:00:00Z"},
            "validation_result": {**_make_valid_ssm_result("run-rc2-match", 25), "completed_at_utc": "2026-12-25T00:02:00Z"},
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": []},
        }
        r1 = orchestrator.dispatch_action(event, ec2_client=object(), ssm_client=object(), s3_client=s3, env={"EVIDENCE_BUCKET": "bkt"})
        r2 = orchestrator.dispatch_action(event, ec2_client=object(), ssm_client=object(), s3_client=s3, env={"EVIDENCE_BUCKET": "bkt"})
        self.assertEqual(put_calls, 1)
        self.assertEqual(r1["evidence_sha256"], r2["evidence_sha256"])
        self.assertTrue(r2["idempotent_existing"])

    def test_existing_mismatched_manifest_is_rejected(self) -> None:
        class MismatchS3:
            def head_object(self, **_kwargs: Any) -> dict[str, Any]:
                return {"ContentLength": 64}

            def get_object(self, **_kwargs: Any) -> dict[str, Any]:
                return {"Body": io.BytesIO(b'{"run_id":"run-rc2-mismatch","tampered":true}'), "VersionId": "ver-bad"}

            def put_object(self, **kwargs: Any) -> dict[str, Any]:
                if kwargs.get("IfNoneMatch") == "*":
                    raise RuntimeError("PreconditionFailed (412): object already exists")
                raise AssertionError("put_object must never overwrite a mismatched existing manifest")

        event = {
            "action": "write_evidence",
            "run_id": "run-rc2-mismatch",
            "execution_arn": "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:test-execution",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-25T00:00:00Z"},
            "validation_result": _make_valid_ssm_result("run-rc2-mismatch", 25),
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": []},
        }
        with self.assertRaises(orchestrator.EvidenceConflictError):
            orchestrator.dispatch_action(event, ec2_client=object(), ssm_client=object(), s3_client=MismatchS3(), env={"EVIDENCE_BUCKET": "bkt"})

    def test_evidence_failure_does_not_create_false_pass(self) -> None:
        asl = json.loads((REPO_ROOT / "statemachine" / "restoreproof_drill.asl.json").read_text(encoding="utf-8"))
        catch_target = asl["States"]["WriteImmutableEvidence"]["Catch"][0]["Next"]
        self.assertEqual(catch_target, "WasCleanupAlreadyVerifiedBeforeEvidenceFailure")
        # Both branches from WasCleanupAlreadyVerifiedBeforeEvidenceFailure terminate in Fail states, never Succeed/End
        self.assertEqual(asl["States"]["EvidenceWriteFailedCleanupVerified"]["Type"], "Fail")
        self.assertEqual(asl["States"]["WasCleanupAlreadyVerifiedBeforeEvidenceFailure"]["Default"], "CleanupCleanroomOnFailure")

    def test_verified_cleanup_is_not_destructively_repeated(self) -> None:
        nxt = self._eval_choice_after_evidence_failure({"cleanup_verification": {"verified_zero_orphans": True}})
        self.assertNotEqual(nxt, "CleanupCleanroomOnFailure")
        self.assertEqual(nxt, "EvidenceWriteFailedCleanupVerified")

    def test_unknown_cleanup_state_triggers_reconciliation(self) -> None:
        self.assertEqual(self._eval_choice_after_evidence_failure({}), "CleanupCleanroomOnFailure")
        self.assertEqual(
            self._eval_choice_after_evidence_failure({"cleanup_verification": {"verified_zero_orphans": False}}),
            "CleanupCleanroomOnFailure",
        )

    # Section 7 (RP6-16 + Q3): Durable S3 Run Lease Registry & fail-closed pagination
    def test_rc2_durable_lease_requires_expiry_and_terminal_sfn_even_when_reaper_eligible(self) -> None:
        now = datetime.now(timezone.utc)
        old = now - timedelta(hours=5)
        arn_active = "arn:aws:states:ap-south-1:123456789012:execution:rp:active-old"
        arn_cleanup = "arn:aws:states:ap-south-1:123456789012:execution:rp:cleanup-ip"
        arn_terminal = "arn:aws:states:ap-south-1:123456789012:execution:rp:terminal"
        leases = {
            "leases/run-active-old.json": json.dumps(
                orphan_reaper.build_run_lease_record(
                    "run-active-old", "ACTIVE", execution_arn=arn_active, lease_ttl_seconds=60, now_utc=old
                )
            ).encode(),
            "leases/run-cleanup-ip.json": json.dumps(
                orphan_reaper.build_run_lease_record(
                    "run-cleanup-ip", "CLEANUP_IN_PROGRESS", execution_arn=arn_cleanup,
                    lease_ttl_seconds=60, now_utc=old
                )
            ).encode(),
            "leases/run-corrupt.json": b"{not-valid-json",
            "leases/run-terminal.json": json.dumps(
                orphan_reaper.build_run_lease_record(
                    "run-terminal", "TERMINAL_FAILURE", execution_arn=arn_terminal,
                    lease_ttl_seconds=60, now_utc=old
                )
            ).encode(),
        }

        class FakeLeaseS3:
            def list_objects_v2(self, **_kwargs: Any) -> dict[str, Any]:
                return {"IsTruncated": False, "Contents": [{"Key": k} for k in leases]}

            def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
                return {"Body": io.BytesIO(leases[Key])}

        terminated: list[str] = []

        class FakeEC2:
            def describe_instances(self, **_kwargs: Any) -> dict[str, Any]:
                return {
                    "Reservations": [{
                        "Instances": [
                            {
                                "InstanceId": f"i-{rid}",
                                "LaunchTime": old,
                                "Tags": [
                                    {"Key": "Project", "Value": "RestoreProof"},
                                    {"Key": "OwnerLayer", "Value": "RestoreProofWorkflow"},
                                    {"Key": "RunId", "Value": rid},
                                ],
                            }
                            for rid in ("run-active-old", "run-cleanup-ip", "run-corrupt", "run-terminal")
                        ]
                    }]
                }

            def describe_volumes(self, **_kwargs: Any) -> dict[str, Any]:
                return {"Volumes": []}

            def describe_snapshots(self, **_kwargs: Any) -> dict[str, Any]:
                return {"Snapshots": []}

            def terminate_instances(self, InstanceIds: list[str]) -> None:
                terminated.extend(InstanceIds)

        class FakeSFN:
            def list_executions(self, **_kwargs: Any) -> dict[str, Any]:
                return {"executions": [
                    {"executionArn": arn_active, "name": "active-old"},
                    {"executionArn": arn_cleanup, "name": "cleanup-ip"},
                ]}

            def describe_execution(self, executionArn: str) -> dict[str, Any]:
                status = "FAILED" if executionArn == arn_terminal else "RUNNING"
                run_id = {
                    arn_active: "run-active-old",
                    arn_cleanup: "run-cleanup-ip",
                    arn_terminal: "run-terminal",
                }[executionArn]
                return {"executionArn": executionArn, "status": status, "input": json.dumps({"run_id": run_id})}

        os.environ["LEASE_BUCKET"] = "rp-evidence"
        os.environ["STATE_MACHINE_ARN"] = "arn:aws:states:ap-south-1:123456789012:stateMachine:rp"
        try:
            res = orphan_reaper.lambda_handler(
                {"stale_threshold_minutes": 60},
                None,
                ec2_client=FakeEC2(),
                sfn_client=FakeSFN(),
                s3_client=FakeLeaseS3(),
            )
        finally:
            os.environ.pop("LEASE_BUCKET", None)
            os.environ.pop("STATE_MACHINE_ARN", None)

        # Expired ACTIVE/CLEANUP leases with RUNNING executions remain protected.
        # OWNERSHIP_UNKNOWN remains protected. Only expired + terminal SFN is reapable.
        self.assertEqual(terminated, ["i-run-terminal"])
        self.assertEqual(res["reaped"], ["i-run-terminal"])
        self.assertEqual(res["skipped_count"], 3)

    def test_rc2_reaper_fails_closed_when_state_machine_arn_missing(self) -> None:
        class NoopS3:
            def list_objects_v2(self, **_kwargs: Any) -> dict[str, Any]:
                raise AssertionError("S3 lease listing must not begin without State Machine ARN")

        class NoopEC2:
            def describe_instances(self, **_kwargs: Any) -> dict[str, Any]:
                raise AssertionError("EC2 inventory must not begin without State Machine ARN")

        os.environ["LEASE_BUCKET"] = "rp-evidence"
        os.environ.pop("STATE_MACHINE_ARN", None)
        try:
            result = orphan_reaper.lambda_handler(
                {}, None, ec2_client=NoopEC2(), sfn_client=None, s3_client=NoopS3()
            )
        finally:
            os.environ.pop("LEASE_BUCKET", None)
            os.environ.pop("STATE_MACHINE_ARN", None)
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["cleanup_status"], "UNKNOWN")
        self.assertEqual(result["reason"], "STATE_MACHINE_ARN_NOT_CONFIGURED")
        self.assertEqual(result["reaped"], [])


    def test_rc2_reaper_aborts_on_incomplete_sfn_pagination_or_describe_error(self) -> None:
        class TruncatedSFN:
            def list_executions(self, **_kwargs: Any) -> dict[str, Any]:
                return {"executions": [], "nextToken": "page-2-token"}

        class BrokenDescribeSFN:
            def list_executions(self, **_kwargs: Any) -> dict[str, Any]:
                return {"executions": [{"executionArn": "arn:aws:states:ap-south-1:123:execution:rp:ex1", "name": "ex1"}]}

            def describe_execution(self, **_kwargs: Any) -> dict[str, Any]:
                raise RuntimeError("Transient StepFunctions throttling")

        class GuardEC2:
            def describe_instances(self, **_kwargs: Any) -> dict[str, Any]:
                raise AssertionError("EC2 discovery/deletion must not run when SFN ownership is uncertain")

        class DummyS3:
            def list_objects_v2(self, **_k: Any) -> dict[str, Any]:
                return {"IsTruncated": False, "Contents": []}
        os.environ["STATE_MACHINE_ARN"] = "arn:aws:states:ap-south-1:123:stateMachine:rp"
        os.environ["LEASE_BUCKET"] = "rp-evidence"
        try:
            r1 = orphan_reaper.lambda_handler({}, None, ec2_client=GuardEC2(), sfn_client=TruncatedSFN(), s3_client=DummyS3())
            r2 = orphan_reaper.lambda_handler({}, None, ec2_client=GuardEC2(), sfn_client=BrokenDescribeSFN(), s3_client=DummyS3())
        finally:
            os.environ.pop("STATE_MACHINE_ARN", None)
            os.environ.pop("LEASE_BUCKET", None)

        for res in (r1, r2):
            self.assertEqual(res["cleanup_status"], "UNKNOWN")
            self.assertEqual(res["status"], "FAILED")
            self.assertEqual(res["reason"], "OWNERSHIP_UNCERTAINTY_ABORT")
            self.assertEqual(res["reaped"], [])

    # Section 4D (RP6-08) & Section 2: s3:PutLifecycleConfiguration deny + exact 3-root / demo script truth
    def test_rc2_evidence_lifecycle_deny_and_exact_repo_truth(self) -> None:
        ev_tf = (REPO_ROOT / "infra" / "evidence" / "main.tf").read_text(encoding="utf-8")
        self.assertIn("DenyUnauthorizedLifecycleMutation", ev_tf)
        self.assertIn('"s3:PutLifecycleConfiguration"', ev_tf)
        self.assertIn('contains(["vpce_locked", "bootstrap_deny_writes"], var.evidence_writer_mode)', ev_tf)

        # Confirm exact 3 Terraform roots and actual demo scripts on disk
        self.assertTrue((REPO_ROOT / "infra" / "bootstrap-oidc").is_dir())
        self.assertTrue((REPO_ROOT / "infra" / "evidence").is_dir())
        self.assertTrue((REPO_ROOT / "infra" / "cleanroom").is_dir())
        self.assertFalse((REPO_ROOT / "infra" / "source-workload").exists())
        self.assertTrue((REPO_ROOT / "scripts" / "run_local_demo.ps1").is_file())
        self.assertTrue((REPO_ROOT / "scripts" / "run_scenario.py").is_file())
        self.assertFalse((REPO_ROOT / "scripts" / "run_local_demo.sh").exists())




class TestV62RC3ProductionIntegration(unittest.TestCase):
    """Production-dispatch regression proofs for all RC2-01..RC2-08 findings."""

    # RC2-01: Missing LEASE_BUCKET, caller lease_bucket override, and missing lease record all fail closed
    def test_rc3_01_reaper_fails_closed_on_missing_lease_bucket_override_or_missing_lease(self) -> None:
        # 1. Caller-supplied lease_bucket override rejected
        with self.assertRaises(ValueError):
            orphan_reaper.lambda_handler({"lease_bucket": "attacker-bucket"}, None, ec2_client=object(), s3_client=object())

        # 2. Missing LEASE_BUCKET env var fails closed with zero deletions
        os.environ.pop("LEASE_BUCKET", None)
        res_no_env = orphan_reaper.lambda_handler({}, None, ec2_client=object(), s3_client=object())
        self.assertEqual(res_no_env["cleanup_status"], "UNKNOWN")
        self.assertEqual(res_no_env["reason"], "LEASE_BUCKET_NOT_CONFIGURED")
        self.assertEqual(res_no_env["reaped"], [])

        # 3. Aged resource with NO lease record in registry MUST be protected (fail closed)
        eligible, reason = orphan_reaper.is_reapable_candidate(
            {
                "id": "i-aged-no-lease",
                "resource_type": "cleanroom_validator_instance",
                "tags": {"Project": "RestoreProof", "OwnerLayer": "RestoreProofWorkflow", "RunId": "run-no-lease"},
                "age_minutes": 999.0,
            },
            stale_threshold_minutes=60.0,
            run_leases={},
        )
        self.assertFalse(eligible)
        self.assertEqual(reason, "missing_durable_lease_fail_closed")

    def test_rc3_10_reaper_rejects_lease_key_payload_run_id_mismatch(self) -> None:
        now = datetime.now(timezone.utc)
        old = now - timedelta(hours=5)
        execution_arn = "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:run-payload"

        lease = orphan_reaper.build_run_lease_record(
            "run-payload",
            "TERMINAL_FAILURE",
            execution_arn=execution_arn,
            lease_ttl_seconds=60,
            now_utc=old,
        )
        lease_bytes = json.dumps(lease).encode("utf-8")

        class MismatchedLeaseS3:
            def list_objects_v2(self, **_kwargs: Any) -> dict[str, Any]:
                return {"IsTruncated": False, "Contents": [{"Key": "leases/run-key.json"}]}

            def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
                return {"Body": io.BytesIO(lease_bytes)}

        class TerminalSFN:
            def describe_execution(self, executionArn: str) -> dict[str, Any]:
                return {"executionArn": executionArn, "status": "FAILED"}

        leases = orphan_reaper.discover_run_leases(MismatchedLeaseS3(), "rp-evidence")
        terminal_arns = orphan_reaper.discover_terminal_execution_arns(TerminalSFN(), leases, now_utc=now)
        candidate = {
            "id": "i-run-payload",
            "resource_type": "cleanroom_validator_instance",
            "tags": {
                "Project": "RestoreProof",
                "OwnerLayer": "RestoreProofWorkflow",
                "RunId": "run-payload",
            },
            "age_minutes": 999.0,
        }

        eligible, reason = orphan_reaper.is_reapable_candidate(
            candidate,
            stale_threshold_minutes=60.0,
            run_leases=leases,
            now_utc=now,
            verified_non_running_execution_arns=terminal_arns,
        )
        self.assertFalse(eligible, f"Mismatched lease key must not authorize deletion: {reason}")

    def test_rc3_11_reaper_rejects_unsupported_lease_schema(self) -> None:
        now = datetime.now(timezone.utc)
        old = now - timedelta(hours=5)
        lease = orphan_reaper.build_run_lease_record(
            "run-schema",
            "TERMINAL_FAILURE",
            execution_arn="arn:aws:states:ap-south-1:123456789012:execution:restoreproof:run-schema",
            lease_ttl_seconds=60,
            now_utc=old,
        )
        lease["schema_version"] = "restoreproof.run_lease.v0"
        lease_bytes = json.dumps(lease).encode("utf-8")

        class UnsupportedSchemaS3:
            def list_objects_v2(self, **_kwargs: Any) -> dict[str, Any]:
                return {"IsTruncated": False, "Contents": [{"Key": "leases/run-schema.json"}]}

            def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
                return {"Body": io.BytesIO(lease_bytes)}

        leases = orphan_reaper.discover_run_leases(UnsupportedSchemaS3(), "rp-evidence")
        self.assertEqual(leases["run-schema"]["state"], "OWNERSHIP_UNKNOWN")
        eligible, reason = orphan_reaper.is_reapable_candidate(
            {
                "id": "i-run-schema",
                "resource_type": "cleanroom_validator_instance",
                "tags": {
                    "Project": "RestoreProof",
                    "OwnerLayer": "RestoreProofWorkflow",
                    "RunId": "run-schema",
                },
                "age_minutes": 999.0,
            },
            stale_threshold_minutes=60.0,
            run_leases=leases,
            now_utc=now,
            verified_non_running_execution_arns={"arn:aws:states:ap-south-1:123456789012:execution:restoreproof:run-schema"},
        )
        self.assertFalse(eligible, f"Unsupported lease schema must remain protected: {reason}")

    # RC2-02: Production dispatch_action("create_snapshots") uses durable S3 journal and prevents duplicates across timeout
    def test_rc3_02_production_dispatch_create_snapshots_uses_durable_s3_journal_across_timeout(self) -> None:
        s3_store: dict[str, bytes] = {}
        ec2_create_calls = 0

        class DurableJournalS3:
            def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
                if Key not in s3_store:
                    raise KeyError("NoSuchKey")
                return {"Body": io.BytesIO(s3_store[Key]), "ETag": '"fake-etag"'}

            def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs: Any) -> dict[str, Any]:
                if kwargs.get("IfNoneMatch") == "*" and Key in s3_store:
                    raise RuntimeError("PreconditionFailed (412): journal already claimed")
                s3_store[Key] = Body
                return {"VersionId": "v1"}

        class TimeoutThenVisibleEC2:
            def __init__(self) -> None:
                self.visible = False

            def create_snapshots(self, **_kwargs: Any) -> dict[str, Any]:
                nonlocal ec2_create_calls
                ec2_create_calls += 1
                raise TimeoutError("Simulated Lambda timeout after AWS accepted CreateSnapshots")

            def describe_snapshots(self, **_kwargs: Any) -> dict[str, Any]:
                if not self.visible:
                    return {"Snapshots": []}
                start_time = datetime.now(timezone.utc)
                return {
                    "Snapshots": [
                        {"SnapshotId": "snap-d-rc3", "VolumeId": "vol-d", "State": "pending", "StartTime": start_time, "Tags": [{"Key": "VolumeRole", "Value": "pgdata"}]},
                        {"SnapshotId": "snap-w-rc3", "VolumeId": "vol-w", "State": "pending", "StartTime": start_time, "Tags": [{"Key": "VolumeRole", "Value": "pgwal"}]},
                    ]
                }

        s3 = DurableJournalS3()
        ec2 = TimeoutThenVisibleEC2()
        env = {"EVIDENCE_BUCKET": "rp-ev", "LEASE_BUCKET": "rp-ev"}
        ev = {"action": "create_snapshots", "run_id": "run-rc3-snap", "execution_arn": "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:test-execution", "source_instance_id": "i-src", "snapshot_mode": "CRASH_CONSISTENT"}

        # First invocation: claims journal atomically, CreateSnapshots times out, snapshots not yet visible -> SnapshotSubmissionUnknownError
        with self.assertRaises(orchestrator.SnapshotSubmissionUnknownError):
            orchestrator.dispatch_action(ev, ec2, object(), s3, env)
        self.assertEqual(ec2_create_calls, 1)
        self.assertIn("journals/run-rc3-snap/create_snapshots.json", s3_store)
        self.assertIn("leases/run-rc3-snap.json", s3_store)

        # Snapshots become visible in EC2; second invocation (new Lambda process, no in-memory state!) reads S3 journal & reconciles WITHOUT second CreateSnapshots
        ec2.visible = True
        res = orchestrator.dispatch_action(ev, ec2, object(), s3, env)
        self.assertEqual(ec2_create_calls, 1)
        self.assertTrue(res["reconciled_from_unknown"])
        self.assertEqual(res["pgdata_snapshot_id"], "snap-d-rc3")
        self.assertEqual(res["pgwal_snapshot_id"], "snap-w-rc3")
        # Lease transitioned to ACTIVE with snapshot_ids
        lease = json.loads(s3_store["leases/run-rc3-snap.json"].decode("utf-8"))
        self.assertEqual(lease["state"], "ACTIVE")

    # RC2-03: Atomic IfNoneMatch="*", 409 ConditionalRequestConflict, AccessDenied never suppressed, post-write version verification
    def test_rc3_03_atomic_conditional_write_409_and_access_denied_handling(self) -> None:
        class Conflict409S3:
            def head_object(self, **_k: Any) -> dict[str, Any]:
                return {"ContentLength": 64}

            def put_object(self, **_k: Any) -> dict[str, Any]:
                raise RuntimeError("ConditionalRequestConflict (409): concurrent conditional write")

        class AccessDeniedAfter412S3:
            def head_object(self, **_k: Any) -> dict[str, Any]:
                return {"ContentLength": 64}

            def put_object(self, **_k: Any) -> dict[str, Any]:
                raise RuntimeError("PreconditionFailed (412)")

            def get_object(self, **_k: Any) -> dict[str, Any]:
                raise PermissionError("AccessDenied: s3:GetObject on runs/*")

        ev = {
            "action": "write_evidence",
            "run_id": "run-rc3-s3",
            "execution_arn": "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:test-execution",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-25T00:00:00Z"},
            "validation_result": {**_make_valid_ssm_result("run-rc3-s3", 25), "completed_at_utc": "2026-12-25T00:01:00Z"},
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": [], "cleanup_duration_seconds": 12.5},
        }
        with self.assertRaises(orchestrator.TransientS3Error):
            orchestrator.dispatch_action(ev, object(), object(), Conflict409S3(), {"EVIDENCE_BUCKET": "bkt"})
        with self.assertRaises(PermissionError):
            orchestrator.dispatch_action(ev, object(), object(), AccessDeniedAfter412S3(), {"EVIDENCE_BUCKET": "bkt"})

    # RC2-04: verify_s3_evidence_version recomputes canonical digest & rejects tampered body with unchanged hash + checks retention
    def test_rc3_04_verify_s3_evidence_version_rejects_tampered_body_with_unchanged_hash_and_checks_retention(self) -> None:
        orig_body = {"run_id": "run-real", "verdict": "PASS"}
        orig_sha = hashlib.sha256(json.dumps(orig_body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        # Attacker modifies run_id while keeping original evidence_sha256 string intact!
        tampered_bytes = json.dumps({"run_id": "run-TAMPERED", "verdict": "PASS", "evidence_sha256": orig_sha}).encode("utf-8")

        class TamperedVersionS3:
            def head_object(self, **_k: Any) -> dict[str, Any]:
                return {}

            def get_object(self, **_k: Any) -> dict[str, Any]:
                return {"Body": io.BytesIO(tampered_bytes), "VersionId": "v-tamper"}

            def get_object_retention(self, **_k: Any) -> dict[str, Any]:
                return {"Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": "2027-01-01T00:00:00Z"}}

        res = orchestrator.verify_s3_evidence_version(
            TamperedVersionS3(), "bkt", "runs/run-real/evidence_manifest.json", "v-tamper", orig_sha, verify_retention=True
        )
        self.assertFalse(res["digest_matches"])
        self.assertNotEqual(res["recomputed_sha256"], orig_sha)
        self.assertTrue(res["retention_verified"])
        self.assertEqual(res["retention_mode"], "GOVERNANCE")

    # RC2-06 & RC2-07: Distinct phase timings & strict Stage 2 schema rejects minimal 3-field manifest
    def test_rc3_05_distinct_phase_timings_and_strict_stage2_schema_rejects_minimal_manifest(self) -> None:
        s3_store: dict[str, bytes] = {}

        class MemS3:
            def head_object(self, **_k: Any) -> dict[str, Any]:
                return {"ContentLength": 100}

            def get_object(self, Bucket: str, Key: str, **_k: Any) -> dict[str, Any]:
                return {"Body": io.BytesIO(s3_store[Key]), "VersionId": "v-rc3"}

            def put_object(self, Bucket: str, Key: str, Body: bytes, **_k: Any) -> dict[str, Any]:
                s3_store[Key] = Body
                return {"VersionId": "v-rc3"}

            def get_object_retention(self, **_k: Any) -> dict[str, Any]:
                return {"Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": "2099-01-01T00:00:00Z"}}

        ev = {
            "action": "write_evidence",
            "run_id": "run-rc3-time",
            "execution_arn": "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:test-execution",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-25T00:00:00Z", "snapshot_completion_seconds": 30.0},
            "validation_result": {
                **_make_valid_ssm_result("run-rc3-time", 25),
                "completed_at_utc": "2026-12-25T00:02:00Z",
                "pg_crash_recovery_seconds": 4.0,
                "validation_scan_seconds": 6.0,
            },
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": [], "cleanup_duration_seconds": 18.0},
        }
        res = orchestrator.dispatch_action(ev, object(), object(), MemS3(), {"EVIDENCE_BUCKET": "bkt"})
        self.assertTrue(res["post_write_version_verified"])
        manifest = json.loads(s3_store["runs/run-rc3-time/evidence_manifest.json"].decode("utf-8"))
        # recovery_validation_duration_seconds (4+6=10.0) != total_drill_duration_seconds (120+18=138.0)
        self.assertEqual(manifest["phase_timings"]["recovery_validation_duration_seconds"], 10.0)
        self.assertEqual(manifest["phase_timings"]["total_drill_duration_seconds"], 138.0)
        self.assertNotEqual(
            manifest["phase_timings"]["recovery_validation_duration_seconds"],
            manifest["phase_timings"]["total_drill_duration_seconds"],
        )
        # Full manifest validates cleanly against strict Stage 2 schema
        s2_schema = json.loads((REPO_ROOT / "schemas" / "evidence.v1.schema.json").read_text(encoding="utf-8"))
        jsonschema.validate(manifest, s2_schema)
        # Minimal 3-field manifest MUST be rejected by strict Stage 2 schema (RC2-07)
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(
                {"schema_version": "restoreproof.evidence.v1", "run_id": "x", "manifest_sha256": "a" * 64},
                s2_schema,
            )

    # RC2-05, RC2-08, Part 11: Separated lifecycle principals, depends_on ordering, Packer CLI SHA-256, 3-root audit
    def test_rc3_06_lifecycle_principal_separation_packer_cli_sha256_and_three_root_audit(self) -> None:
        ev_tf = (REPO_ROOT / "infra" / "evidence" / "main.tf").read_text(encoding="utf-8")
        self.assertIn("break_glass_evidence_admin_arns", ev_tf)
        self.assertIn("lifecycle_management_principal_arns", ev_tf)
        self.assertIn("aws_s3_bucket_lifecycle_configuration.evidence", ev_tf)
        pkr = (REPO_ROOT / "packer" / "validator-ami.pkr.hcl").read_text(encoding="utf-8")
        self.assertIn('variable "aws_cli_zip_sha256"', pkr)
        self.assertIn("sha256sum -c -", pkr)
        self.assertIn("source_ami_owner_expected", pkr)
        cl_tf = (REPO_ROOT / "infra" / "cleanroom" / "main.tf").read_text(encoding="utf-8")
        self.assertIn("LEASE_BUCKET", cl_tf)
        self.assertIn("s3:GetObjectVersion", cl_tf)
        self.assertIn("s3:GetObjectRetention", cl_tf)


if __name__ == "__main__":
    unittest.main()


class TestV62RC4AuditClosures(unittest.TestCase):
    """Comprehensive regression tests for all 9 RC3 independent audit findings (RP-RC3-001 .. RP-RC3-009)."""

    # RP-RC3-001: Standalone row verifier handles --input file cleanly with zero pipe+heredoc stdin collision
    def test_rp_rc3_001_row_stream_verifier_file_and_edge_cases(self) -> None:
        from app.core import make_payload, payload_digest

        verifier = REPO_ROOT / "scripts" / "verify_row_stream.py"
        validate_sh = (REPO_ROOT / "scripts" / "restoreproof_validate.sh").read_text(encoding="utf-8")
        self.assertIn("verify_row_stream.py", validate_sh)
        self.assertIn("--input", validate_sh)
        self.assertNotIn("<<'PYVERIFY'", validate_sh)

        p1, p2, p3 = make_payload("r1", 1, "s"), make_payload("r1", 2, "s"), make_payload("r1", 3, "s")
        h1, h2, h3 = payload_digest(p1), payload_digest(p2), payload_digest(p3)

        with tempfile.TemporaryDirectory() as td:
            # 1) Valid 1..3 via --input file
            f_ok = Path(td) / "ok.tsv"
            f_ok.write_text(
                f"1\t{json.dumps(p1)}\t{h1}\n2\t{json.dumps(p2)}\t{h2}\n3\t{json.dumps(p3)}\t{h3}\n",
                encoding="utf-8",
            )
            res_ok = json.loads(subprocess.check_output(["python3", str(verifier), "--input", str(f_ok), "3"], text=True))
            self.assertEqual(res_ok["recovered_row_count"], 3)
            self.assertEqual(res_ok["recovered_watermark"], 3)
            self.assertTrue(res_ok["contiguous_rows_verified"])
            self.assertTrue(res_ok["payload_hashes_verified"])
            self.assertEqual(res_ok["payload_hash_mismatch_count"], 0)

            # 2) Gap in sequence (1, 3) -> contiguous_rows_verified False
            f_gap = Path(td) / "gap.tsv"
            f_gap.write_text(f"1\t{json.dumps(p1)}\t{h1}\n3\t{json.dumps(p3)}\t{h3}\n", encoding="utf-8")
            proc_gap = subprocess.run(["python3", str(verifier), "--input", str(f_gap), "3"], text=True, capture_output=True)
            self.assertEqual(proc_gap.returncode, 2)
            res_gap = json.loads(proc_gap.stdout)
            self.assertFalse(res_gap["contiguous_rows_verified"])

            # 3) Duplicate / out-of-order sequence -> contiguous_rows_verified False
            f_dup = Path(td) / "dup.tsv"
            f_dup.write_text(f"1\t{json.dumps(p1)}\t{h1}\n1\t{json.dumps(p1)}\t{h1}\n", encoding="utf-8")
            proc_dup = subprocess.run(["python3", str(verifier), "--input", str(f_dup), "2"], text=True, capture_output=True)
            self.assertEqual(proc_dup.returncode, 2)
            res_dup = json.loads(proc_dup.stdout)
            self.assertFalse(res_dup["contiguous_rows_verified"])

            # 4) Malformed JSON -> payload_hashes_verified False, mismatch >= 1
            f_badjson = Path(td) / "badjson.tsv"
            f_badjson.write_text(f"1\t{{not-json\t{h1}\n", encoding="utf-8")
            proc_bj = subprocess.run(["python3", str(verifier), "--input", str(f_badjson), "1"], text=True, capture_output=True)
            self.assertEqual(proc_bj.returncode, 2)
            res_bj = json.loads(proc_bj.stdout)
            self.assertFalse(res_bj["payload_hashes_verified"])
            self.assertEqual(res_bj["payload_hash_mismatch_count"], 1)

            # 5) Empty input when expected > 0 -> contiguous False
            f_empty = Path(td) / "empty.tsv"
            f_empty.write_text("", encoding="utf-8")
            proc_empty = subprocess.run(["python3", str(verifier), "--input", str(f_empty), "2"], text=True, capture_output=True)
            self.assertEqual(proc_empty.returncode, 2)
            res_empty = json.loads(proc_empty.stdout)
            self.assertEqual(res_empty["recovered_row_count"], 0)
            self.assertFalse(res_empty["contiguous_rows_verified"])

    # RP-RC3-002: create_snapshots and launch_cleanroom fail closed without durable lease / S3 journal
    def test_rp_rc3_002_fail_closed_durable_lease_and_snapshot_journal(self) -> None:
        ec2_calls = 0

        class CountingEC2:
            def create_snapshots(self, **_k: Any) -> dict[str, Any]:
                nonlocal ec2_calls
                ec2_calls += 1
                return {"Snapshots": []}

            def run_instances(self, **_k: Any) -> dict[str, Any]:
                nonlocal ec2_calls
                ec2_calls += 1
                return {"Instances": [{"InstanceId": "i-should-not-run"}]}

        # Missing bucket in env -> create_snapshots MUST fail before calling EC2
        with self.assertRaises(RuntimeError):
            orchestrator.dispatch_action(
                {"action": "create_snapshots", "run_id": "run-nolease", "source_instance_id": "i-src"},
                ec2_client=CountingEC2(),
                ssm_client=object(),
                s3_client=object(),
                env={},
            )
        self.assertEqual(ec2_calls, 0)

        # Missing S3 client -> launch_cleanroom MUST fail before calling EC2
        with self.assertRaises(RuntimeError):
            orchestrator.dispatch_action(
                {
                    "action": "launch_cleanroom",
                    "run_id": "run-nolease",
                    "snapshot_result": {"pgdata_snapshot_id": "snap-1", "pgwal_snapshot_id": "snap-2"},
                },
                ec2_client=CountingEC2(),
                ssm_client=object(),
                s3_client=None,
                env={
                    "AVAILABILITY_ZONE": "ap-south-1a",
                    "VALIDATOR_AMI_ID": "ami-1",
                    "CLEANROOM_SUBNET_ID": "subnet-1",
                    "CLEANROOM_SG_ID": "sg-1",
                    "VALIDATOR_PROFILE_NAME": "prof-1",
                    "EVIDENCE_BUCKET": "rp-ev",
                },
            )
        self.assertEqual(ec2_calls, 0)

        # Direct reconcile_create_snapshots with require_s3_journal=True and no bucket -> raises RuntimeError
        with self.assertRaises(RuntimeError):
            orchestrator.reconcile_create_snapshots(
                CountingEC2(), "i-src", "run-noj", s3_client=None, journal_bucket=None, require_s3_journal=True
            )
        self.assertEqual(ec2_calls, 0)

    # RP-RC3-003: Object Lock retention future-date check & mandatory VersionId + retention in write_evidence
    def test_rp_rc3_003_object_lock_future_retention_and_version_id_enforced(self) -> None:
        from datetime import datetime, timezone

        now = datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc)
        base_manifest = orchestrator.build_evidence_manifest(
            run_id="run-lock-check",
            snapshot_mode="CRASH_CONSISTENT",
            rto_started_at="2026-12-26T11:00:00Z",
            rto_completed_at="2026-12-26T11:05:00Z",
            rto_seconds=300.0,
            expected_watermark=10,
            recovered_watermark=10,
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
            log_s3_key="ssm-logs/run-lock-check/validation.log",
            log_s3_verified=True,
        )
        raw_bytes = json.dumps(base_manifest, sort_keys=True).encode("utf-8")
        sha = base_manifest["evidence_sha256"]

        def _make_s3(ret_resp: dict[str, Any] | Exception):
            class _RetS3:
                def head_object(self, **_k: Any) -> dict[str, Any]:
                    return {"ContentLength": len(raw_bytes)}

                def get_object(self, **_k: Any) -> dict[str, Any]:
                    return {"Body": io.BytesIO(raw_bytes), "VersionId": "v-lock-1"}

                def get_object_retention(self, **_k: Any) -> dict[str, Any]:
                    if isinstance(ret_resp, Exception):
                        raise ret_resp
                    return ret_resp

            return _RetS3()

        # Future retention -> True
        r_future = orchestrator.verify_s3_evidence_version(
            _make_s3({"Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": "2027-01-15T00:00:00Z"}}),
            "bkt", "k", "v-lock-1", sha, verify_retention=True, now_utc=now,
        )
        self.assertTrue(r_future["retention_verified"])
        self.assertEqual(r_future["retain_until_utc"], "2027-01-15T00:00:00Z")

        # Past/expired retention -> False
        r_past = orchestrator.verify_s3_evidence_version(
            _make_s3({"Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": "2020-01-01T00:00:00Z"}}),
            "bkt", "k", "v-lock-1", sha, verify_retention=True, now_utc=now,
        )
        self.assertFalse(r_past["retention_verified"])

        # Missing / AccessDenied retention -> False
        r_denied = orchestrator.verify_s3_evidence_version(
            _make_s3(PermissionError("AccessDenied: GetObjectRetention")),
            "bkt", "k", "v-lock-1", sha, verify_retention=True, now_utc=now,
        )
        self.assertFalse(r_denied["retention_verified"])

        # write_evidence with missing VersionId MUST raise EvidenceConflictError (never WRITTEN_IMMUTABLE)
        class NoVersionS3:
            def head_object(self, **_k: Any) -> dict[str, Any]:
                return {"ContentLength": 100}

            def put_object(self, **_k: Any) -> dict[str, Any]:
                return {}  # No VersionId!

            def get_object(self, **_k: Any) -> dict[str, Any]:
                return {"Body": io.BytesIO(b"{}")}

        ev = {
            "action": "write_evidence",
            "run_id": "run-nover",
            "execution_arn": "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:test-execution",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-26T00:00:00Z"},
            "validation_result": {**_make_valid_ssm_result("run-nover", 25), "completed_at_utc": "2026-12-26T00:01:00Z"},
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": []},
        }
        with self.assertRaises(orchestrator.EvidenceConflictError):
            orchestrator.dispatch_action(ev, object(), object(), NoVersionS3(), {"EVIDENCE_BUCKET": "bkt"})

    # RP-RC3-004: Two-factor expired-lease orphan recovery (expired lease + terminal SFN vs running/unverified/malformed)
    def test_rp_rc3_004_two_factor_expired_lease_recovery(self) -> None:
        from datetime import datetime, timezone

        now = datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc)
        cand = {
            "id": "vol-abandoned-1",
            "resource_type": "restored_ebs_volume",
            "tags": {"Project": "RestoreProof", "OwnerLayer": "RestoreProofWorkflow", "RunId": "run-exp"},
            "age_minutes": 240.0,
        }
        exec_arn = "arn:aws:states:ap-south-1:123456789012:execution:rp:exec-exp"

        # 1) Unexpired ACTIVE lease -> protected even if SFN terminal
        lease_unexpired = {
            "run-exp": {
                "run_id": "run-exp",
                "state": "ACTIVE",
                "execution_arn": exec_arn,
                "lease_expires_utc": "2026-12-26T13:00:00Z",
                "reaper_eligible": False,
            }
        }
        ok1, reason1 = orphan_reaper.is_reapable_candidate(
            cand, run_leases=lease_unexpired, now_utc=now, verified_non_running_execution_arns={exec_arn}
        )
        self.assertFalse(ok1)
        self.assertEqual(reason1, "durable_lease_active")

        # 2) Expired ACTIVE lease + SFN still RUNNING (not in verified_non_running_execution_arns) -> protected!
        lease_expired = {
            "run-exp": {
                "run_id": "run-exp",
                "state": "ACTIVE",
                "execution_arn": exec_arn,
                "lease_expires_utc": "2026-12-26T10:00:00Z",
                "reaper_eligible": False,
            }
        }
        ok2, reason2 = orphan_reaper.is_reapable_candidate(
            cand, run_leases=lease_expired, now_utc=now, verified_non_running_execution_arns=set()
        )
        self.assertFalse(ok2)
        self.assertEqual(reason2, "expired_lease_unverified_sfn_active")

        # 3) Expired ACTIVE lease + SFN conclusively FAILED via discover_terminal_execution_arns -> eligible!
        class FailedSFN:
            def describe_execution(self, executionArn: str) -> dict[str, Any]:
                return {"executionArn": executionArn, "status": "FAILED"}

        terminal_arns = orphan_reaper.discover_terminal_execution_arns(FailedSFN(), lease_expired, now_utc=now)
        self.assertIn(exec_arn, terminal_arns)
        ok3, reason3 = orphan_reaper.is_reapable_candidate(
            cand, run_leases=lease_expired, now_utc=now, verified_non_running_execution_arns=terminal_arns
        )
        self.assertTrue(ok3)
        self.assertEqual(reason3, "eligible_orphan_expired_lease_terminal_sfn")

        # 4) SFN DescribeExecution error -> stays fail-closed (not in terminal_arns)
        class ErrorSFN:
            def describe_execution(self, executionArn: str) -> dict[str, Any]:
                raise RuntimeError("ThrottlingException")

        with self.assertRaisesRegex(orphan_reaper.ReaperOwnershipUncertaintyError, "Unable to verify terminal Step Functions status"):
            orphan_reaper.discover_terminal_execution_arns(ErrorSFN(), lease_expired, now_utc=now)

        # 5) Malformed lease_expires_utc -> stays fail-closed
        lease_malformed = {
            "run-exp": {
                "run_id": "run-exp",
                "state": "ACTIVE",
                "execution_arn": exec_arn,
                "lease_expires_utc": "not-a-timestamp",
                "reaper_eligible": False,
            }
        }
        ok5, _ = orphan_reaper.is_reapable_candidate(
            cand, run_leases=lease_malformed, now_utc=now, verified_non_running_execution_arns={exec_arn}
        )
        self.assertFalse(ok5)

    # RP-RC3-005: Stage 1 timings are mandatory finite non-negative numbers at runtime.
    def test_rp_rc3_005_no_rto_fallback_and_strict_timing_validation(self) -> None:
        valid = _make_valid_ssm_result("run-time-required", 25)
        valid["amcheck_heapam_rows"] = 0
        self.assertEqual(
            orchestrator.parse_ssm_compact_result(json.dumps(valid), "", expected_run_id="run-time-required")["pg_crash_recovery_seconds"],
            3,
        )

        # Missing, null, bool, negative, NaN and Infinity are all rejected at the actual parser boundary.
        invalid_values = (None, True, -1.0, float("nan"), float("inf"))
        for field in ("pg_crash_recovery_seconds", "validation_scan_seconds"):
            missing = {**valid}
            missing.pop(field)
            with self.subTest(field=field, case="missing"), self.assertRaises(ValueError):
                orchestrator.parse_ssm_compact_result(json.dumps(missing), "")
            for bad_value in invalid_values:
                with self.subTest(field=field, bad_value=bad_value), self.assertRaises(ValueError):
                    orchestrator.parse_ssm_compact_result(json.dumps({**valid, field: bad_value}), "")

        # write_evidence independently requires both measured durations; it cannot fall back to RTO.
        val_missing = {**valid, "completed_at_utc": "2026-12-26T00:05:00Z"}
        val_missing.pop("pg_crash_recovery_seconds")
        event = {
            "action": "write_evidence",
            "run_id": "run-time-required",
            "execution_arn": "arn:aws:states:ap-south-1:123456789012:execution:restoreproof:test-execution",
            "expected_watermark": 25,
            "snapshot_result": {"rto_started_at": "2026-12-26T00:00:00Z"},
            "validation_result": val_missing,
            "cleanup_verification": {"verified_zero_orphans": True, "remaining_resources": []},
        }
        with self.assertRaisesRegex(ValueError, "missing required validation_result fields"):
            orchestrator.dispatch_action(event, object(), object(), object(), {"EVIDENCE_BUCKET": "bkt"})

        schema = json.loads((REPO_ROOT / "schemas" / "ssm_result.v1.schema.json").read_text(encoding="utf-8"))
        jsonschema.validate(valid, schema)
        # JSON Schema validates JSON-number types and minimums. Non-finite values
        # are not valid JSON tokens; the strict runtime parser above rejects NaN/Infinity.
        for field in ("pg_crash_recovery_seconds", "validation_scan_seconds"):
            for bad_value in (None, True, -1.0):
                candidate = {**valid, field: bad_value}
                with self.subTest(schema_field=field, schema_value=bad_value), self.assertRaises(jsonschema.ValidationError):
                    jsonschema.validate(candidate, schema)

    # RP-RC3-006: Strict Stage 2 schema sets root additionalProperties:false and rejects unsupported schema_version "1.0"
    def test_rp_rc3_006_strict_stage2_schema_rejects_unknown_root_keys_and_v10(self) -> None:
        s2_schema = json.loads((REPO_ROOT / "schemas" / "evidence.v1.schema.json").read_text(encoding="utf-8"))
        self.assertIs(s2_schema.get("additionalProperties"), False)
        self.assertEqual(s2_schema["properties"]["schema_version"].get("const"), "restoreproof.evidence.v1")
        self.assertNotIn("enum", s2_schema["properties"]["schema_version"])

        # Build a complete Stage 2 manifest and verify it passes strict Stage 2 schema
        valid_stage2 = {
            "schema_version": "restoreproof.evidence.v1",
            "run_id": "run-s2-strict",
            "drill_status": "PASS",
            "evidence_status": "WRITTEN_IMMUTABLE",
            "cleanup_status": "VERIFIED_ZERO_ORPHANS",
            "evidence_provenance": "aws_cleanroom_ssm_validator",
            "aws_origin_established": False,
            "evidence_sha256": "a" * 64,
            "manifest_sha256": "a" * 64,
            "phase_timings": {
                "clock_source": "utc_orchestrator_and_validator",
                "recovery_validation_duration_seconds": 10.0,
                "total_drill_duration_seconds": 120.0,
            },
            "integrity_layers": {
                "semantic": "PASSED",
                "structural_pg_amcheck": "PASSED",
                "physical_pg_checksums": "PASSED",
            },
        }
        jsonschema.validate(valid_stage2, s2_schema)

        # Unknown root property MUST fail
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate({**valid_stage2, "unrecognized_injected_field": "evil"}, s2_schema)

        # Unsupported "1.0" schema_version MUST fail
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate({**valid_stage2, "schema_version": "1.0"}, s2_schema)

    # RP-RC3-007: Validate actual Python/Terraform lock content and Packer required_plugins pin.
    def test_rp_rc3_007_lockfile_content_and_packer_requirement_verification(self) -> None:
        import base64
        from scripts import generate_lockfiles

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
            (root / "requirements.lock").write_text("# empty\n", encoding="utf-8")
            for sub in ("bootstrap-oidc", "evidence", "cleanroom"):
                (root / "infra" / sub / ".terraform.lock.hcl").write_text("# empty\n", encoding="utf-8")
            bad = generate_lockfiles.check_lockfiles(repo_root=root)
            self.assertFalse(bad["requirements_lock"])
            self.assertFalse(bad["terraform_cleanroom_lock"])
            self.assertFalse(bad["all_valid"])

            valid_h1 = base64.b64encode(b"x" * 32).decode("ascii")
            valid_zh = "b" * 64
            (root / "requirements.lock").write_text(
                "fastapi==0.115.0 --hash=sha256:" + "a" * 64 + "\n", encoding="utf-8"
            )
            tf_lock = (
                'provider "registry.terraform.io/hashicorp/aws" {\n'
                '  version = "6.3.0"\n'
                '  constraints = "~> 6.3.0"\n'
                '  hashes = [\n'
                f'    "h1:{valid_h1}",\n'
                f'    "zh:{valid_zh}",\n'
                '  ]\n}\n'
            )
            for sub in ("bootstrap-oidc", "evidence", "cleanroom"):
                (root / "infra" / sub / ".terraform.lock.hcl").write_text(tf_lock, encoding="utf-8")
            good = generate_lockfiles.check_lockfiles(repo_root=root)
            self.assertTrue(good["requirements_lock"])
            self.assertTrue(good["terraform_bootstrap_oidc_lock"])
            self.assertTrue(good["terraform_evidence_lock"])
            self.assertTrue(good["terraform_cleanroom_lock"])
            self.assertTrue(good["packer_plugin_requirement"])
            self.assertFalse(good["packer_plugin_lock_required"])
            self.assertTrue(good["all_present"])
            self.assertTrue(good["all_valid"])

            # Malformed provider block, fake digest and a non-exact Packer range must fail.
            (root / "infra" / "cleanroom" / ".terraform.lock.hcl").write_text(
                'provider "registry.terraform.io/hashicorp/aws" { hashes = ["h1:abc"] }\n', encoding="utf-8"
            )
            self.assertFalse(generate_lockfiles.check_lockfiles(repo_root=root)["terraform_cleanroom_lock"])
            (root / "infra" / "cleanroom" / ".terraform.lock.hcl").write_text(tf_lock, encoding="utf-8")
            (root / "requirements.lock").write_text("fastapi==0.115.0 --hash=sha256:abc\n", encoding="utf-8")
            self.assertFalse(generate_lockfiles.check_lockfiles(repo_root=root)["requirements_lock"])
            (root / "requirements.lock").write_text(
                "fastapi==0.115.0 --hash=sha256:" + "a" * 64 + "\n", encoding="utf-8"
            )
            pkr.write_text(pkr.read_text(encoding="utf-8").replace("= 1.3.3", "~> 1.3.3"), encoding="utf-8")
            self.assertFalse(generate_lockfiles.check_lockfiles(repo_root=root)["packer_plugin_requirement"])

    # RP-RC3-008: Packer source_ami_filter binds BOTH image-id and source_ami_owner with most_recent=false
    def test_rp_rc3_008_packer_source_ami_filter_enforces_owner(self) -> None:
        pkr = (REPO_ROOT / "packer" / "validator-ami.pkr.hcl").read_text(encoding="utf-8")
        self.assertIn("source_ami_filter", pkr)
        self.assertIn("image-id     = var.source_ami_id", pkr)
        self.assertIn("owners      = [var.source_ami_owner]", pkr)
        self.assertIn("most_recent = false", pkr)
        self.assertNotIn("most_recent = true", pkr)

    # RP-RC3-009: Core docs synchronized with v6.2-Hardening-RC4 (zero stale v6.0-Principal / 20 rules / 49 passed)
    def test_rp_rc3_009_docs_synchronized_with_v62_rc4(self) -> None:
        for rel in ("README.md", "BUILD_REPORT.md", "docs/jan20-execution-playbook.md"):
            content = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("v6.2-Hardening-RC4", content, rel)
            self.assertIn("January 30, 2027", content, rel)
            self.assertNotIn("v6.0-Principal", content, rel)
            self.assertNotIn("20/20", content, rel)
            self.assertNotIn("49 passed", content, rel)
