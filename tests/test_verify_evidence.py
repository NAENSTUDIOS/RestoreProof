from __future__ import annotations

import hashlib
import copy

import json
import unittest
from pathlib import Path

from scripts.verify_evidence import (
    canonical_json_bytes,
    EvidenceFormatError,
    compute_evidence_sha256,
    parse_strict_json,
    verify_chain,
    verify_manifest_dict,
    validate_stage2_manifest,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures" / "synthetic_scenarios"


class VerifyEvidenceTests(unittest.TestCase):
    def test_synthetic_pass_fixture_verifies_cleanly(self) -> None:
        data = parse_strict_json((FIXTURES / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        res = verify_manifest_dict(data)
        self.assertEqual(res["status"], "VERIFIED_PASS")
        self.assertEqual(res["exit_code"], 0)
        self.assertEqual(res["execution_mode"], "synthetic_fixture")

    def test_honest_failure_fixtures_verify_hash_and_fail_verdict(self) -> None:
        for fname in ("02_synthetic_watermark_regression.json", "03_synthetic_checksum_corruption.json"):
            with self.subTest(fixture=fname):
                data = parse_strict_json((FIXTURES / fname).read_text(encoding="utf-8"))
                res = verify_manifest_dict(data)
                self.assertEqual(res["status"], "VERIFIED_HONEST_FAIL")
                self.assertEqual(res["exit_code"], 0)
                self.assertTrue(len(res["reasons"]) >= 1)

    def test_tampered_fixture_triggers_hash_mismatch_exit_3(self) -> None:
        data = parse_strict_json((FIXTURES / "04_synthetic_tampered_forged_pass.json").read_text(encoding="utf-8"))
        res = verify_manifest_dict(data)
        self.assertEqual(res["status"], "HASH_MISMATCH")
        self.assertEqual(res["exit_code"], 3)

    def test_rehashed_forged_pass_with_orphans_triggers_exit_2(self) -> None:
        data = parse_strict_json((FIXTURES / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        data["checks"]["orphan_aws_resources"] = ["vpce-0deadbeef12345678"]
        data["verdict"] = "PASS"
        data["evidence_sha256"] = compute_evidence_sha256(data)
        data["manifest_sha256"] = data["evidence_sha256"]
        res = verify_manifest_dict(data)
        self.assertEqual(res["status"], "FORGED_VERDICT")
        self.assertEqual(res["exit_code"], 2)

    def test_valid_three_link_hash_chain_passes(self) -> None:
        report = verify_chain(
            [
                FIXTURES / "01_synthetic_pass.json",
                FIXTURES / "02_synthetic_watermark_regression.json",
                FIXTURES / "03_synthetic_checksum_corruption.json",
            ]
        )
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["files_checked"], 3)

    def test_duplicate_keys_and_non_finite_numbers_are_rejected(self) -> None:
        with self.assertRaises(EvidenceFormatError):
            parse_strict_json('{"verdict": "FAIL", "verdict": "PASS"}')
        with self.assertRaises(EvidenceFormatError):
            parse_strict_json('{"rto_seconds": NaN}')
        with self.assertRaises(EvidenceFormatError):
            parse_strict_json('{"rto_seconds": Infinity}')

    def test_legacy_restoreproof_evidence_schema_supported(self) -> None:
        legacy = {
            "schema_version": "restoreproof-evidence/1.0",
            "run_id": "rp-legacy-1",
            "expected_watermark": 50,
            "recovered_watermark": 50,
            "checksum_status": "PASS",
            "cleanup_status": "CLEANUP_COMPLETE",
            "verdict": "PASS",
        }
        legacy["manifest_sha256"] = compute_evidence_sha256(legacy)
        res = verify_manifest_dict(legacy)
        self.assertEqual(res["status"], "VERIFIED_PASS")
        self.assertEqual(res["exit_code"], 0)


    def test_stage2_schema_rejects_missing_fields_unknown_keys_and_invalid_nested_values(self) -> None:
        valid = json.loads((FIXTURES / "01_synthetic_pass.json").read_text(encoding="utf-8"))

        cases = []
        missing_root = copy.deepcopy(valid)
        del missing_root["evidence_status"]
        cases.append(("missing_required_root", missing_root))

        unknown_root = copy.deepcopy(valid)
        unknown_root["unexpected_root_field"] = "must fail"
        cases.append(("unknown_root_property", unknown_root))

        invalid_version = copy.deepcopy(valid)
        invalid_version["schema_version"] = "restoreproof.evidence.v2"
        cases.append(("schema_version_const", invalid_version))

        unknown_phase = copy.deepcopy(valid)
        unknown_phase["phase_timings"]["unexpected_timing"] = 1
        cases.append(("unknown_phase_timing", unknown_phase))

        invalid_integrity_layer = copy.deepcopy(valid)
        invalid_integrity_layer["integrity_layers"]["physical_pg_checksums"] = "SKIPPED"
        cases.append(("invalid_integrity_enum", invalid_integrity_layer))

        invalid_check_type = copy.deepcopy(valid)
        invalid_check_type["checks"]["pg_checksums_exit_code"] = True
        cases.append(("bool_is_not_integer", invalid_check_type))

        for name, data in cases:
            with self.subTest(case=name), self.assertRaises(EvidenceFormatError):
                validate_stage2_manifest(data)

    def test_stage2_rejects_digest_alias_drift_and_cross_field_inconsistency(self) -> None:
        valid = json.loads((FIXTURES / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        mismatch = copy.deepcopy(valid)
        mismatch["manifest_sha256"] = "0" * 64
        with self.assertRaisesRegex(EvidenceFormatError, "manifest_sha256 must equal evidence_sha256"):
            verify_manifest_dict(mismatch)

        inconsistent = copy.deepcopy(valid)
        inconsistent["integrity_layers"]["physical_pg_checksums"] = "FAILED"
        inconsistent["evidence_sha256"] = compute_evidence_sha256(inconsistent)
        inconsistent["manifest_sha256"] = inconsistent["evidence_sha256"]
        res = verify_manifest_dict(inconsistent)
        self.assertEqual(res["status"], "FORGED_VERDICT")
        self.assertEqual(res["exit_code"], 2)

    def test_bool_values_and_missing_amcheck_cannot_bypass_verifier(self) -> None:
        data = json.loads((FIXTURES / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        data["checks"]["watermark_expected_seq"] = False
        data["checks"]["watermark_recovered_seq"] = True
        data["evidence_sha256"] = compute_evidence_sha256(data)
        data["manifest_sha256"] = data["evidence_sha256"]
        with self.assertRaises(EvidenceFormatError):
            verify_manifest_dict(data)

        data2 = json.loads((FIXTURES / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        del data2["checks"]["amcheck_bt_errors"]
        data2["evidence_sha256"] = compute_evidence_sha256(data2)
        data2["manifest_sha256"] = data2["evidence_sha256"]
        with self.assertRaises(EvidenceFormatError):
            verify_manifest_dict(data2)

if __name__ == "__main__":
    unittest.main()
