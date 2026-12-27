# RestoreProof — Phase 1 Windows Toolchain and Execution Contract

**Applies to:** `scripts/run_phase1_windows.ps1`  
**Runner implementation revision:** `895081b4dd20aa0471fd8819058b386044a49594`  
**Runner code verification:** [GitHub Actions Run #178](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52062513974) — both jobs passed, 171 offline tests.  
**Latest branch-head verification:** [GitHub Actions Run #179](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52062654882) — both jobs passed on documentation head `43f6e88e788255393190089ef13ff3595db09f33`.  
**AWS boundary:** no AWS CLI invocation, SDK/API call, credential lookup, deployment, snapshot, restore, Packer build, Terraform plan/apply/destroy or AWS spend.

## One command at final handoff

Run from a clean clone of the `chatgpt/rc5-engineering` branch, at the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_phase1_windows.ps1
```

The runner itself fetches the remote engineering branch, fast-forwards only, and requires local `HEAD` to match `origin/chatgpt/rc5-engineering` exactly. It refuses dirty trees, divergent/local-only commits and any other branch.

## Machine prerequisites

- Windows 10/11 x64 with PowerShell 5.1+.
- Git for Windows with Git Bash.
- Python Launcher (`py`) with Python 3.12 installed.
- Docker Desktop using Linux containers, Docker Compose v2 and a local named-pipe Docker endpoint.
- Network access for pinned software archives, Python packages, Terraform providers, the Packer Amazon plugin and the immutable PostgreSQL 17 image.

No administrator installation of Terraform, Packer, ShellCheck, TFLint or Checkov is required. The script downloads its pinned versions into ignored repository-local paths and does not modify the system PATH.

## Tool versions and verification

| Tool | Pinned version | Installation / verification |
|---|---:|---|
| Python | 3.12 | Project `.venv` from the installed Python Launcher; project runtime/development requirements installed locally. |
| Checkov | 3.2.389 | Separate `.tools/checkov-venv` running Python 3.12; the runner validates its interpreter version and preserves/recreates incompatible environments. |
| Packer plugins | Amazon plugin 1.3.3 (template-pinned) | `PACKER_PLUGIN_PATH` points to ignored repository-local `.tools/packer-plugins`; the original process environment value is restored at exit. |
| Terraform | 1.10.5 | Official HashiCorp Windows AMD64 archive, pinned SHA-256; backend-free init with `-lockfile=readonly`. |
| Packer | 1.16.3 | Official HashiCorp Windows AMD64 archive, pinned SHA-256; `init`, `fmt -check`, static `validate` only. |
| ShellCheck | 0.10.0 | Windows release ZIP, pinned SHA-256. |
| TFLint | 0.66.0 | Upstream checksums manifest hash and Windows AMD64 archive hash pinned. |
| Bash | Git for Windows Bash | Located without global PATH edits; tracked shell paths normalized for Git Bash. |
| Docker Compose | v2 | Docker Desktop local daemon; Linux-container mode. |

### Exact Windows archive pins

The runner downloads the named release archive and compares its SHA-256 with the committed value before extraction. The TFLint release checksums manifest is itself hash-pinned, then its Windows AMD64 archive entry is compared with the separately pinned value.

| Archive | SHA-256 | Release source |
|---|---|---|
| `terraform_1.10.5_windows_amd64.zip` | `4e2c6b7232aa30026baf9fe575f1bf4006c2a0cbbcdcbd244573dc188b439239` | [HashiCorp Terraform 1.10.5 checksum list](https://releases.hashicorp.com/terraform/1.10.5/terraform_1.10.5_SHA256SUMS) |
| `packer_1.16.3_windows_amd64.zip` | `257bb1af9ff9771aaa5542ee764c439d0983b6e28d6ae2f6e0e3b586489bc108` | [HashiCorp Packer 1.16.3 release](https://releases.hashicorp.com/packer/1.16.3/) and its SHA256SUMS file |
| `shellcheck-v0.10.0.zip` | `eb6cd53a54ea97a56540e9d296ce7e2fa68715aa507ff23574646c1e12b2e143` | [ShellCheck v0.10.0 GitHub release](https://github.com/koalaman/shellcheck/releases/tag/v0.10.0) |
| `tflint_windows_amd64.zip` | `e3acd1d89c735ce6e09108c9277f26076ebeb385c1f77a73c1cbf1826ed626a7` | [TFLint v0.66.0 checksums.txt](https://github.com/terraform-linters/tflint/releases/download/v0.66.0/checksums.txt); manifest SHA-256 `d69beed409567ffb05b76bb62c9bdea57b8bc97dd46d02378bbf017c54846e40` |

The separate Packer input archive is the AWS CLI v2.44.5 Linux ARM64 ZIP; its SHA-256 is `6b06897de683ac09777eb96f8b1a5834fbf16a814f9a81dee23ba9960f43702b`. The runner downloads it only to verify the Packer template pin and never executes it on Windows.

Tool archives are cached under ignored `.tools/cache/`. Each run rechecks cached archive SHA-256 and re-extracts its executable under ignored `.tools/bin/`; an altered cache is refused. Python environments live in ignored `.venv/` and `.tools/checkov-venv/`; the main and Checkov environments are both checked for Python 3.12. Packer plugin binaries are stored under ignored `.tools/packer-plugins/`, not the user's profile cache. If either Python environment is incomplete, or the project `.venv` uses a Python minor version other than 3.12, the runner moves the incompatible folder into ignored `.tools/preserved-environments/` and recreates the correct environment. It preserves the old folder instead of deleting it.

## Gates performed

A. Python compile, full offline unit suite, structural ASL/HCL audit, custom IaC policy audit, synthetic evidence pass/fail/tamper fixtures and strict lock inventory.

B. Terraform format check and backend-free, lockfile-readonly `init` + `validate` for `infra/bootstrap-oidc`, `infra/evidence` and `infra/cleanroom`.

C. Verify the official AWS CLI v2.44.5 ARM64 ZIP SHA-256 without executing AWS CLI; Packer 1.16.3 plugin init, formatting and static validation with a synthetic AMI ID only.

D. Bash syntax and ShellCheck for all tracked repository shell scripts; TFLint across three roots; Checkov Terraform scan.

E. Local PostgreSQL 17 graceful and forced-crash/WAL-recovery scenarios; mount contract; recovered watermark no lower than acknowledged writes; row sequence and payload SHA-256 parity; `pg_amcheck`; offline `pg_checksums`; isolated Compose teardown.

The JSON report lists every gate separately and only reports Gates A–E complete when each named gate has exactly one PASS entry and the Docker cleanup audit passes. A first failure stops the runner, writes failure evidence and exits nonzero.

## Docker isolation and cleanup

- Generates a 48-bit random Compose project name and a distinct API image tag.
- Forces Compose to this repository's `compose.yaml`, clears ambient profiles, and generates throwaway local database passwords.
- Requires Docker to be local (named pipe or Unix socket) and use Linux containers.
- Checks the project has no pre-existing containers, volumes or networks and verifies the unique API image tag is absent before authorizing cleanup.
- If any resource is already present or Docker cannot conclusively prove absence, it stops and does **not** delete that project or image.
- Removes only the exact generated Compose project, audits its containers/networks/volumes, and removes only its unique API image tag.
- Does not run `docker system prune` or global builder cleanup. The immutable PostgreSQL base image and Docker build cache may remain as local reusable cache.

The runner temporarily sets process-level Compose variables and restores their prior values. It preserves any pre-existing scenario output files and writes this run's JSON/TSV evidence and transcript under a UTC-timestamped folder in `artifacts/phase-1-windows/`.

## Strict no-AWS boundary

The AWS CLI v2.44.5 ARM64 archive is downloaded solely for SHA-256 verification. The AWS CLI is never executed. Packer validates with the synthetic AMI ID `ami-0123456789abcdef0`, which does not prove an AMI exists. Terraform init uses `-backend=false`, `-input=false` and `-lockfile=readonly`. No AWS credentials are read or used.

## Phase 1 closure rule

Hosted Linux CI is supporting evidence only. Phase 1 remains **IN PROGRESS** and earns 0/5 points until the user later runs the consolidated runner on the designated Windows workstation, Gates A–E pass, the generated report/transcript are reviewed, and GitHub Actions Gate F is green for the exact commit recorded in the report.
