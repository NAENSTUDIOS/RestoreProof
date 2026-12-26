from __future__ import annotations

import argparse
import re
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

    state = run(
        [
            "docker", "compose", *profile, "run", "--rm", "--no-deps", "--user", "postgres",
            "--entrypoint", "/usr/lib/postgresql/17/bin/pg_controldata",
            args.service, "/pgdata-volume/cluster",
        ],
        capture=True,
    )
    if state.returncode != 0:
        print(state.stderr or state.stdout or "Unable to read PostgreSQL control data.", file=sys.stderr)
        return state.returncode
    state_matches = re.findall(
        r"^Database cluster state:\s*(.+?)\s*$",
        state.stdout or "",
        flags=re.MULTILINE,
    )
    if len(state_matches) != 1:
        print(
            "Refusing pg_checksums: pg_controldata did not produce exactly one 'Database cluster state' field. "
            f"stdout={state.stdout!r}",
            file=sys.stderr,
        )
        return 3
    cluster_state_value = state_matches[0].strip()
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
