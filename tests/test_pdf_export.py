"""Unit tests for RestoreProof binary PDF Audit Dossier generator (scripts/export_pdf_report.py)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.export_pdf_report import generate_pdf_report, main as export_pdf_main

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures" / "synthetic_scenarios"


class PdfAuditExportTests(unittest.TestCase):
    def test_generates_valid_binary_pdf_from_3_link_chain_and_supporting_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "audit_dossier.pdf"
            support_pdf = Path(tmp) / "teardown_receipt.pdf"
            support_pdf.write_bytes(b"%PDF-1.4\n%RestoreProof supporting fixture\n%%EOF\n")

            res = generate_pdf_report(
                manifest_paths=[
                    FIXTURES / "01_synthetic_pass.json",
                    FIXTURES / "02_synthetic_watermark_regression.json",
                    FIXTURES / "03_synthetic_checksum_corruption.json",
                ],
                output_pdf=out_pdf,
                supporting_pdfs=[support_pdf],
            )
            self.assertEqual(res["exit_code"], 0)
            self.assertEqual(res["status"], "VERIFIED_PASS")
            self.assertTrue(out_pdf.exists())
            raw = out_pdf.read_bytes()
            self.assertTrue(raw.startswith(b"%PDF-"), "Output must be a valid PDF binary")
            self.assertGreater(len(raw), 1500)

    def test_cli_reports_tampered_fixture_with_fail_on_tamper_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "tamper_dossier.pdf"
            rc = export_pdf_main([
                str(FIXTURES / "04_synthetic_tampered_forged_pass.json"),
                "-o",
                str(out_pdf),
                "--fail-on-tamper",
            ])
            self.assertEqual(rc, 3)
            self.assertTrue(out_pdf.exists())
            self.assertTrue(out_pdf.read_bytes().startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
