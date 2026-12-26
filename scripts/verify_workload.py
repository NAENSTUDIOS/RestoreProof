from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.client import request_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify run rows, deterministic payload hashes and contiguous watermark.")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    result = request_json(f"{args.api}/v1/runs/{args.run_id}/verify")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["integrity"] == "INTEGRITY_OK" else 2


if __name__ == "__main__":
    raise SystemExit(main())
