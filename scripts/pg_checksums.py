from __future__ import annotations

import argparse
import subprocess
import sys


def run(command: list[str], *, capture: bool = False) -> subprocess.CompletedProcess[str]:
    print("+", " ".join(command), flush=True)
    return subprocess.run(
        command,
        text=True,
        check=False,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely run pg_checksums only on a cleanly stopped RestoreProof cluster.")
    parser.add_argument("service", choices=["db", "restored-db"], nargs="?", default="db")
    args = parser.parse_args()

    profile = ["--profile", "restore"] if args.service == "restored-db" else []
    ps = run(["docker", "compose", *profile, "ps", "--status", "running", "--services"], capture=True)
    if ps.returncode != 0:
        print(ps.stderr or ps.stdout or "Unable to inspect Compose services.", file=sys.stderr)
        return ps.returncode
    running = (ps.stdout or "").splitlines()
    if args.service in running:
        print(f"Refusing: {args.service} is running. Stop it cleanly first.", file=sys.stderr)
        return 2

    state_command = (
        "LC_ALL=C pg_controldata /pgdata-volume/cluster | "
        "awk -F: '/Database cluster state/ {gsub(/^[ \t]+/, "", $2); print $2}'"
    )
    state = run(
        [
            "docker", "compose", *profile, "run", "--rm", "--no-deps", "--user", "postgres",
            "--entrypoint", "bash", args.service, "-lc", state_command,
        ],
        capture=True,
    )
    if state.returncode != 0:
        print(state.stderr or state.stdout or "Unable to read PostgreSQL control data.", file=sys.stderr)
        return state.returncode
    cluster_state = [line.strip() for line in (state.stdout or "").splitlines() if line.strip()]
    cluster_state_value = cluster_state[-1] if cluster_state else ""
    if cluster_state_value != "shut down":
        print(
            f"Refusing pg_checksums: cluster state is {cluster_state_value!r}; expected 'shut down'. "
            "If this was a crash, start PostgreSQL, allow WAL recovery to complete, then stop it cleanly.",
            file=sys.stderr,
        )
        return 3

    result = run(
        [
            "docker", "compose", *profile, "run", "--rm", "--no-deps", "--user", "postgres",
            "--entrypoint", "pg_checksums", args.service, "--check", "-D", "/pgdata-volume/cluster",
        ]
    )
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
