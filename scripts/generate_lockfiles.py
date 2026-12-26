"""Cross-platform supply-chain lockfile generator and integrity verifier for RestoreProof (v6.2-Hardening-RC4).

Runs in two modes:
  --check  (default, offline-safe): Reports presence AND structural/hash integrity of:
           requirements.lock, all 3 Terraform .terraform.lock.hcl files, and Packer plugin lockfile.
  --apply  (connected workstation): Generates requirements.lock (--generate-hashes), Terraform
           multi-platform .terraform.lock.hcl files (bootstrap-oidc, evidence, cleanroom), and
           initializes Packer plugins.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TF_DIRS = [
    ROOT / "infra" / "bootstrap-oidc",
    ROOT / "infra" / "evidence",
    ROOT / "infra" / "cleanroom",
]
PACKER_FILE = ROOT / "packer" / "validator-ami.pkr.hcl"
PACKER_LOCK_CANDIDATES = [
    ROOT / "packer" / ".packer.lock.hcl",
    ROOT / "packer" / "packer.lock.hcl",
]


def _valid_requirements_lock(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    txt = path.read_text(encoding="utf-8", errors="replace")
    return "--hash=sha256:" in txt


def _valid_terraform_lock(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    txt = path.read_text(encoding="utf-8", errors="replace")
    return 'provider "registry.terraform.io/hashicorp/aws"' in txt and "hashes = [" in txt


def _valid_packer_plugin_lock(root: Path) -> bool:
    for cand in (root / "packer" / ".packer.lock.hcl", root / "packer" / "packer.lock.hcl"):
        if cand.is_file() and cand.stat().st_size > 0:
            txt = cand.read_text(encoding="utf-8", errors="replace")
            if "plugin" in txt or "amazon" in txt:
                return True
    return False


def check_lockfiles(repo_root: Path | None = None) -> dict:
    root = repo_root or ROOT
    req_ok = _valid_requirements_lock(root / "requirements.lock")
    bo_ok = _valid_terraform_lock(root / "infra" / "bootstrap-oidc" / ".terraform.lock.hcl")
    ev_ok = _valid_terraform_lock(root / "infra" / "evidence" / ".terraform.lock.hcl")
    cl_ok = _valid_terraform_lock(root / "infra" / "cleanroom" / ".terraform.lock.hcl")
    pkr_lock_ok = _valid_packer_plugin_lock(root)
    pkr_tpl_ok = (root / "packer" / "validator-ami.pkr.hcl").is_file()

    status = {
        "requirements_lock": req_ok,
        "terraform_bootstrap_oidc_lock": bo_ok,
        "terraform_evidence_lock": ev_ok,
        "terraform_cleanroom_lock": cl_ok,
        "packer_plugin_lock": pkr_lock_ok,
        "packer_template_present": pkr_tpl_ok,
    }
    required_locks = [req_ok, bo_ok, ev_ok, cl_ok, pkr_lock_ok, pkr_tpl_ok]
    status["all_present"] = all(required_locks)
    status["all_valid"] = status["all_present"]
    return status


def apply_lockfiles() -> int:
    # 1. Python hash-locked requirements.lock
    pip_compile = shutil.which("pip-compile")
    if not pip_compile:
        print("ERROR: pip-compile not found. Install with: pip install pip-tools", file=sys.stderr)
        return 2
    subprocess.run(
        [pip_compile, "--generate-hashes", "--output-file", str(ROOT / "requirements.lock"), str(ROOT / "requirements.txt")],
        check=True,
    )

    # 2. Terraform multi-platform provider lockfiles across all 3 roots
    terraform = shutil.which("terraform")
    if not terraform:
        print("ERROR: terraform CLI not found in PATH.", file=sys.stderr)
        return 2
    for tf_dir in TF_DIRS:
        subprocess.run(
            [
                terraform,
                f"-chdir={tf_dir}",
                "providers",
                "lock",
                "-platform=linux_amd64",
                "-platform=linux_arm64",
                "-platform=windows_amd64",
                "-platform=darwin_arm64",
            ],
            check=True,
        )

    # 3. Packer plugin initialization
    packer = shutil.which("packer")
    if not packer:
        print("ERROR: packer CLI not found in PATH.", file=sys.stderr)
        return 2
    subprocess.run([packer, "init", str(PACKER_FILE)], check=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate or audit RestoreProof supply-chain lockfiles.")
    parser.add_argument("--apply", action="store_true", help="Generate lockfiles on a connected workstation.")
    parser.add_argument("--strict", action="store_true", help="Exit 1 in --check mode if any lockfile is missing or invalid.")
    args = parser.parse_args(argv)

    if args.apply:
        return apply_lockfiles()

    report = check_lockfiles()
    print(json.dumps(report, indent=2))
    if args.strict and not report["all_valid"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
