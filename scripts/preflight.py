from __future__ import annotations

import shutil
import subprocess
import sys


def main() -> int:
    problems: list[str] = []
    if sys.version_info < (3, 12):
        problems.append("Python 3.12 or newer is required.")
    if shutil.which("docker") is None:
        problems.append("Docker CLI was not found. Install Docker Desktop or Docker Engine with Compose v2.")
    else:
        result = subprocess.run(["docker", "compose", "version"], text=True, capture_output=True)
        if result.returncode != 0:
            problems.append("Docker Compose v2 is unavailable: `docker compose version` failed.")
    if problems:
        print("LOCAL PREFLIGHT FAILED")
        for item in problems:
            print(f"- {item}")
        print("No AWS command or API was attempted.")
        return 2
    print("LOCAL PREFLIGHT PASSED")
    print("Python and Docker Compose are available. This harness contains no AWS SDK or AWS CLI calls.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
