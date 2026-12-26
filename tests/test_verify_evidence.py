from __future__ import annotations

import hashlib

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


    def test_bool_values_and_missing_amcheck_cannot_bypass_verifier(self) -> None:
        data = json.loads((FIXTURES / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        data["checks"]["watermark_expected_seq"] = False
        data["checks"]["watermark_recovered_seq"] = True
        data["evidence_sha256"] = compute_evidence_sha256(data)
        res = verify_manifest_dict(data)
        self.assertEqual(res["status"], "FORGED_VERDICT")
        self.assertEqual(res["exit_code"], 2)

        data2 = json.loads((FIXTURES / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        del data2["checks"]["amcheck_bt_errors"]
        data2["evidence_sha256"] = compute_evidence_sha256(data2)
        res2 = verify_manifest_dict(data2)
        self.assertEqual(res2["status"], "FORGED_VERDICT")
        self.assertEqual(res2["exit_code"], 2)

if __name__ == "__main__":
    unittest.main()
