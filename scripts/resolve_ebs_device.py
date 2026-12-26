from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

EBS_VOL_RE = re.compile(r"^vol-?[0-9a-f]{8,17}$")


def normalize_ebs_volume_id(value: str) -> str:
    cleaned = value.strip().lower()
    if not EBS_VOL_RE.match(cleaned):
        raise ValueError(f"Invalid EBS volume ID or NVMe serial: {value!r}")
    return cleaned.replace("-", "")


def resolve_nvme_device(expected_volume_id: str, devices: Iterable[tuple[str, str]]) -> str:
    target = normalize_ebs_volume_id(expected_volume_id)
    matches: list[str] = []
    for name, serial in devices:
        raw_name = name.strip()
        if not raw_name:
            continue
        try:
            normalized_serial = normalize_ebs_volume_id(serial)
        except ValueError:
            continue
        if normalized_serial == target:
            matches.append(raw_name if raw_name.startswith("/dev/") else f"/dev/{raw_name}")
    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly 1 NVMe device matching {expected_volume_id!r}, found {len(matches)}: {matches}"
        )
    return matches[0]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resolve one Nitro NVMe disk device by EBS volume serial; does not mount it."
    )
    parser.add_argument("--volume-id", required=True, help="Expected EBS volume ID, e.g. vol-0123456789abcdef0")
    parser.add_argument("--raw", action="store_true", help="Print only the resolved /dev/... path")
    args = parser.parse_args()
    try:
        result = subprocess.run(
            ["lsblk", "-dno", "NAME,SERIAL"],
            check=True,
            text=True,
            capture_output=True,
        )
    except FileNotFoundError:
        print("lsblk is unavailable; this utility is intended for the Linux validator host.", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as exc:
        print(exc.stderr or "lsblk failed", file=sys.stderr)
        return exc.returncode

    devices: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            devices.append((parts[0], parts[1].strip()))
    try:
        device = resolve_nvme_device(args.volume_id, devices)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    if not Path(device).exists():
        print(f"Resolved device path does not exist: {device}", file=sys.stderr)
        return 4
    if args.raw:
        print(device)
    else:
        print(json.dumps({"expected_volume_id": args.volume_id, "device": device, "action": "resolved_only_not_mounted"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
