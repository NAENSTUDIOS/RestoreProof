from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.client import request_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate deterministic committed PostgreSQL workload rows.")
    parser.add_argument("--run-id", default=str(uuid.uuid4()))
    parser.add_argument("--count", type=int, default=250)
    parser.add_argument("--seed", default="restoreproof-local-seed-v1")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    if args.count < 1 or args.count > 500:
        parser.error("--count must be between 1 and 500 per batch")
    result = request_json(
        f"{args.api}/v1/runs/{args.run_id}/append",
        {"batch_id": str(uuid.uuid4()), "count": args.count, "seed": args.seed},
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["integrity"] == "INTEGRITY_OK" else 2


if __name__ == "__main__":
    raise SystemExit(main())
