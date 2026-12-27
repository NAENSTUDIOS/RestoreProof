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
    # Regional EC2/VPC/EBS inventory
    "ec2_instances",
    "ebs_volumes",
    "ebs_snapshots",
    "vpcs",
    "subnets",
    "route_tables",
    "route_table_associations",
    "internet_gateways",
    "security_groups",
    "default_security_groups",
    "security_group_rules",
    "network_acls",
    "vpc_endpoints",
    "elastic_ips",
    "nat_gateways",
    "amis",
    "network_interfaces",
    # Regional control plane
    "lambda_functions",
    "sfn_state_machines",
    "eventbridge_rules",
    "eventbridge_targets",
    "cloudwatch_log_groups",
    "cloudwatch_alarms",
    # Account/global control plane and storage
    "iam_roles",
    "iam_policies",
    "iam_instance_profiles",
    "iam_oidc_providers",
    "aws_budgets",
    "s3_buckets",
)


def build_ami_deregister_request(image_id: str) -> dict[str, Any]:
    """Build atomic EC2 DeregisterImage request including backing snapshot cleanup."""
    if not image_id.startswith("ami-"):
        raise ValueError(f"Invalid AMI ID: {image_id!r}")
    return {"ImageId": image_id, "DeleteAssociatedSnapshots": True}


def subtract_inventory_baseline(
    current: dict[str, list[str]],
    baseline: dict[str, list[str]],
) -> dict[str, list[str]]:
    """Return new resource IDs relative to a complete account-wide inventory baseline.

    This is a change detector, not an ownership classifier. New resources still require
    manual ownership/creation-time verification before any deletion is authorized.
    """
    expected = set(ALL_RESOURCE_CLASSES)
    if not isinstance(baseline, dict) or set(baseline) != expected:
        missing = sorted(expected - set(baseline or {})) if isinstance(baseline, dict) else sorted(expected)
        extra = sorted(set(baseline) - expected) if isinstance(baseline, dict) else []
        raise ValueError(
            f"Baseline must contain exactly all {len(expected)} resource classes; "
            f"missing={missing}, extra={extra}"
        )
    if not isinstance(current, dict) or set(current) != expected:
        missing = sorted(expected - set(current or {})) if isinstance(current, dict) else sorted(expected)
        extra = sorted(set(current) - expected) if isinstance(current, dict) else []
        raise ValueError(
            f"Current inventory must contain exactly all {len(expected)} resource classes; "
            f"missing={missing}, extra={extra}"
        )

    delta: dict[str, list[str]] = {}
    for resource_type, baseline_ids in baseline.items():
        current_ids = current.get(resource_type)
        if not isinstance(baseline_ids, list) or any(not isinstance(item, str) or not item for item in baseline_ids):
            raise ValueError(f"Baseline class {resource_type!r} must contain only non-empty string IDs")
        if len(set(baseline_ids)) != len(baseline_ids):
            raise ValueError(f"Baseline class {resource_type!r} contains duplicate resource IDs")
        if current_ids is None:
            continue
        if not isinstance(current_ids, list) or any(not isinstance(item, str) or not item for item in current_ids):
            raise ValueError(f"Current class {resource_type!r} must contain only non-empty string IDs")
        if len(set(current_ids)) != len(current_ids):
            raise ValueError(f"Current class {resource_type!r} contains duplicate resource IDs")
        new_ids = sorted(set(current_ids) - set(baseline_ids))
        # Preserve the complete 29-class inventory contract even when a class has no delta.
        delta[resource_type] = new_ids
    return delta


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
        "teardown_clean": len(unexpected_orphans) == 0 and len(unverified) == 0,
        "unexpected_orphans": unexpected_orphans,
        "declared_retained_exceptions": retained_exceptions,
        "queried_resource_classes": queried_classes,
        "unverified_resource_classes": unverified,
    }


def _paginate(client: Any, op_name: str, **kwargs: Any) -> list[dict[str, Any]]:
    """Read every page using a botocore paginator or the operation's explicit continuation token."""
    if hasattr(client, "get_paginator"):
        return list(client.get_paginator(op_name).paginate(**kwargs))

    method = getattr(client, op_name)
    pages: list[dict[str, Any]] = []
    params = dict(kwargs)
    seen_tokens: set[str] = set()
    while True:
        page = method(**params)
        pages.append(page)
        token_key = next(
            (key for key in ("NextToken", "NextMarker", "NextContinuationToken", "nextToken", "next_marker") if page.get(key)),
            None,
        )
        if token_key is None and page.get("IsTruncated") is True:
            if page.get("Marker"):
                token_key = "Marker"
            else:
                raise RuntimeError(
                    f"{op_name} reported IsTruncated=true without a continuation Marker; refusing incomplete inventory."
                )
        if token_key is None:
            break
        token = str(page[token_key])
        if token in seen_tokens:
            raise RuntimeError(f"{op_name} returned a repeated pagination token; refusing an incomplete inventory.")
        seen_tokens.add(token)
        request_key = {
            "NextToken": "NextToken",
            "Marker": "Marker",
            "NextMarker": "Marker",
            "NextContinuationToken": "ContinuationToken",
            "nextToken": "nextToken",
            "next_marker": "Marker",
        }[token_key]
        params[request_key] = token
    return pages


def _is_not_found(exc: Exception, *codes: str) -> bool:
    code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
    message = str(exc)
    return any(code == expected or expected in message for expected in codes)


def _tag_map(tags: list[dict[str, Any]] | None) -> dict[str, str]:
    return {
        str(tag["Key"]): str(tag["Value"])
        for tag in (tags or [])
        if isinstance(tag, dict) and "Key" in tag and "Value" in tag
    }


def _include_named_or_tagged(
    name: str,
    tags: list[dict[str, Any]] | None,
    project: str,
    include_untagged: bool,
) -> bool:
    if include_untagged:
        return True
    tag_values = _tag_map(tags)
    return tag_values.get("Project") == project or project.lower() in name.lower()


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
    iam_client: Any | None = None,
    s3_client: Any | None = None,
    budgets_client: Any | None = None,
    sts_client: Any | None = None,
) -> dict[str, list[str]]:
    """Query complete paginated regional and global control-plane inventory.

    Project-only mode selects project-tagged/named resources. --include-untagged expands
    the inventory to every resource in the selected region plus account-global IAM/Budgets.
    IAM and S3 objects are explicit declared exceptions at the CLI boundary; they are never
    silently ignored merely because they are long-lived.
    """
    boto3_mod = None
    if ec2_client is None:
        import boto3  # noqa: PLC0415

        boto3_mod = boto3
        ec2_client = boto3.client("ec2", region_name=region)

    if boto3_mod is not None:
        lambda_client = lambda_client or boto3_mod.client("lambda", region_name=region)
        sfn_client = sfn_client or boto3_mod.client("stepfunctions", region_name=region)
        events_client = events_client or boto3_mod.client("events", region_name=region)
        logs_client = logs_client or boto3_mod.client("logs", region_name=region)
        cw_client = cw_client or boto3_mod.client("cloudwatch", region_name=region)
        iam_client = iam_client or boto3_mod.client("iam")
        s3_client = s3_client or boto3_mod.client("s3")
        budgets_client = budgets_client or boto3_mod.client("budgets", region_name="us-east-1")
        sts_client = sts_client or boto3_mod.client("sts", region_name=region)

    proj_filter = [] if include_untagged else [{"Name": "tag:Project", "Values": [project]}]
    name_prefix = project.lower()
    inventory: dict[str, list[str]] = {}

    # --- EC2 / EBS / VPC ---
    instances: list[str] = []
    for page in _paginate(
        ec2_client,
        "describe_instances",
        Filters=[*proj_filter, {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]}],
    ):
        for reservation in page.get("Reservations", []):
            for instance in reservation.get("Instances", []):
                instances.append(instance["InstanceId"])
    inventory["ec2_instances"] = instances

    volumes: list[str] = []
    for page in _paginate(ec2_client, "describe_volumes", Filters=proj_filter):
        for volume in page.get("Volumes", []):
            if volume.get("State") not in {"deleting", "deleted"}:
                volumes.append(volume["VolumeId"])
    inventory["ebs_volumes"] = volumes

    snapshots: list[str] = []
    for page in _paginate(ec2_client, "describe_snapshots", OwnerIds=["self"], Filters=proj_filter):
        for snapshot in page.get("Snapshots", []):
            snapshots.append(snapshot["SnapshotId"])
    inventory["ebs_snapshots"] = snapshots

    resource_specs = (
        ("vpcs", "describe_vpcs", "Vpcs", "VpcId", lambda item: not item.get("IsDefault", False)),
        ("subnets", "describe_subnets", "Subnets", "SubnetId", lambda _item: True),
        ("route_tables", "describe_route_tables", "RouteTables", "RouteTableId", lambda _item: True),
        ("internet_gateways", "describe_internet_gateways", "InternetGateways", "InternetGatewayId", lambda _item: True),
        ("security_groups", "describe_security_groups", "SecurityGroups", "GroupId", lambda item: item.get("GroupName") != "default"),
        ("network_acls", "describe_network_acls", "NetworkAcls", "NetworkAclId", lambda item: not item.get("IsDefault", False)),
        ("vpc_endpoints", "describe_vpc_endpoints", "VpcEndpoints", "VpcEndpointId", lambda item: item.get("State") not in {"deleted", "deleting"}),
        ("nat_gateways", "describe_nat_gateways", "NatGateways", "NatGatewayId", lambda item: item.get("State") not in {"deleted", "deleting"}),
    )
    route_table_associations: list[str] = []
    scoped_security_group_ids: list[str] = []
    default_security_groups: list[str] = []
    for class_name, operation, response_key, id_key, predicate in resource_specs:
        found: list[str] = []
        request = {"Filter": proj_filter} if operation == "describe_nat_gateways" else {"Filters": proj_filter}
        for page in _paginate(ec2_client, operation, **request):
            for item in page.get(response_key, []):
                if class_name == "security_groups" and item.get("GroupName") == "default":
                    default_security_groups.append(item[id_key])
                    continue
                if predicate(item):
                    found.append(item[id_key])
                    if class_name == "route_tables":
                        route_table_associations.extend(
                            assoc["RouteTableAssociationId"]
                            for assoc in item.get("Associations", [])
                            if assoc.get("RouteTableAssociationId")
                        )
                    elif class_name == "security_groups":
                        scoped_security_group_ids.append(item[id_key])
        inventory[class_name] = found

    inventory["route_table_associations"] = route_table_associations
    inventory["default_security_groups"] = default_security_groups

    group_rule_ids: list[str] = []
    group_rule_kwargs = {} if include_untagged else {"Filters": [{"Name": "group-id", "Values": scoped_security_group_ids + default_security_groups}]}
    for page in _paginate(ec2_client, "describe_security_group_rules", **group_rule_kwargs):
        for rule in page.get("SecurityGroupRules", []):
            group_rule_ids.append(rule["SecurityGroupRuleId"])
    inventory["security_group_rules"] = group_rule_ids

    eips: list[str] = []
    for page in _paginate(ec2_client, "describe_addresses", Filters=proj_filter):
        for address in page.get("Addresses", []):
            if "AllocationId" in address:
                eips.append(address["AllocationId"])
    inventory["elastic_ips"] = eips

    amis: list[str] = []
    for page in _paginate(ec2_client, "describe_images", Owners=["self"], Filters=proj_filter):
        for image in page.get("Images", []):
            amis.append(image["ImageId"])
    inventory["amis"] = amis

    enis: list[str] = []
    for page in _paginate(ec2_client, "describe_network_interfaces", Filters=proj_filter):
        for eni in page.get("NetworkInterfaces", []):
            enis.append(eni["NetworkInterfaceId"])
    inventory["network_interfaces"] = enis

    # --- Regional AWS control plane ---
    if lambda_client is not None:
        functions: list[str] = []
        for page in _paginate(lambda_client, "list_functions"):
            for function in page.get("Functions", []):
                name = function.get("FunctionName", "")
                if include_untagged or name_prefix in name.lower():
                    functions.append(name)
        inventory["lambda_functions"] = functions

    if sfn_client is not None:
        state_machines: list[str] = []
        for page in _paginate(sfn_client, "list_state_machines"):
            for machine in page.get("stateMachines", []):
                name = machine.get("name", "")
                if include_untagged or name_prefix in name.lower():
                    state_machines.append(machine.get("stateMachineArn", name))
        inventory["sfn_state_machines"] = state_machines

    if events_client is not None:
        rules: list[str] = []
        targets: list[str] = []
        for page in _paginate(events_client, "list_rules"):
            for rule in page.get("Rules", []):
                rule_name = rule.get("Name", "")
                if not (include_untagged or name_prefix in rule_name.lower()):
                    continue
                rules.append(rule_name)
                for target_page in _paginate(events_client, "list_targets_by_rule", Rule=rule_name):
                    for target in target_page.get("Targets", []):
                        target_id = str(target.get("Id", ""))
                        target_arn = str(target.get("Arn", ""))
                        targets.append(f"{rule_name}/{target_id}:{target_arn}")
        inventory["eventbridge_rules"] = rules
        inventory["eventbridge_targets"] = targets

    if logs_client is not None:
        log_groups: list[str] = []
        for page in _paginate(logs_client, "describe_log_groups"):
            for group in page.get("logGroups", []):
                name = group.get("logGroupName", "")
                if include_untagged or name_prefix in name.lower():
                    log_groups.append(name)
        inventory["cloudwatch_log_groups"] = log_groups

    if cw_client is not None:
        alarms: list[str] = []
        for page in _paginate(cw_client, "describe_alarms"):
            for alarm in page.get("MetricAlarms", []):
                name = alarm.get("AlarmName", "")
                if include_untagged or name_prefix in name.lower():
                    alarms.append(name)
        inventory["cloudwatch_alarms"] = alarms

    # --- Account-global IAM ---
    if iam_client is not None:
        roles: list[str] = []
        for page in _paginate(iam_client, "list_roles"):
            for role in page.get("Roles", []):
                name = role.get("RoleName", "")
                tags = role.get("Tags", [])
                if _include_named_or_tagged(name, tags, project, include_untagged):
                    roles.append(name)
        inventory["iam_roles"] = roles

        policies: list[str] = []
        for page in _paginate(iam_client, "list_policies", Scope="Local"):
            for policy in page.get("Policies", []):
                name = policy.get("PolicyName", "")
                if include_untagged or name_prefix in name.lower():
                    policies.append(policy.get("Arn", name))
        inventory["iam_policies"] = policies

        profiles: list[str] = []
        for page in _paginate(iam_client, "list_instance_profiles"):
            for profile in page.get("InstanceProfiles", []):
                name = profile.get("InstanceProfileName", "")
                if include_untagged or name_prefix in name.lower():
                    profiles.append(name)
        inventory["iam_instance_profiles"] = profiles

        providers: list[str] = []
        for page in _paginate(iam_client, "list_open_id_connect_providers"):
            for provider in page.get("OpenIDConnectProviderList", []):
                arn = provider.get("Arn", "")
                if include_untagged or "token.actions.githubusercontent.com" in arn.lower():
                    providers.append(arn)
        inventory["iam_oidc_providers"] = providers

    # --- Account-global AWS Budgets ---
    if budgets_client is not None and sts_client is not None:
        account_id = sts_client.get_caller_identity()["Account"]
        budgets: list[str] = []
        for page in _paginate(budgets_client, "describe_budgets", AccountId=account_id, MaxResults=100):
            for budget in page.get("Budgets", []):
                name = budget.get("BudgetName", "")
                if include_untagged or name_prefix in name.lower():
                    budgets.append(name)
        inventory["aws_budgets"] = budgets

    # --- Regional S3 buckets (the ListBuckets API is global; resolve each bucket's region) ---
    if s3_client is not None:
        buckets: list[str] = []
        for page in _paginate(s3_client, "list_buckets"):
            for bucket in page.get("Buckets", []):
                name = bucket.get("Name", "")
                location = s3_client.get_bucket_location(Bucket=name).get("LocationConstraint")
                bucket_region = "us-east-1" if location is None else "eu-west-1" if location == "EU" else location
                if bucket_region != region:
                    continue
                if include_untagged:
                    buckets.append(name)
                    continue
                if name_prefix in name.lower():
                    buckets.append(name)
                    continue
                try:
                    tagset = s3_client.get_bucket_tagging(Bucket=name).get("TagSet", [])
                except Exception as exc:  # noqa: BLE001
                    if _is_not_found(exc, "NoSuchTagSet", "NoSuchTagSetError"):
                        continue
                    raise
                if _tag_map(tagset).get("Project") == project:
                    buckets.append(name)
        inventory["s3_buckets"] = buckets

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
        help="Inventory all resources in the selected region and account-global IAM/Budgets/S3; use a saved baseline to isolate new IDs.",
    )
    parser.add_argument(
        "--save-inventory-json",
        type=Path,
        help="Save the complete raw inventory for use as a pre-deployment baseline. Live mode only.",
    )
    parser.add_argument(
        "--baseline-json",
        type=Path,
        help="Compare a complete current inventory with a previously saved full inventory; requires --include-untagged.",
    )
    parser.add_argument(
        "--declared-exception",
        action="append",
        default=[],
        help="Resource ID explicitly allowed to remain (e.g., long-lived evidence bucket or AMI ID).",
    )
    args = parser.parse_args(argv)
    if args.baseline_json and not args.include_untagged:
        parser.error("--baseline-json requires --include-untagged for a full-scope comparison")
    if args.save_inventory_json and not args.live:
        parser.error("--save-inventory-json is available only with --live")
    if args.save_inventory_json and not args.include_untagged:
        parser.error("--save-inventory-json requires --include-untagged for a complete account/region baseline")
    if args.save_inventory_json and args.save_inventory_json.exists():
        parser.error("--save-inventory-json refuses to overwrite an existing baseline file")

    if args.live:
        inventory = collect_live_direct_inventory(
            region=args.region,
            project=args.project,
            include_untagged=args.include_untagged,
        )
    else:
        inventory = json.loads(args.inventory_json.read_text(encoding="utf-8"))

    if args.save_inventory_json:
        args.save_inventory_json.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation prevents accidental baseline replacement, including a race
        # after the earlier path-existence check.
        with args.save_inventory_json.open("x", encoding="utf-8", newline="\n") as baseline_file:
            json.dump(inventory, baseline_file, indent=2, sort_keys=True)
            baseline_file.write("\n")

    baseline_counts: dict[str, int] | None = None
    current_counts = {key: len(value) for key, value in inventory.items()}
    if args.baseline_json:
        baseline = json.loads(args.baseline_json.read_text(encoding="utf-8"))
        baseline_counts = {key: len(value) for key, value in baseline.items()} if isinstance(baseline, dict) else {}
        inventory = subtract_inventory_baseline(inventory, baseline)

    report = evaluate_teardown_inventory(
        inventory=inventory,
        declared_exceptions=set(args.declared_exception),
        region=args.region,
        project=args.project,
    )
    report["inventory_scope"] = (
        "full_region_and_account_global_delta_from_baseline"
        if args.baseline_json
        else ("full_region_and_account_global" if args.include_untagged else "project_tag_or_name_filtered")
    )
    report["current_resource_counts"] = current_counts
    report["baseline_resource_counts"] = baseline_counts
    report["ownership_verification"] = (
        "NEW_IDS_REQUIRES_MANUAL_OWNERSHIP_REVIEW" if args.baseline_json
        else ("NOT_ESTABLISHED_FOR_UNTAGGED_RESOURCES" if args.include_untagged else "PROJECT_FILTER_APPLIED")
    )
    report["automated_deletion_performed"] = False
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["teardown_clean"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
