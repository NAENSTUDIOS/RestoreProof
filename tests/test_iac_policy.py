from __future__ import annotations

import unittest

from scripts.iac_policy_audit import run_policy_audit


class IaCPolicyAuditTests(unittest.TestCase):
    def test_all_20_security_finops_observability_and_lifecycle_policies_pass(self) -> None:
        results = run_policy_audit()
        self.assertEqual(len(results), 24)
        for policy in results:
            with self.subTest(policy=policy["id"], name=policy["name"]):
                self.assertTrue(policy["passed"], msg=f"Policy failed: {policy}")


if __name__ == "__main__":
    unittest.main()
