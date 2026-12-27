"""Zero-dependency 24-rule Policy-as-Code static auditor for RestoreProof IaC, Packer, ASL, and CI (v6.1-RC1)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SHA40_RE = re.compile(r"uses:\s*[\w.-]+/[\w.-]+(?:/[\w.-]+)*@([0-9a-f]{40})(?:\s|#|$)")
USES_RE = re.compile(r"uses:\s*([^\s#]+)")


def _strip_hcl_comments(text: str) -> str:
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith(("#", "//"))
    )


def _read_tf_dir(rel_dir: str) -> str:
    d = ROOT / rel_dir
    return "\n".join(_strip_hcl_comments(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.tf")))


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def run_audit() -> dict[str, Any]:
    bo_tf = _read_tf_dir("infra/bootstrap-oidc")
    ev_tf = _read_tf_dir("infra/evidence")
    cl_tf = _read_tf_dir("infra/cleanroom")
    pkr = _strip_hcl_comments(_read("packer/validator-ami.pkr.hcl"))
    orch = _read("lambdas/orchestrator.py")
    reaper = _read("lambdas/orphan_reaper.py")
    teardown = _read("scripts/teardown_audit.py")
    asl = json.loads(_read("statemachine/restoreproof_drill.asl.json"))
    ep_wf = _read(".github/workflows/ephemeral-ops.yml")
    ci_yml = _read(".github/workflows/ci.yml")

    results: list[dict[str, Any]] = []

    def check(policy_id: str, name: str, passed: bool, detail: Any = None) -> None:
        item: dict[str, Any] = {"id": policy_id, "name": name, "passed": bool(passed)}
        if detail is not None:
            item["detail"] = detail
        results.append(item)

    check("POL-01", "S3 Evidence Vault Object Lock + BucketOwnerEnforced",
          "object_lock_enabled" in ev_tf and "GOVERNANCE" in ev_tf and "BucketOwnerEnforced" in ev_tf and "block_public_acls" in ev_tf)
    check("POL-02", "S3 Explicit Deny on BypassGovernanceRetention & PutObjectRetention",
          "s3:BypassGovernanceRetention" in ev_tf and "s3:PutObjectRetention" in ev_tf and '"Deny"' in ev_tf)
    check("POL-03", "S3 Mandatory VPCE Evidence-Writer Gate (vpce_locked default or bootstrap_deny_writes)",
          "evidence_writer_mode" in ev_tf and 'default     = "vpce_locked"' in ev_tf and "bootstrap_deny_writes" in ev_tf
          and "aws:PrincipalArn" in ev_tf and "aws:SourceVpce" in ev_tf and "/runs/*" in ev_tf and "/ssm-logs/*" in ev_tf)
    check("POL-04", "S3 1-Day Abort Incomplete Multipart Upload Lifecycle",
          "abort_incomplete_multipart_upload" in ev_tf and 'status = "Enabled"' in ev_tf and re.search(r"days_after_initiation\s*=\s*1\b", ev_tf) is not None)
    check("POL-05", "Zero NAT Gateways in Cleanroom VPC",
          'resource "aws_nat_gateway"' not in cl_tf)
    lease_guard = reaper[reaper.index("def _check_lease_protection("):reaper.index("def is_reapable_candidate(")]
    check("POL-06", "Dedicated Reaper Role and Mandatory Expiry + Terminal Step Functions Two-Factor Gate",
          'resource "aws_iam_role" "reaper"' in cl_tf
          and re.search(r"role\s*=\s*aws_iam_role\.reaper\.arn", cl_tf) is not None
          and "states:ListExecutions" in cl_tf
          and "states:DescribeExecution" in cl_tf
          and "STATE_MACHINE_ARN" in cl_tf
          and "LEASE_BUCKET" in cl_tf
          and "leases/*" in cl_tf
          and "lease_expires_utc" in lease_guard
          and "verified_non_running_execution_arns" in lease_guard
          and "reaper_eligible" not in lease_guard
          and "STATE_MACHINE_ARN_NOT_CONFIGURED" in reaper)
    check("POL-07", "7-Day CloudWatch Log Retention Across All Cleanroom Log Groups",
          len(re.findall(r"retention_in_days\s*=\s*7\b", cl_tf)) >= 3)
    check("POL-08", "IMDSv2 Required (HttpTokens=required, HopLimit=1, Packer imds_support=v2.0)",
          '"HttpTokens": "required"' in orch and '"HttpPutResponseHopLimit": 1' in orch and re.search(r'imds_support\s*=\s*"v2\.0"', pkr) is not None)
    check("POL-09", "EBS Volume & Packer Boot Encryption Enforced",
          '"Encrypted": True' in orch and re.search(r"encrypt_boot\s*=\s*true\b", pkr) is not None)
    check("POL-10", "Standard T4g CPU Credits (Blocks Unlimited Surplus Billing)",
          '"CpuCredits": "standard"' in orch and re.search(r"enable_unlimited_credits\s*=\s*false\b", pkr) is not None)
    states = asl.get("States", {})
    check("POL-11", "Fully Async Step Functions Lifecycle (Success + Failure Cleanup Verification)",
          all(s in states for s in (
              "WaitForSnapshots", "PollCleanroomReady", "PollSsmReady", "WaitForValidation",
              "CleanupCleanroomOnSuccess", "VerifyCleanupComplete",
              "CleanupCleanroomOnFailure", "WaitForFailureCleanupVerification",
              "VerifyFailureCleanupComplete", "IsFailureCleanupVerified", "CleanupFailedAlert",
          ))
          and "Retry" in states.get("CleanupCleanroomOnSuccess", {})
          and "Catch" in states.get("CleanupCleanroomOnSuccess", {}))
    unpinned: list[str] = []
    wf_dir = ROOT / ".github/workflows"
    for wf in sorted(list(wf_dir.glob("*.yml")) + list(wf_dir.glob("*.yaml"))):
        for line in wf.read_text(encoding="utf-8").splitlines():
            m = USES_RE.search(line)
            if m and not SHA40_RE.search(line):
                unpinned.append(f"{wf.name}: {m.group(1)}")
    check("POL-12", "All GitHub Actions Pinned to 40-Character Commit SHAs", len(unpinned) == 0, detail=unpinned)
    check("POL-13", "All Three Terraform Roots Use S3 Remote State with Native Lockfiles",
          'required_version = ">= 1.10.0"' in bo_tf
          and 'tf_state_bucket_name' in bo_tf
          and 'backend "s3" {}' in bo_tf
          and 'backend "s3" {}' in ev_tf
          and 'backend "s3" {}' in cl_tf)
    check("POL-14", "Separate Plan vs Apply OIDC Roles & Per-Job id-token: write",
          "AWS_TERRAFORM_PLAN_ROLE_ARN" in ep_wf and "AWS_TERRAFORM_APPLY_ROLE_ARN" in ep_wf and ep_wf.count("id-token: write") >= 2)
    check("POL-15", "Packer Uses path.root Sources, Verified PG17 Digest, and Explicit Retained-AMI Snapshot Lifecycle",
          "${path.root}/../scripts/" in pkr and "REPLACE_WITH" not in pkr and "validation {" in pkr
          and re.search(r"force_delete_snapshot\\s*=\\s*false\\b", pkr) is not None)
    check("POL-16", "Orchestrator Emits Unified Strict restoreproof.evidence.v1 Schema & Rejects Unimplemented QUIESCED",
          '"schema_version": "restoreproof.evidence.v1"' in orch and 'ALLOWED_SNAPSHOT_MODES = {"CRASH_CONSISTENT"}' in orch)

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scripts.structural_audit import audit_asl_graph  # noqa: PLC0415

    check(
        "POL-17",
        "CloudWatch Metric Alarms Configured for SFN, Orchestrator, and Reaper",
        'resource "aws_cloudwatch_metric_alarm" "sfn_executions_failed"' in cl_tf
        and 'resource "aws_cloudwatch_metric_alarm" "orchestrator_errors"' in cl_tf
        and 'resource "aws_cloudwatch_metric_alarm" "reaper_errors"' in cl_tf,
    )
    check(
        "POL-18",
        "Structured JSON Logging Present in Orchestrator & Orphan Reaper",
        "def _log_json(" in orch and "def _log_json(" in reaper,
    )
    check(
        "POL-19",
        "Structural ASL Directed-Graph & Poll-Persistence Audit (Zero Broken/Unreachable States)",
        bool(audit_asl_graph()["passed"]),
    )
    check(
        "POL-20",
        "Supply-Chain Lockfile Automation & CI Checkov/TFLint Structural Gates",
        (ROOT / "scripts" / "generate_lockfiles.py").exists()
        and "checkov" in ci_yml
        and "tflint" in ci_yml
        and "structural_audit.py" in ci_yml,
    )
    check(
        "POL-21",
        "Bootstrap IAM Splits Global IAM/Budgets from ap-south-1 Regional Statement & Enforces Non-Wildcard OIDC Sub",
        "RestoreProofRegionalInfrastructure" in bo_tf
        and "RestoreProofScopedGlobalIAM" in bo_tf
        and "RestoreProofScopedGlobalBudgets" in bo_tf
        and '"iam:*"' not in bo_tf
        and '"budgets:*"' not in bo_tf
        and "github_oidc_sub_plan" in bo_tf
        and "github_oidc_sub_apply" in bo_tf
        and '!strcontains(var.github_oidc_sub_plan, "*")' in bo_tf,
    )
    check(
        "POL-22",
        "Ephemeral-Ops Supplies All Four Required TF_VAR_* Inputs with Fail-Closed Preflight",
        all(
            token in ep_wf
            for token in (
                "TF_VAR_evidence_bucket_name",
                "TF_VAR_evidence_bucket_arn",
                "TF_VAR_validator_ami_id",
                "TF_VAR_budget_alert_email",
                "RESTOREPROOF_EVIDENCE_BUCKET_NAME",
                "RESTOREPROOF_EVIDENCE_BUCKET_ARN",
                "RESTOREPROOF_VALIDATOR_AMI_ID",
                "RESTOREPROOF_BUDGET_ALERT_EMAIL",
                "generate_lockfiles.py --strict",
            )
        ),
    )
    check(
        "POL-23",
        "Orchestrator Has S3 GetObject/GetObjectVersion/GetObjectRetention on runs/* and Control-Plane State",
        "VerifyDiagnosticLogs" in cl_tf and "VerifyPublishedEvidenceVersionsAndRetention" in cl_tf and '"s3:GetObjectVersion"' in cl_tf and "ssm-logs/*" in cl_tf,
    )
    check(
        "POL-24",
        "Strict SSM Proof, Exact Snapshot Cardinality, and Complete Fail-Closed Teardown Inventory",
        'SSM_RESULT_SCHEMA_VERSION = "restoreproof.ssm_result.v1"' in orch
        and "len(snaps) != 2" in orch
        and 'snap.get("StartTime")' in orch
        and "_parse_utc_datetime" in orch
        and "source_volume_ids" in orch
        and 'snap.get("VolumeId")' in orch
        and 'snap.get("SnapshotId")' in orch
        and 'actions   = ["ssm:*", "ssmmessages:*"]' not in cl_tf
        and all(action in cl_tf for action in (
            "ssm:UpdateInstanceInformation",
            "ssm:GetDocument",
            "ssm:ListInstanceAssociations",
            "ssm:UpdateInstanceAssociationStatus",
            "ssmmessages:CreateControlChannel",
            "ssmmessages:CreateDataChannel",
            "ssmmessages:OpenControlChannel",
            "ssmmessages:OpenDataChannel",
        ))
        and "validator_root_volume_id" in orch
        and "internet_gateways" in teardown
        and "route_tables" in teardown
        and "route_table_associations" in teardown
        and "default_security_groups" in teardown
        and "security_group_rules" in teardown
        and "iam_roles" in teardown
        and "s3_buckets" in teardown
        and "eventbridge_targets" in teardown
        and "len(unverified) == 0" in teardown,
    )

    passed = sum(1 for r in results if r["passed"])
    failed = len(results) - passed
    return {"policies_checked": len(results), "passed": passed, "failed": failed, "results": results}


def run_policy_audit() -> list[dict[str, Any]]:
    return run_audit()["results"]


def main() -> int:
    report = run_audit()
    print(json.dumps(report, indent=2))
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
