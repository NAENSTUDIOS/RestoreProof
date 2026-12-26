"""Generate and strictly validate RestoreProof supply-chain pins.

Terraform and Python dependencies have committed lockfiles. Packer does not use a
Terraform-style committed plugin lockfile: its template declares required_plugins
(source + version constraint), and `packer init` installs/verifies the release.
This checker validates that actual Packer requirement instead of accepting a
non-standard, fabricated `.packer.lock.hcl` file.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import json
import re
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

_SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
_PACKAGE_PIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*(?:\[[A-Za-z0-9_,.-]+\])?==[^\s;\\]+")
_SHA256_HASH = re.compile(r"--hash=sha256:([0-9a-fA-F]{64})(?:\s|$)")


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _valid_requirements_lock(path: Path) -> bool:
    """Require every pinned package line to carry at least one valid SHA-256 digest."""
    text = _read_text(path)
    if not text or not text.strip():
        return False

    logical_lines: list[str] = []
    pending = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        pending = f"{pending} {line}".strip()
        if pending.endswith("\\"):
            pending = pending[:-1].strip()
            continue
        logical_lines.append(pending)
        pending = ""
    if pending:
        return False

    package_count = 0
    for line in logical_lines:
        # pip-compile index/trusted-host/options are not package records.
        if line.startswith("--"):
            continue
        if not _PACKAGE_PIN.match(line):
            return False
        package_count += 1
        valid_hashes = _SHA256_HASH.findall(line)
        all_hash_tokens = re.findall(r"--hash=([^\s]+)", line)
        if not valid_hashes or len(valid_hashes) != len(all_hash_tokens):
            return False
        if len(valid_hashes) != len(set(valid_hashes)):
            # Repeated digests are almost always a malformed/copy-paste lockfile.
            return False
    return package_count > 0


def _strip_hcl_comments(text: str) -> str | None:
    """Remove HCL #, // and /* */ comments while preserving quoted strings."""
    out: list[str] = []
    i = 0
    in_string = False
    escaped = False
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "#" or (ch == "/" and nxt == "/"):
            while i < len(text) and text[i] not in "\r\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < len(text) and text[i : i + 2] != "*/":
                if text[i] in "\r\n":
                    out.append(text[i])
                i += 1
            if i + 1 >= len(text):
                return None
            i += 2
            continue
        out.append(ch)
        i += 1
    if in_string:
        return None
    return "".join(out)


def _matching_brace(text: str, open_index: int) -> int | None:
    depth = 0
    in_string = False
    escaped = False
    for i in range(open_index, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
            if depth < 0:
                return None
    return None


def _extract_blocks(text: str, block_type: str) -> list[tuple[str, str, int, int]] | None:
    """Extract `block_type "label" { ... }` blocks and reject malformed balance."""
    pattern = re.compile(rf'(?m)^\s*{re.escape(block_type)}\s+"([^"\n]+)"\s*\{{')
    blocks: list[tuple[str, str, int, int]] = []
    for match in pattern.finditer(text):
        open_index = text.find("{", match.start(), match.end())
        close_index = _matching_brace(text, open_index)
        if close_index is None:
            return None
        blocks.append((match.group(1), text[open_index + 1 : close_index], match.start(), close_index + 1))
    return blocks


def _assignment_values(body: str, key: str) -> list[str]:
    return re.findall(rf'(?m)^\s*{re.escape(key)}\s*=\s*"([^"\n]*)"\s*$', body)


def _parse_numeric_version(value: str) -> tuple[tuple[int, int, int], str | None, int] | None:
    """Parse a Terraform provider semantic version and preserve its component count."""
    match = re.fullmatch(r"(\d+(?:\.\d+){0,2})(?:-([0-9A-Za-z.-]+))?", value)
    if not match:
        return None
    components = match.group(1).split(".")
    numbers = tuple(int(part) for part in components)
    padded = (numbers + (0, 0, 0))[:3]
    return (padded, match.group(2), len(components))


def _compare_versions(left: str, right: str) -> int | None:
    """Compare stable numeric versions and basic prerelease suffixes."""
    lver = _parse_numeric_version(left)
    rver = _parse_numeric_version(right)
    if lver is None or rver is None:
        return None
    if lver[0] != rver[0]:
        return 1 if lver[0] > rver[0] else -1
    lpre, rpre = lver[1], rver[1]
    if lpre == rpre:
        return 0
    if lpre is None:
        return 1
    if rpre is None:
        return -1
    # Terraform release tags use SemVer prerelease ordering. Numeric identifiers sort
    # below non-numeric identifiers; lexicographic fallback is deterministic for this audit.
    lparts, rparts = lpre.split("."), rpre.split(".")
    for a, b in zip(lparts, rparts):
        if a == b:
            continue
        if a.isdigit() and b.isdigit():
            return 1 if int(a) > int(b) else -1
        if a.isdigit() != b.isdigit():
            return -1 if a.isdigit() else 1
        return 1 if a > b else -1
    if len(lparts) == len(rparts):
        return 0
    return 1 if len(lparts) > len(rparts) else -1


def _valid_constraint_string(value: str) -> bool:
    version = r"\d+(?:\.\d+){0,2}(?:-[0-9A-Za-z.-]+)?"
    operators = r"(?:>=|<=|!=|>|<|=|~>)"
    parts = [part.strip() for part in value.split(",")]
    return bool(parts) and all(re.fullmatch(rf"{operators}\s*{version}", part) for part in parts)


def _version_satisfies_constraints(selected: str, constraints: str) -> bool:
    """Require the selected provider version to satisfy every recorded constraint."""
    selected_parsed = _parse_numeric_version(selected)
    if selected_parsed is None:
        return False
    for raw in constraints.split(","):
        match = re.fullmatch(r"\s*(>=|<=|!=|>|<|=|~>)\s*(\d+(?:\.\d+){0,2}(?:-[0-9A-Za-z.-]+)?)\s*", raw)
        if not match:
            return False
        operator, target = match.groups()
        comparison = _compare_versions(selected, target)
        if comparison is None:
            return False
        if operator == ">=" and comparison < 0:
            return False
        if operator == "<=" and comparison > 0:
            return False
        if operator == ">" and comparison <= 0:
            return False
        if operator == "<" and comparison >= 0:
            return False
        if operator == "=" and comparison != 0:
            return False
        if operator == "!=" and comparison == 0:
            return False
        if operator == "~>":
            target_parts = target.split("-", 1)[0].split(".")
            lower_cmp = _compare_versions(selected, target)
            if lower_cmp is None or lower_cmp < 0:
                return False
            base = [int(part) for part in target_parts]
            if len(base) >= 3:
                upper = f"{base[0]}.{base[1] + 1}.0"
            elif len(base) == 2:
                upper = f"{base[0] + 1}.0.0"
            else:
                upper = f"{base[0] + 1}.0.0"
            upper_cmp = _compare_versions(selected, upper)
            if upper_cmp is None or upper_cmp >= 0:
                return False
    return True


def _valid_terraform_lock(path: Path) -> bool:
    text = _read_text(path)
    if not text or not text.strip():
        return False
    clean = _strip_hcl_comments(text)
    if clean is None:
        return False
    blocks = _extract_blocks(clean, "provider")
    if not blocks:
        return False

    addresses: set[str] = set()
    found_aws = False
    for address, body, start, end in blocks:
        if address in addresses or not re.fullmatch(r"[A-Za-z0-9.-]+/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", address):
            return False
        addresses.add(address)
        found_aws = found_aws or address == "registry.terraform.io/hashicorp/aws"

        versions = _assignment_values(body, "version")
        constraints = _assignment_values(body, "constraints")
        if len(versions) != 1 or not _SEMVER.fullmatch(versions[0]):
            return False
        if (
            len(constraints) != 1
            or not _valid_constraint_string(constraints[0])
            or not _version_satisfies_constraints(versions[0], constraints[0])
        ):
            return False

        hashes_match = re.search(r"(?s)\bhashes\s*=\s*\[(.*?)\]", body)
        if not hashes_match:
            return False
        hash_body = hashes_match.group(1)
        hash_values = re.findall(r'"([^"\n]+)"', hash_body)
        residue = re.sub(r'"[^"\n]+"|,|\s+', "", hash_body)
        if residue or not hash_values or len(hash_values) != len(set(hash_values)):
            return False
        for digest in hash_values:
            if digest.startswith("zh:"):
                if not re.fullmatch(r"zh:[0-9a-fA-F]{64}", digest):
                    return False
            elif digest.startswith("h1:"):
                try:
                    decoded = base64.b64decode(digest[3:], validate=True)
                except (binascii.Error, ValueError):
                    return False
                if len(decoded) != 32:
                    return False
            else:
                return False

        # Only the three documented lock attributes are accepted in a provider block.
        remainder = body
        for expression in (
            r'(?m)^\s*version\s*=\s*"[^"\n]*"\s*$',
            r'(?m)^\s*constraints\s*=\s*"[^"\n]*"\s*$',
            r'(?s)\bhashes\s*=\s*\[.*?\]',
        ):
            remainder = re.sub(expression, "", remainder, count=1)
        if remainder.strip():
            return False

    # Ensure there is no stray non-comment text outside provider blocks.
    remainder = clean
    for _, _, start, end in reversed(blocks):
        remainder = remainder[:start] + remainder[end:]
    return found_aws and not remainder.strip()


def _extract_unlabeled_body(text: str, block_name: str) -> str | None:
    match = re.search(rf"(?m)^\s*{re.escape(block_name)}\s*\{{", text)
    if not match:
        return None
    open_index = text.find("{", match.start(), match.end())
    close_index = _matching_brace(text, open_index)
    if close_index is None:
        return None
    return text[open_index + 1 : close_index]


def _extract_object_body(text: str, object_name: str) -> str | None:
    match = re.search(rf"(?m)^\s*{re.escape(object_name)}\s*=\s*\{{", text)
    if not match:
        return None
    open_index = text.find("{", match.start(), match.end())
    close_index = _matching_brace(text, open_index)
    if close_index is None:
        return None
    return text[open_index + 1 : close_index]


def _valid_packer_plugin_requirement(path: Path) -> bool:
    """Validate Packer's real required_plugins source/version pin (not a fictional lockfile)."""
    text = _read_text(path)
    if not text:
        return False
    clean = _strip_hcl_comments(text)
    if clean is None:
        return False
    packer_body = _extract_unlabeled_body(clean, "packer")
    if packer_body is None:
        return False
    required_body = _extract_unlabeled_body(packer_body, "required_plugins")
    if required_body is None:
        return False
    amazon_body = _extract_object_body(required_body, "amazon")
    if amazon_body is None:
        return False
    sources = _assignment_values(amazon_body, "source")
    versions = _assignment_values(amazon_body, "version")
    if sources != ["github.com/hashicorp/amazon"] or len(versions) != 1:
        return False
    # Require an exact semantic-version equality constraint for repeatable Packer initialization.
    return bool(re.fullmatch(r"=\s*\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", versions[0]))


def _valid_packer_artifact_pins(path: Path) -> bool:
    """Require exact SHA-256 and immutable PostgreSQL 17 defaults in the Packer template."""
    text = _read_text(path)
    if not text:
        return False
    clean = _strip_hcl_comments(text)
    if clean is None:
        return False
    variable_blocks = _extract_blocks(clean, "variable")
    if not variable_blocks:
        return False
    variables = {label: body for label, body, _start, _end in variable_blocks}
    required_names = {"aws_cli_version", "aws_cli_zip_sha256", "postgres_image"}
    if not required_names.issubset(variables):
        return False

    version_values = _assignment_values(variables["aws_cli_version"], "default")
    digest_values = _assignment_values(variables["aws_cli_zip_sha256"], "default")
    postgres_values = _assignment_values(variables["postgres_image"], "default")
    if len(version_values) != 1 or not re.fullmatch(r"2\\.\\d+\\.\\d+", version_values[0]):
        return False
    if len(digest_values) != 1 or not re.fullmatch(r"[0-9a-f]{64}", digest_values[0]):
        return False
    if len(postgres_values) != 1 or not re.fullmatch(r"postgres:17-bookworm@sha256:[0-9a-f]{64}", postgres_values[0]):
        return False

    # The pinned values must be consumed by installer verification and the immutable image pull.
    if "var.aws_cli_zip_sha256" not in clean or "sha256sum -c -" not in clean:
        return False
    if "var.aws_cli_version" not in clean or "var.postgres_image" not in clean:
        return False
    return True


def check_lockfiles(repo_root: Path | None = None) -> dict:
    root = repo_root or ROOT
    req_ok = _valid_requirements_lock(root / "requirements.lock")
    tf_results = {
        "terraform_bootstrap_oidc_lock": _valid_terraform_lock(root / "infra" / "bootstrap-oidc" / ".terraform.lock.hcl"),
        "terraform_evidence_lock": _valid_terraform_lock(root / "infra" / "evidence" / ".terraform.lock.hcl"),
        "terraform_cleanroom_lock": _valid_terraform_lock(root / "infra" / "cleanroom" / ".terraform.lock.hcl"),
    }
    pkr_template = root / "packer" / "validator-ami.pkr.hcl"
    pkr_tpl_ok = pkr_template.is_file()
    pkr_requirement_ok = _valid_packer_plugin_requirement(pkr_template)
    pkr_artifact_pins_ok = _valid_packer_artifact_pins(pkr_template)

    status = {
        "requirements_lock": req_ok,
        **tf_results,
        "packer_plugin_requirement": pkr_requirement_ok,
        "packer_artifact_pins": pkr_artifact_pins_ok,
        "packer_template_present": pkr_tpl_ok,
        "packer_plugin_lock_required": False,
        "packer_lockfile_note": "Packer pins required_plugins in the template and installs/verifies plugins with `packer init`; it does not use Terraform's .terraform.lock.hcl format.",
    }
    required = [req_ok, *tf_results.values(), pkr_requirement_ok, pkr_artifact_pins_ok, pkr_tpl_ok]
    status["all_present"] = all(required)
    status["all_valid"] = all(required)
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

    # 2. Terraform multi-platform provider lockfiles across all 3 roots.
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

    # 3. Packer installs/verifies the precisely pinned required plugin. This is not a build.
    packer = shutil.which("packer")
    if not packer:
        print("ERROR: packer CLI not found in PATH.", file=sys.stderr)
        return 2
    if not _valid_packer_plugin_requirement(PACKER_FILE):
        print("ERROR: Packer amazon plugin must have an exact source and version pin before packer init.", file=sys.stderr)
        return 2
    if not _valid_packer_artifact_pins(PACKER_FILE):
        print("ERROR: Packer must pin an exact AWS CLI ZIP SHA-256 and immutable PostgreSQL 17 image digest before packer init.", file=sys.stderr)
        return 2
    subprocess.run([packer, "init", str(PACKER_FILE)], check=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate or strictly audit RestoreProof supply-chain pins.")
    parser.add_argument("--apply", action="store_true", help="Generate Python/Terraform locks and run packer init on a connected workstation.")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any required lockfile or tool-version pin is missing/invalid.")
    args = parser.parse_args(argv)

    if args.apply:
        return apply_lockfiles()

    report = check_lockfiles()
    print(json.dumps(report, indent=2))
    if args.strict and report["all_valid"] is not True:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
