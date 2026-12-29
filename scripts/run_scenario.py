from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))



def run(command: list[str], *, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    print("+", " ".join(command), flush=True)
    return subprocess.run(
        command,
        cwd=ROOT,
        check=check,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )


def compose(*args: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    return run(["docker", "compose", *args], check=check, capture=capture)


def api_request(service: str, path: str, payload: dict | None = None, timeout: int = 15) -> dict:
    """Call a Compose API from inside its own container over the private bridge network.

    This avoids dependence on runner-host port forwarding while retaining loopback-only
    published ports for interactive local use.
    """
    script = """
import sys
import urllib.error
import urllib.request

url = sys.argv[1]
raw = sys.stdin.read()
data = raw.encode("utf-8") if raw else None
request = urllib.request.Request(
    url,
    data=data,
    headers={"Content-Type": "application/json"} if data is not None else {},
    method="POST" if data is not None else "GET",
)
try:
    with urllib.request.urlopen(request, timeout=15) as response:
        sys.stdout.write(response.read().decode("utf-8"))
except urllib.error.HTTPError as exc:
    sys.stderr.write(exc.read().decode("utf-8", errors="replace"))
    raise SystemExit(1)
"""
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", service, "python", "-c", script, f"http://127.0.0.1:8000{path}"],
        cwd=ROOT,
        input="" if payload is None else json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Compose API request failed service={service} path={path} rc={proc.returncode}: "
            f"{proc.stderr or proc.stdout}"
        )
    try:
        value = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Compose API returned non-JSON response: {proc.stdout!r}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"Compose API returned unexpected JSON type: {type(value).__name__}")
    return value


def wait_health(service: str, timeout: int = 90) -> None:
    deadline = time.time() + timeout
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            api_request(service, "/health")
            return
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            time.sleep(2)
    raise RuntimeError(f"Compose API service did not become healthy: {service}; last_error={last_error}")


def append_batch(service: str, run_id: str, seed: str, count: int) -> dict:
    return api_request(
        service,
        f"/v1/runs/{run_id}/append",
        {"batch_id": str(uuid.uuid4()), "count": count, "seed": seed},
    )


def restore_and_verify(run_id: str, expected_ack: int, mode: str) -> dict:
    # Do not overwrite recovery volumes while a previous restored-db container is mounted.
    compose("--profile", "restore", "stop", "restored-api", "restored-db", check=False)
    compose("--profile", "restore", "rm", "-f", "restored-api", "restored-db", check=False)
    expected_cluster_state = "shut down" if mode == "graceful" else "in production"
    compose("--profile", "tools", "run", "--rm", "--no-deps", "-e", f"EXPECTED_CLUSTER_STATE={expected_cluster_state}", "volume-copier")
    cluster_state_path = ROOT / "artifacts" / "copied-cluster-state.json"
    cluster_state_record = json.loads(cluster_state_path.read_text(encoding="utf-8"))
    if cluster_state_record.get("cluster_state") != expected_cluster_state:
        raise RuntimeError(f"Unexpected source cluster state before recovery: {cluster_state_record}")
    compose("--profile", "restore", "up", "-d", "--wait", "restored-db", "restored-api")
    wait_health("restored-api")
    compose("--profile", "restore", "exec", "-T", "restored-db", "bash", "/usr/local/bin/check_restoreproof_mounts.sh")
    result = api_request("restored-api", f"/v1/runs/{run_id}/verify")
    if result["integrity"] != "INTEGRITY_OK":
        raise RuntimeError(f"Recovered database failed integrity: {result}")
    if result["highest_contiguous_sequence"] < expected_ack:
        raise RuntimeError(
            f"Recovered watermark {result['highest_contiguous_sequence']} is below acknowledged {expected_ack}"
        )

    # Independently check online PostgreSQL structure after WAL replay.
    amcheck = compose(
        "--profile", "restore", "exec", "-T", "restored-db",
        "pg_amcheck", "--all", "--install-missing", "--username=restoreproof_bootstrap",
        capture=True,
    )
    print(amcheck.stdout or "", flush=True)

    # Export the recovered run's rows through psql stdin, then run the standalone
    # canonical SHA-256/1..N verifier against the exported stream.
    row_sql = (
        "SELECT sequence, payload::text, payload_sha256 "
        "FROM restoreproof.committed_writes "
        "WHERE run_id = :'run_id' ORDER BY sequence ASC;\n"
    )
    row_dump = subprocess.run(
        [
            "docker", "compose", "--profile", "restore", "exec", "-T", "restored-db",
            "psql", "-U", "restoreproof_bootstrap", "-d", "restoreproof",
            "-v", f"run_id={run_id}", "-v", "ON_ERROR_STOP=1", "-At", "-F", "\t",
        ],
        cwd=ROOT,
        input=row_sql,
        text=True,
        capture_output=True,
        check=False,
    )
    if row_dump.returncode != 0:
        raise RuntimeError(f"Unable to export recovered row stream: {row_dump.stderr or row_dump.stdout}")
    row_stream_path = ROOT / "artifacts" / f"{mode}-rows.tsv"
    row_stream_path.write_text(row_dump.stdout, encoding="utf-8")
    row_check = run(
        [
            sys.executable,
            str(ROOT / "scripts" / "verify_row_stream.py"),
            str(expected_ack),
            "--input",
            str(row_stream_path),
        ],
        capture=True,
    )
    row_summary = json.loads(row_check.stdout or "{}")
    if row_summary.get("contiguous_rows_verified") is not True or row_summary.get("payload_hashes_verified") is not True:
        raise RuntimeError(f"Standalone recovered row-stream verification failed: {row_summary}")

    # Leave the restored cluster cleanly shut down so pg_checksums.py can
    # perform its required offline check after the scenario runner returns.
    compose("--profile", "restore", "stop", "-t", "30", "restored-api", "restored-db")
    evidence = {
        "scenario": mode,
        "run_id": run_id,
        "expected_acknowledged_sequence": expected_ack,
        "recovered_watermark": result["highest_contiguous_sequence"],
        "chain_sha256": result["chain_sha256"],
        "integrity": result["integrity"],
        "pg_amcheck_status": "PASS",
        "row_stream_verification": row_summary,
        "pre_recovery_cluster_state": cluster_state_record["cluster_state"],
        "note": "Local Docker-volume recovery exercise; not an AWS EBS multi-volume snapshot test.",
    }
    (ROOT / "artifacts" / f"{mode}-scenario-result.json").write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(evidence, indent=2, sort_keys=True))
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description="Run local graceful-stop or forced-crash WAL-recovery scenario.")
    parser.add_argument("mode", choices=["graceful", "crash"])
    parser.add_argument("--baseline-count", type=int, default=200)
    parser.add_argument("--seed", default="restoreproof-scenario-seed-v1")
    parser.add_argument("--crash-after-seconds", type=float, default=3.0)
    args = parser.parse_args()
    if args.baseline_count < 1 or args.baseline_count > 500:
        parser.error("--baseline-count must be between 1 and 500")

    compose("up", "-d", "--build", "--wait", "db", "api")
    wait_health("api")
    compose("exec", "-T", "db", "bash", "/usr/local/bin/check_restoreproof_mounts.sh")
    run_id = str(uuid.uuid4())
    baseline = append_batch("api", run_id, args.seed, args.baseline_count)
    expected_ack = int(baseline["highest_contiguous_sequence"])

    if args.mode == "graceful":
        compose("stop", "-t", "30", "db")
    else:
        receipt_path = ROOT / "artifacts" / "crash-writer-ack.json"
        if receipt_path.exists():
            receipt_path.unlink()
        writer = subprocess.Popen(
            [
                sys.executable,
                str(ROOT / "scripts" / "stress_writer.py"),
                "--run-id", run_id,
                "--seed", args.seed,
                "--receipt", str(receipt_path.relative_to(ROOT)),
            ],
            cwd=ROOT,
        )
        try:
            time.sleep(args.crash_after_seconds)
            compose("kill", "-s", "SIGKILL", "db")
        finally:
            if writer.poll() is None:
                writer.terminate()
                try:
                    writer.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    writer.kill()
                    writer.wait(timeout=5)
        if receipt_path.exists():
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            expected_ack = max(expected_ack, int(receipt["highest_contiguous_sequence"]))

    restore_and_verify(run_id, expected_ack, args.mode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
