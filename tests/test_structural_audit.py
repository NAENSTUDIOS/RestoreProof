"""Structural graph, YAML AST, HCL brace-balance, lockfile CLI, and structured logging tests."""
from __future__ import annotations

import unittest

from lambdas import orchestrator, orphan_reaper
from scripts.generate_lockfiles import check_lockfiles, main as lockfile_main
from scripts.structural_audit import audit_asl_graph, audit_compose_and_hcl, audit_workflows_yaml, run_structural_audit


class StructuralAuditTests(unittest.TestCase):
    def test_asl_directed_graph_has_zero_broken_or_unreachable_states(self) -> None:
        res = audit_asl_graph()
        self.assertTrue(res["passed"], msg=f"ASL graph errors: {res['errors']}")
        self.assertEqual(res["unreachable"], [])
        self.assertGreaterEqual(res["state_count"], 20)

    def test_workflows_yaml_ast_and_compose_hcl_structural_checks_pass(self) -> None:
        wf = audit_workflows_yaml()
        self.assertTrue(wf["passed"], msg=f"Workflow YAML errors: {wf['errors']}")
        hcl = audit_compose_and_hcl()
        self.assertTrue(hcl["passed"], msg=f"Compose/HCL errors: {hcl['errors']}")
        full = run_structural_audit()
        self.assertTrue(full["passed"])

    def test_supply_chain_lockfile_checker_runs_cleanly_offline(self) -> None:
        report = check_lockfiles()
        self.assertIn("requirements_lock", report)
        self.assertIn("terraform_evidence_lock", report)
        self.assertIn("terraform_cleanroom_lock", report)
        self.assertEqual(lockfile_main([]), 0)

    def test_structured_json_log_helpers_callable(self) -> None:
        self.assertTrue(callable(getattr(orchestrator, "_log_json", None)))
        self.assertTrue(callable(getattr(orphan_reaper, "_log_json", None)))
        orchestrator._log_json("unit_test_ping", run_id="r-test")
        orphan_reaper._log_json("unit_test_ping", evaluated=0)


if __name__ == "__main__":
    unittest.main()
