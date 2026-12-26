"""Structural Graph, YAML, Compose, and HCL Integrity Auditor for RestoreProof (v6.1-RC1).

Unlike lexical regex checks, this module parses the Step Functions ASL state machine as a directed
graph, verifies poll-counter persistence (preventing iteration-1 States.Runtime crashes and infinite
loops), parses GitHub Actions workflows and Docker Compose as YAML ASTs, and checks HCL brace
balance and structural invariants.
"""
from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SHA_REF_RE = re.compile(r"^[^@]+@[0-9a-f]{40}$")
INPUT_INJECTION_RE = re.compile(r"\$\{\{\s*inputs\.[a-zA-Z0-9_-]+\s*\}\}")


def audit_asl_graph(asl_path: Path | None = None) -> dict[str, Any]:
    path = asl_path or (ROOT / "statemachine" / "restoreproof_drill.asl.json")
    asl = json.loads(path.read_text(encoding="utf-8"))
    states: dict[str, Any] = asl.get("States", {})
    start_at = asl.get("StartAt")

    errors: list[str] = []
    if start_at not in states:
        errors.append(f"StartAt state {start_at!r} not found in States")
        return {"passed": False, "state_count": len(states), "errors": errors}

    # Build adjacency list & validate every target
    adj: dict[str, list[str]] = {name: [] for name in states}
    for name, sdef in states.items():
        targets: list[str] = []
        for key in ("Next", "Default"):
            if key in sdef:
                targets.append(sdef[key])
        for choice in sdef.get("Choices", []):
            if "Next" in choice:
                targets.append(choice["Next"])
        for catch in sdef.get("Catch", []):
            if "Next" in catch:
                targets.append(catch["Next"])

        for t in targets:
            if t not in states:
                errors.append(f"State {name!r} references missing state {t!r}")
            else:
                adj[name].append(t)

        # Every Task state must have TimeoutSeconds <= 60
        if sdef.get("Type") == "Task":
            timeout = sdef.get("TimeoutSeconds")
            if not isinstance(timeout, int) or timeout <= 0 or timeout > 60:
                errors.append(f"Task state {name!r} has invalid TimeoutSeconds={timeout!r} (must be 1..60)")

            # RP6-15 structural guard: forbid self-referencing ResultPath.poll_count in Parameters (crashes iter 1)
            params = sdef.get("Parameters") or {}
            res_path = sdef.get("ResultPath")
            if isinstance(params, dict) and isinstance(res_path, str):
                poll_ref = params.get("poll_count.$")
                if poll_ref == f"{res_path}.poll_count":
                    errors.append(
                        f"Task state {name!r} references {poll_ref!r} before ResultPath {res_path!r} exists (States.Runtime crash)"
                    )

        # Verify every Choice state that caps poll_count is preceded by a Task that persists poll_state_key + payload.$
        if sdef.get("Type") == "Choice":
            for choice in sdef.get("Choices", []):
                var = str(choice.get("Variable", ""))
                if var.endswith(".poll_count"):
                    result_key = var.removeprefix("$.").removesuffix(".poll_count")
                    producers = [
                        sname
                        for sname, s in states.items()
                        if s.get("Type") == "Task" and s.get("ResultPath") == f"$.{result_key}"
                    ]
                    if not producers:
                        errors.append(f"Choice state {name!r} checks {var!r} but no Task writes $.{result_key}")
                    for pname in producers:
                        p_params = states[pname].get("Parameters") or {}
                        if p_params.get("payload.$") != "$" or p_params.get("poll_state_key") != result_key:
                            errors.append(
                                f"Polling Task {pname!r} must pass payload.$='$' and poll_state_key={result_key!r} to persist poll_count"
                            )

    # BFS reachability from StartAt
    visited: set[str] = set()
    q: deque[str] = deque([start_at])
    while q:
        cur = q.popleft()
        if cur in visited:
            continue
        visited.add(cur)
        for nxt in adj.get(cur, []):
            if nxt not in visited:
                q.append(nxt)

    unreachable = sorted(set(states.keys()) - visited)
    if unreachable:
        errors.append(f"Unreachable ASL states: {unreachable}")

    return {
        "passed": len(errors) == 0,
        "state_count": len(states),
        "reachable_count": len(visited),
        "unreachable": unreachable,
        "errors": errors,
    }


def audit_workflows_yaml(workflows_dir: Path | None = None) -> dict[str, Any]:
    import yaml  # noqa: PLC0415

    wdir = workflows_dir or (ROOT / ".github" / "workflows")
    errors: list[str] = []
    files_checked = 0

    for wf in sorted(wdir.glob("*.yml")):
        files_checked += 1
        data = yaml.safe_load(wf.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "jobs" not in data:
            errors.append(f"{wf.name}: missing jobs mapping")
            continue
        if "permissions" not in data:
            errors.append(f"{wf.name}: missing top-level permissions block")
        for job_name, job in (data.get("jobs") or {}).items():
            for idx, step in enumerate(job.get("steps") or []):
                uses = step.get("uses")
                if isinstance(uses, str) and not SHA_REF_RE.match(uses.strip()):
                    errors.append(f"{wf.name}:{job_name}[{idx}]: unpinned action {uses!r}")
                run_cmd = step.get("run")
                if isinstance(run_cmd, str) and INPUT_INJECTION_RE.search(run_cmd):
                    errors.append(f"{wf.name}:{job_name}[{idx}]: direct inputs interpolation inside run shell")

    return {"passed": len(errors) == 0, "files_checked": files_checked, "errors": errors}


def audit_compose_and_hcl() -> dict[str, Any]:
    import yaml  # noqa: PLC0415

    errors: list[str] = []
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    db_vols = (compose.get("services", {}).get("db", {}).get("volumes") or [])
    vol_text = " ".join(str(v) for v in db_vols)
    if "pgdata" not in vol_text or "pgwal" not in vol_text:
        errors.append("compose.yaml: db service must separate pgdata and pgwal volumes")

    # Brace-balance check across all .tf and .pkr.hcl files
    for hcl in list((ROOT / "infra").rglob("*.tf")) + list((ROOT / "packer").glob("*.pkr.hcl")):
        depth = 0
        for line in hcl.read_text(encoding="utf-8").splitlines():
            stripped = line.split("#", 1)[0].split("//", 1)[0]
            depth += stripped.count("{") - stripped.count("}")
            if depth < 0:
                errors.append(f"{hcl.relative_to(ROOT)}: unmatched closing brace")
                break
        if depth != 0:
            errors.append(f"{hcl.relative_to(ROOT)}: unbalanced braces (net depth={depth})")

    return {"passed": len(errors) == 0, "errors": errors}


def run_structural_audit() -> dict[str, Any]:
    asl = audit_asl_graph()
    wf = audit_workflows_yaml()
    hcl = audit_compose_and_hcl()
    passed = asl["passed"] and wf["passed"] and hcl["passed"]
    return {
        "passed": passed,
        "asl_graph": asl,
        "workflows_yaml": wf,
        "compose_and_hcl": hcl,
    }


def main() -> int:
    report = run_structural_audit()
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
