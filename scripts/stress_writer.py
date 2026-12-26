from __future__ import annotations

import argparse
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.client import atomic_json_write, request_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Append batches until interrupted or the database becomes unavailable.")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--seed", default="restoreproof-crash-seed-v1")
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--interval", type=float, default=0.05)
    parser.add_argument("--receipt", default="artifacts/crash-writer-ack.json")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--max-errors", type=int, default=3)
    args = parser.parse_args()
    last_ack: dict = {"run_id": args.run_id, "highest_contiguous_sequence": 0, "batches_acknowledged": 0}
    errors = 0
    batches = 0
    try:
        while True:
            batch_id = str(uuid.uuid4())
            attempt = 0
            while True:
                try:
                    result = request_json(
                        f"{args.api}/v1/runs/{args.run_id}/append",
                        {"batch_id": batch_id, "count": args.batch_size, "seed": args.seed},
                        timeout=5.0,
                    )
                    if result["integrity"] != "INTEGRITY_OK":
                        raise RuntimeError("API returned an integrity failure")
                    batches += 1
                    last_ack = {
                        "run_id": args.run_id,
                        "highest_contiguous_sequence": result["highest_contiguous_sequence"],
                        "batches_acknowledged": batches,
                        "chain_sha256": result["chain_sha256"],
                        "last_batch_id": batch_id,
                    }
                    atomic_json_write(args.receipt, last_ack)
                    errors = 0
                    time.sleep(args.interval)
                    break
                except Exception as exc:  # noqa: BLE001 - fault test records loss of database connectivity
                    attempt += 1
                    errors += 1
                    print(f"writer_error_{errors}: {exc}", flush=True)
                    if attempt >= args.max_errors:
                        raise SystemExit(0)
                    # Retry the SAME batch_id: a lost HTTP response must not append twice.
                    time.sleep(0.15)
    except KeyboardInterrupt:
        pass
    print(f"last_acknowledged_sequence={last_ack['highest_contiguous_sequence']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
