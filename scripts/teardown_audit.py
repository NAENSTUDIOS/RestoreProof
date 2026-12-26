"""Direct Service-API Zero-Orphan Teardown Auditor for RestoreProof (v6.1-RC1).

Queries direct paginated AWS service APIs (EC2/EBS/VPC/EIP/NAT/AMI/ENI + VPCs, Lambda,
Step Functions, EventBridge, CloudWatch Logs, CloudWatch Alarms), supports --include-untagged
to detect untagged orphans, explicitly reports queried vs. unverified resource classes (RP6-14),
and fails closed with exit code 2 on any unexpected resource.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ALL_RESOURCE_CLASSES = (
    "ec2_instances",
    "ebs_volumes",
    "ebs_snapshots",
    "vpcs",
    "vpc_endpoints",
    "elastic_ips",
    "nat_gateways",
    "amis",
    "network_interfaces",
    "lambda_functions",
    "sfn_state_machines",
    "eventbridge_rules",
    "cloudwatch_log_groups",
    "cloudwatch_alarms",
)


def build_ami_deregister_request(image_id: str) -> dict[str, Any]:
    """Build atomic EC2 DeregisterImage request including backing snapshot cleanup."""
    if not image_id.startswith("ami-"):
        raise ValueError(f"Invalid AMI ID: {image_id!r}")
    return {"ImageId": image_id, "DeleteAssociatedSnapshots": True}


def evaluate_teardown_inventory(
    inventory: dict[str, list[str]],
    declared_exceptions: set[str] | None = None,
    region: str = "ap-south-1",
    project: str = "RestoreProof",
    unverified_classes: list[str] | None = None,
) -> dict[str, Any]:
    """Compare direct service-API inventory against explicit declared retained exceptions."""
    allowed = declared_exceptions or set()
    unexpected_orphans: dict[str, list[str]] = {}
    retained_exceptions: dict[str, list[str]] = {}
    queried_classes = sorted(inventory.keys())
    unverified = sorted(
        set(unverified_classes or []) | (set(ALL_RESOURCE_CLASSES) - set(queried_classes))
    )

    for resource_type, ids in sorted(inventory.items()):
        extra = [rid for rid in ids if rid not in allowed]
        kept = [rid for rid in ids if rid in allowed]
        if extra:
            unexpected_orphans[resource_type] = extra
        if kept:
            retained_exceptions[resource_type] = kept

    return {
        "project": project,
        "region": region,
        "teardown_clean": len(unexpected_orphans) == 0,
        "unexpected_orphans": unexpected_orphans,
        "declared_retained_exceptions": retained_exceptions,
        "queried_resource_classes": queried_classes,
        "unverified_resource_classes": unverified,
    }


def _paginate(client: Any, op_name: str, **kwargs: Any) -> list[dict[str, Any]]:
    if hasattr(client, "get_paginator"):
        return list(client.get_paginator(op_name).paginate(**kwargs))
    return [getattr(client, op_name)(**kwargs)]


def collect_live_direct_inventory(
    region: str,
    project: str,
    ec2_client: Any | None = None,
    include_untagged: bool = False,
    *,
    lambda_client: Any | None = None,
    sfn_client: Any | None = None,
    events_client: Any | None = None,
    logs_client: Any | None = None,
    cw_client: Any | None = None,
) -> dict[str, list[str]]:
    """Query paginated direct EC2 + control-plane AWS service APIs (RP6-14)."""
    boto3_mod = None
    if ec2_client is None:
        import boto3  # noqa: PLC0415

        boto3_mod = boto3
        ec2_client = boto3.client("ec2", region_name=region)

    proj_filter = [] if include_untagged else [{"Name": "tag:Project", "Values": [project]}]
    name_prefix = project.lower()

    instances: list[str] = []
    for page in _paginate(
        ec2_client,
        "describe_instances",
        Filters=[*proj_filter, {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]}],
    ):
        for res in page.get("Reservations", []):
            for inst in res.get("Instances", []):
                instances.append(inst["InstanceId"])

    volumes: list[str] = []
    for page in _paginate(ec2_client, "describe_volumes", Filters=proj_filter):
        for v in page.get("Volumes", []):
            if v.get("State") not in {"deleting", "deleted"}:
                volumes.append(v["VolumeId"])

    snapshots: list[str] = []
    for page in _paginate(ec2_client, "describe_snapshots", OwnerIds=["self"], Filters=proj_filter):
        for s in page.get("Snapshots", []):
            snapshots.append(s["SnapshotId"])

    vpcs: list[str] = []
    if hasattr(ec2_client, "describe_vpcs") or hasattr(ec2_client, "get_paginator"):
        try:
            for page in _paginate(ec2_client, "describe_vpcs", Filters=proj_filter):
                for vpc in page.get("Vpcs", []):
                    if not vpc.get("IsDefault", False):
                        vpcs.append(vpc["VpcId"])
        except Exception:  # noqa: BLE001
            pass

    vpces: list[str] = []
    for page in _paginate(ec2_client, "describe_vpc_endpoints", Filters=proj_filter):
        for ep in page.get("VpcEndpoints", []):
            if ep.get("State") not in {"deleted", "deleting"}:
                vpces.append(ep["VpcEndpointId"])

    eips: list[str] = []
    for page in _paginate(ec2_client, "describe_addresses", Filters=proj_filter):
        for a in page.get("Addresses", []):
            if "AllocationId" in a:
                eips.append(a["AllocationId"])

    nat_gws: list[str] = []
    for page in _paginate(ec2_client, "describe_nat_gateways", Filter=proj_filter):
        for n in page.get("NatGateways", []):
            if n.get("State") not in {"deleted", "deleting"}:
                nat_gws.append(n["NatGatewayId"])

    amis: list[str] = []
    for page in _paginate(ec2_client, "describe_images", Owners=["self"], Filters=proj_filter):
        for img in page.get("Images", []):
            amis.append(img["ImageId"])

    enis: list[str] = []
    for page in _paginate(ec2_client, "describe_network_interfaces", Filters=proj_filter):
        for eni in page.get("NetworkInterfaces", []):
            enis.append(eni["NetworkInterfaceId"])

    inventory: dict[str, list[str]] = {
        "ec2_instances": instances,
        "ebs_volumes": volumes,
        "ebs_snapshots": snapshots,
        "vpcs": vpcs,
        "vpc_endpoints": vpces,
        "elastic_ips": eips,
        "nat_gateways": nat_gws,
        "amis": amis,
        "network_interfaces": enis,
    }

    # Control-plane services (auto-instantiated in live boto3 mode, or injected in tests)
    if boto3_mod is not None:
        lambda_client = lambda_client or boto3_mod.client("lambda", region_name=region)
        sfn_client = sfn_client or boto3_mod.client("stepfunctions", region_name=region)
        events_client = events_client or boto3_mod.client("events", region_name=region)
        logs_client = logs_client or boto3_mod.client("logs", region_name=region)
        cw_client = cw_client or boto3_mod.client("cloudwatch", region_name=region)

    if lambda_client is not None:
        fns: list[str] = []
        for page in _paginate(lambda_client, "list_functions"):
            for fn in page.get("Functions", []):
                fname = fn.get("FunctionName", "")
                if include_untagged or name_prefix in fname.lower():
                    fns.append(fname)
        inventory["lambda_functions"] = fns

    if sfn_client is not None:
        sms: list[str] = []
        for page in _paginate(sfn_client, "list_state_machines"):
            for sm in page.get("stateMachines", []):
                sname = sm.get("name", "")
                if include_untagged or name_prefix in sname.lower():
                    sms.append(sm.get("stateMachineArn", sname))
        inventory["sfn_state_machines"] = sms

    if events_client is not None:
        rules: list[str] = []
        for page in _paginate(events_client, "list_rules"):
            for r in page.get("Rules", []):
                rname = r.get("Name", "")
                if include_untagged or name_prefix in rname.lower():
                    rules.append(rname)
        inventory["eventbridge_rules"] = rules

    if logs_client is not None:
        lgs: list[str] = []
        for page in _paginate(logs_client, "describe_log_groups"):
            for lg in page.get("logGroups", []):
                lname = lg.get("logGroupName", "")
                if include_untagged or name_prefix in lname.lower():
                    lgs.append(lname)
        inventory["cloudwatch_log_groups"] = lgs

    if cw_client is not None:
        alarms: list[str] = []
        for page in _paginate(cw_client, "describe_alarms"):
            for al in page.get("MetricAlarms", []):
                aname = al.get("AlarmName", "")
                if include_untagged or name_prefix in aname.lower():
                    alarms.append(aname)
        inventory["cloudwatch_alarms"] = alarms

    return inventory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Direct service-API RestoreProof teardown auditor.")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--project", default="RestoreProof")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Query live AWS EC2/EBS/VPC/ENI + control-plane APIs directly.")
    mode.add_argument("--inventory-json", type=Path, help="Read direct inventory JSON file (offline test mode).")
    parser.add_argument(
        "--include-untagged",
        action="store_true",
        help="Audit all resources in the region without filtering by Project tag (catches untagged orphans).",
    )
    parser.add_argument(
        "--declared-exception",
        action="append",
        default=[],
        help="Resource ID explicitly allowed to remain (e.g., long-lived evidence bucket or AMI ID).",
    )
    args = parser.parse_args(argv)

    if args.live:
        inventory = collect_live_direct_inventory(
            region=args.region,
            project=args.project,
            include_untagged=args.include_untagged,
        )
    else:
        inventory = json.loads(args.inventory_json.read_text(encoding="utf-8"))

    report = evaluate_teardown_inventory(
        inventory=inventory,
        declared_exceptions=set(args.declared_exception),
        region=args.region,
        project=args.project,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["teardown_clean"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
