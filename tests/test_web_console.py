from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from lambdas.orchestrator import build_evidence_manifest
from scripts.verify_evidence import canonical_json_bytes

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")


class EvidenceConsoleContractTests(unittest.TestCase):
    def test_all_navigation_pages_exist(self) -> None:
        for page in ("overview", "evidence", "checks", "guide", "compliance", "runbook"):
            with self.subTest(page=page):
                self.assertIn(f'id="page-{page}"', HTML)
                self.assertIn(f'data-page="{page}"', HTML)

    def test_no_internal_audit_ids_or_cost_leaks_in_public_console(self) -> None:
        for forbidden in ("RP-INFRA-", "RP-RUN-", "RP-AUD-", "₹6.14", "₹1,759", "page-architecture", "page-cost"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, HTML)

    def test_guided_tour_is_accessible_and_replayable(self) -> None:
        self.assertIn('role="dialog"', HTML)
        self.assertIn('aria-modal="true"', HTML)
        self.assertIn('id="tourButton"', HTML)
        self.assertIn('id="tourSkip"', HTML)
        self.assertIn('id="tourBack"', HTML)
        self.assertIn('id="tourNext"', HTML)
        self.assertIn('const tourSteps = [', HTML)

    def test_beginner_and_engineer_modes_are_available(self) -> None:
        self.assertIn('id="beginnerMode"', HTML)
        self.assertIn('>Beginner</button>', HTML)
        self.assertIn('id="engineerMode"', HTML)
        self.assertIn('>Engineer</button>', HTML)
        self.assertIn('body.engineer-mode .advanced-only', HTML)

    def test_console_has_no_preloaded_success_claims(self) -> None:
        self.assertNotIn("EMBEDDED_OUTBOX_EVIDENCE", HTML)
        self.assertNotIn("20 / 20 PASS", HTML)
        self.assertNotIn("12 PASS", HTML)
        self.assertIn("No recovery evidence is loaded yet", HTML)
        self.assertIn("AWAITING EVIDENCE", HTML)

    def test_browser_only_import_and_no_remote_dependencies(self) -> None:
        self.assertIn('id="evidenceFiles"', HTML)
        self.assertIn('file.text()', HTML)
        self.assertIn("Nothing is sent to RestoreProof, NAENSTUDIOS or AWS", HTML)
        self.assertNotRegex(HTML, r"<script[^>]+src=|<link[^>]+stylesheet")
        self.assertNotRegex(HTML, r"fetch\s*\(|XMLHttpRequest|WebSocket\s*\(")

    def test_loaded_file_content_is_escaped_before_insertion(self) -> None:
        self.assertIn("function escapeHtml(value)", HTML)
        self.assertIn("escapeHtml(artifact.name)", HTML)
        self.assertIn("escapeHtml(JSON.stringify(artifact.data,null,2))", HTML)
        self.assertIn("escapeHtml(c.detail)", HTML)

    def test_local_and_aws_manifest_schemas_are_distinguished(self) -> None:
        self.assertIn('"LOCAL FILE"', HTML)
        self.assertIn('"AWS-CLAIMED"', HTML)
        self.assertIn('"SYNTHETIC FIXTURE"', HTML)
        self.assertIn('"restoreproof-evidence/"', HTML)
        self.assertIn('"restoreproof.evidence.v1"', HTML)
        self.assertIn('"expected_acknowledged_sequence"', HTML)
        self.assertIn('"highest_contiguous_sequence"', HTML)
        self.assertIn("not authenticated by this static viewer", HTML)

    def test_aws_manifest_type_matches_render_checks_and_rejects_duplicate_keys(self) -> None:
        self.assertIn('type:"RestoreProof AWS manifest format"', HTML)
        self.assertIn('else if (c.type === "RestoreProof AWS manifest format")', HTML)
        self.assertIn('FORGED VERDICT DETECTED', HTML)
        self.assertIn('function hasDuplicateJsonKeys(src)', HTML)
        self.assertIn('VERIFIED_ZERO_ORPHANS', HTML)

    def test_stage2_schema_embedded_in_browser_is_byte_semantically_identical_to_source_schema(self) -> None:
        tag = '<script id="restoreproof-stage2-schema" type="application/schema+json">'
        self.assertIn(tag, HTML)
        start = HTML.index(tag) + len(tag)
        end = HTML.index("</script>", start)
        embedded = json.loads(HTML[start:end])
        source = json.loads((ROOT / "schemas" / "evidence.v1.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(embedded, source)

    def test_browser_stage2_validator_matches_schema_for_valid_and_adversarial_manifests(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node binary not installed in environment")
        tag = '<script id="restoreproof-stage2-schema" type="application/schema+json">'
        start = HTML.index(tag) + len(tag)
        end = HTML.index("</script>", start)
        schema = json.loads(HTML[start:end])

        type_start = HTML.index("function jsonSchemaTypeMatches(")
        type_end = HTML.index(chr(10) + "      }", type_start) + len(chr(10) + "      }")
        fn_type = HTML[type_start:type_end]
        fn_start = HTML.index("function validateJsonSchema(")
        fn_end = HTML.index(chr(10) + "      }", fn_start) + len(chr(10) + "      }")
        fn_schema = HTML[fn_start:fn_end]
        stage_start = HTML.index("function validateStage2Manifest(")
        stage_end = HTML.index(chr(10) + "      }", stage_start) + len(chr(10) + "      }")
        fn_stage2 = HTML[stage_start:stage_end]

        fixture = json.loads((ROOT / "fixtures" / "synthetic_scenarios" / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        js = f"""
const payload = JSON.parse(process.argv[1]);
const STAGE2_SCHEMA = payload.schema;
{fn_type}
{fn_schema}
{fn_stage2}
const copy = value => JSON.parse(JSON.stringify(value));
const missing = copy(payload.fixture); delete missing.evidence_status;
const extra = copy(payload.fixture); extra.injected = true;
const badVersion = copy(payload.fixture); badVersion.schema_version = "restoreproof.evidence.v2";
const badPhase = copy(payload.fixture); badPhase.phase_timings.injected = 1;
const badChecks = copy(payload.fixture); badChecks.checks.pg_checksums_exit_code = true;
const badDigestAlias = copy(payload.fixture); badDigestAlias.manifest_sha256 = "0".repeat(64);
const out = {{
  valid: validateStage2Manifest(payload.fixture),
  missing: validateStage2Manifest(missing),
  extra: validateStage2Manifest(extra),
  badVersion: validateStage2Manifest(badVersion),
  badPhase: validateStage2Manifest(badPhase),
  badChecks: validateStage2Manifest(badChecks),
  badDigestAlias: validateStage2Manifest(badDigestAlias)
}};
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            [node, "-e", js, json.dumps({"schema": schema, "fixture": fixture})],
            capture_output=True, text=True, check=True,
        )
        result = json.loads(proc.stdout)
        self.assertEqual(result["valid"], [])
        for case in ("missing", "extra", "badVersion", "badPhase", "badChecks", "badDigestAlias"):
            with self.subTest(case=case):
                self.assertTrue(result[case], f"Browser validator failed to reject {case}")

    def test_rto_and_rpo_are_not_invented(self) -> None:
        self.assertIn('if (d.rto_seconds !== undefined)', HTML)
        self.assertIn("RPO is not calculated from a sequence watermark alone", (ROOT / "docs" / "console-guide.md").read_text(encoding="utf-8"))

    def test_destructive_local_volume_cleanup_is_warned(self) -> None:
        self.assertIn("Destructive cleanup", HTML)
        self.assertIn("permanently deletes the local Docker data volumes", HTML)

    def test_manifest_checksum_failure_cannot_be_reported_as_pass(self) -> None:
        self.assertIn('String(data.checksum_status).toUpperCase() === "PASS"', HTML)
        self.assertIn('String(data.checksum_status).toUpperCase() !== "PASS"', HTML)

    def test_all_html_element_ids_are_unique(self) -> None:
        ids = re.findall(r'\bid="([^"]+)"', HTML)
        self.assertGreaterEqual(len(ids), 47)
        self.assertEqual(len(ids), len(set(ids)), f"Duplicate HTML IDs found: {[i for i in ids if ids.count(i) > 1]}")

    def test_inline_javascript_syntax_is_valid(self) -> None:
        match = re.search(r"<script>([\s\S]*?)</script>", HTML)
        self.assertIsNotNone(match, "Inline <script> block missing")
        node = shutil.which("node")
        if node is None:
            self.skipTest("node binary not installed in environment")
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=True) as tmp:
            tmp.write(match.group(1))
            tmp.flush()
            result = subprocess.run([node, "--check", tmp.name], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, msg=f"JS syntax error: {result.stderr}")

    def test_opt_in_synthetic_demo_button_does_not_autorun(self) -> None:
        self.assertIn('id="loadDemoBundle"', HTML)
        self.assertIn('"execution_mode": "synthetic_fixture"', HTML)
        self.assertNotIn('loadDemoBundle();', HTML)

    def test_web_crypto_sha256_and_interactive_pipeline_present(self) -> None:
        self.assertIn('crypto.subtle.digest("SHA-256"', HTML)
        self.assertIn('CRYPTO SHA-256 MISMATCH (TAMPERED)', HTML)
        self.assertIn('Simulate 1-byte tamper', HTML)
        self.assertIn('id="pipelineExplorer"', HTML)

    def test_cross_runtime_node_vs_python_canonical_sha256_and_duplicate_key_parity(self) -> None:
        """RP-AUD-16: Verify browser JS canonicalStringify + duplicate-key scanner match Python verifier byte-for-byte."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node binary not installed in environment")

        fn_canon = re.search(r"(function canonicalStringify\(value\)\s*\{[\s\S]*?\n      \})", HTML)
        fn_dup = re.search(r"(function hasDuplicateJsonKeys\(src\)\s*\{[\s\S]*?\n      \})", HTML)
        self.assertIsNotNone(fn_canon, "canonicalStringify not found in web/index.html")
        self.assertIsNotNone(fn_dup, "hasDuplicateJsonKeys not found in web/index.html")

        fixture = json.loads((ROOT / "fixtures" / "synthetic_scenarios" / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        aws_manifest = build_evidence_manifest(
            run_id="run-parity-js",
            snapshot_mode="CRASH_CONSISTENT",
            rto_started_at="2026-12-24T00:00:00Z",
            rto_completed_at="2026-12-24T00:02:15Z",
            rto_seconds=135,
            expected_watermark=250,
            recovered_watermark=250,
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

        def _py_hash(obj: dict) -> str:
            stripped = {k: v for k, v in obj.items() if k not in {"evidence_sha256", "manifest_sha256", "signature"}}
            return hashlib.sha256(canonical_json_bytes(stripped)).hexdigest()

        js_harness = f"""
const crypto = require('crypto');
{fn_canon.group(1)}
{fn_dup.group(1)}
function hashObj(d) {{
  const stripped = {{}};
  for (const k of Object.keys(d)) {{
    if (k === 'evidence_sha256' || k === 'manifest_sha256' || k === 'signature') continue;
    stripped[k] = d[k];
  }}
  return crypto.createHash('sha256').update(Buffer.from(canonicalStringify(stripped), 'utf8')).digest('hex');
}}
const payload = JSON.parse(process.argv[1]);
const out = {{
  fixture_hash: hashObj(payload.fixture),
  aws_hash: hashObj(payload.aws),
  dup_true: hasDuplicateJsonKeys('{{"a":1,"a":2}}'),
  dup_false: hasDuplicateJsonKeys('{{"a":1,"b":{{"a":2}}}}')
}};
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            [node, "-e", js_harness, json.dumps({"fixture": fixture, "aws": aws_manifest})],
            capture_output=True,
            text=True,
            check=True,
        )
        res = json.loads(proc.stdout)
        self.assertEqual(res["fixture_hash"], _py_hash(fixture))
        self.assertEqual(res["aws_hash"], _py_hash(aws_manifest))
        self.assertEqual(res["aws_hash"], aws_manifest["evidence_sha256"])
        self.assertTrue(res["dup_true"])
        self.assertFalse(res["dup_false"])



    def test_browser_hash_chain_continuity_verifier(self) -> None:
        """Verify browser JS verifyHashChain detects both intact and broken multi-run hash chains."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node binary not installed in environment")
        fn_chain = re.search(r"(function verifyHashChain\(artifacts\)\s*\{[\s\S]*?\n      \})", HTML)
        self.assertIsNotNone(fn_chain, "verifyHashChain not found in web/index.html")
        f1 = json.loads((ROOT / "fixtures" / "synthetic_scenarios" / "01_synthetic_pass.json").read_text(encoding="utf-8"))
        f2 = json.loads((ROOT / "fixtures" / "synthetic_scenarios" / "02_synthetic_watermark_regression.json").read_text(encoding="utf-8"))
        f3 = json.loads((ROOT / "fixtures" / "synthetic_scenarios" / "03_synthetic_checksum_corruption.json").read_text(encoding="utf-8"))
        js = f"""
function shortHash(h) {{ return h; }}
{fn_chain.group(1)}
const [a, b, c] = JSON.parse(process.argv[1]);
const intact = verifyHashChain([{{name:'1.json', data:a}}, {{name:'2.json', data:b}}, {{name:'3.json', data:c}}]);
const broken = verifyHashChain([{{name:'1.json', data:a}}, {{name:'3.json', data:c}}]);
console.log(JSON.stringify({{intact, broken}}));
"""
        proc = subprocess.run([node, "-e", js, json.dumps([f1, f2, f3])], capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout)
        self.assertTrue(res["intact"]["intact"])
        self.assertEqual(res["intact"]["linked"], 2)
        self.assertFalse(res["broken"]["intact"])
        self.assertEqual(len(res["broken"]["broken"]), 1)


    def test_pdf_import_preview_and_print_export_supported(self) -> None:
        self.assertIn('accept=".json,.pdf,application/json,application/pdf"', HTML)
        self.assertIn('id="exportPdfReport"', HTML)
        self.assertIn('id="printReport"', HTML)
        self.assertIn('@media print', HTML)
        self.assertIn('header !== "%PDF-"', HTML)
        self.assertIn('Supporting PDF document', HTML)

if __name__ == "__main__":
    unittest.main()
