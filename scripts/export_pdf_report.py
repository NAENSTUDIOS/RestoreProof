"""Standalone Binary PDF Audit Dossier Generator for RestoreProof.

Verifies one or more RestoreProof JSON evidence manifests via `scripts/verify_evidence.py`
and optionally fingerprints supporting PDF attachments, then writes an executive-grade
binary PDF audit report using ReportLab (offline, zero AWS calls).
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.verify_evidence import verify_chain  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def generate_pdf_report(
    manifest_paths: list[Path],
    output_pdf: Path,
    supporting_pdfs: list[Path] | None = None,
) -> dict[str, Any]:
    """Verify manifests and generate a binary PDF Audit Dossier."""
    verification = verify_chain(manifest_paths)
    results = verification.get("results", [])
    overall_exit = int(verification.get("exit_code", 1))
    overall_status = "VERIFIED_PASS" if overall_exit == 0 else "VERIFICATION_FAILED"

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(output_pdf),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="RestoreProof Evidence Audit Report",
        author="RestoreProof Offline Verifier",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "RPTitle", parent=styles["Heading1"], fontSize=18, textColor=colors.HexColor("#0f172a"), spaceAfter=4
    )
    subtitle_style = ParagraphStyle(
        "RPSub", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#475569"), spaceAfter=10
    )
    h2_style = ParagraphStyle(
        "RPH2", parent=styles["Heading2"], fontSize=12.5, textColor=colors.HexColor("#0f172a"), spaceBefore=12, spaceAfter=6
    )
    body_style = ParagraphStyle("RPBody", parent=styles["Normal"], fontSize=9.2, leading=13, textColor=colors.HexColor("#1e293b"))
    cell_style = ParagraphStyle("RPCell", parent=styles["Normal"], fontSize=8.0, leading=10.5, textColor=colors.HexColor("#1e293b"))

    story: list[Any] = []
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    story.append(Paragraph("RestoreProof — Recovery Evidence Audit Dossier", title_style))
    story.append(
        Paragraph(
            f"Generated UTC: <b>{now_utc}</b> &nbsp;|&nbsp; Overall Verifier Status: <b>{overall_status}</b> (exit code {overall_exit})",
            subtitle_style,
        )
    )

    # Honest Attestation Scope Notice
    is_synth = any(r.get("execution_mode") == "synthetic_fixture" for r in results)
    notice_text = (
        "<b>Scope & Honesty Notice:</b> This PDF was generated offline by <i>scripts/export_pdf_report.py</i> using "
        "<i>scripts/verify_evidence.py</i>. "
        + (
            "One or more input manifests are explicitly tagged <b>synthetic_fixture</b> (NOT a live AWS drill). "
            if is_synth
            else "Verify live AWS manifests against the immutable S3 Object Lock bucket and direct-API teardown logs."
        )
    )
    story.append(Paragraph(notice_text, body_style))
    story.append(Spacer(1, 6))

    # Manifest Verification Table
    story.append(Paragraph("1. Verified JSON Evidence Manifests", h2_style))
    table_data: list[list[Any]] = [
        [
            Paragraph("<b>File</b>", cell_style),
            Paragraph("<b>Schema</b>", cell_style),
            Paragraph("<b>Status</b>", cell_style),
            Paragraph("<b>Declared Verdict</b>", cell_style),
            Paragraph("<b>SHA-256 (prefix)</b>", cell_style),
        ]
    ]
    for r in results:
        sha = str(r.get("computed_hash") or r.get("declared_hash") or "N/A")
        table_data.append(
            [
                Paragraph(Path(str(r.get("file", "unknown"))).name, cell_style),
                Paragraph(str(r.get("schema_version") or "—"), cell_style),
                Paragraph(str(r.get("status") or "UNKNOWN"), cell_style),
                Paragraph(str(r.get("declared_verdict") or "—"), cell_style),
                Paragraph(f"{sha[:16]}…" if len(sha) > 16 else sha, cell_style),
            ]
        )

    tbl = Table(table_data, colWidths=[48 * mm, 34 * mm, 34 * mm, 26 * mm, 36 * mm], repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(tbl)

    # Hash-Chain & Findings
    story.append(Paragraph("2. Cryptographic & Semantic Findings", h2_style))
    chain_ok = (overall_exit == 0)
    story.append(Paragraph(f"Multi-run SHA-256 hash-chain continuity: <b>{'INTACT' if chain_ok else 'BROKEN'}</b>", body_style))
    for r in results:
        errs = r.get("reasons") or []
        fname = Path(str(r.get("file", "unknown"))).name
        if errs:
            story.append(Paragraph(f"• <b>{fname}</b>: {'; '.join(str(e) for e in errs)}", body_style))
        else:
            story.append(Paragraph(f"• <b>{fname}</b>: Passed canonical SHA-256 and semantic reconciliation.", body_style))

    # Optional Supporting PDFs Fingerprints
    if supporting_pdfs:
        story.append(Paragraph("3. Attached Supporting PDF Fingerprints", h2_style))
        pdf_rows: list[list[Any]] = [
            [
                Paragraph("<b>PDF Filename</b>", cell_style),
                Paragraph("<b>Size (bytes)</b>", cell_style),
                Paragraph("<b>SHA-256 Digest</b>", cell_style),
            ]
        ]
        for sp in supporting_pdfs:
            pdf_rows.append(
                [
                    Paragraph(sp.name, cell_style),
                    Paragraph(str(sp.stat().st_size), cell_style),
                    Paragraph(sha256_file(sp), cell_style),
                ]
            )
        ptbl = Table(pdf_rows, colWidths=[58 * mm, 26 * mm, 94 * mm], repeatRows=1)
        ptbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(ptbl)

    doc.build(story)
    return {"output_pdf": str(output_pdf), "exit_code": overall_exit, "status": overall_status, "manifests": len(results)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a binary PDF Audit Dossier from RestoreProof JSON manifests.")
    parser.add_argument("manifests", nargs="+", help="One or more JSON evidence manifest files.")
    parser.add_argument("-o", "--output", required=True, help="Output PDF file path.")
    parser.add_argument("--attach-pdf", action="append", default=[], help="Optional supporting PDF file(s) to fingerprint.")
    parser.add_argument("--fail-on-tamper", action="store_true", help="Exit with verifier error code if verification fails.")
    args = parser.parse_args(argv)

    res = generate_pdf_report(
        manifest_paths=[Path(m) for m in args.manifests],
        output_pdf=Path(args.output),
        supporting_pdfs=[Path(p) for p in args.attach_pdf],
    )
    print(f"Wrote PDF Audit Dossier: {res['output_pdf']} ({res['status']})")
    if args.fail_on_tamper and res["exit_code"] != 0:
        return res["exit_code"]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
