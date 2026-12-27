# RestoreProof — Phase 1 Windows Toolchain and Execution Contract

**Applies to:** `scripts/run_phase1_windows.ps1`  
**Runner implementation revision:** `0f5d2e659a478784376e7ffd707df934b735d23a`  
**Runner code verification:** [GitHub Actions Run #170](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52010843980) — both jobs passed, 170 offline tests.  
**Latest branch-head verification:** [GitHub Actions Run #172](https://github.com/NAENSTUDIOS/RestoreProof/actions/runs/52011326453) — both jobs passed on documentation head `88dba31a306e0d3bc333f89a3e5d70ae7d47be5a`.  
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
| Checkov | 3.2.389 | Separate `.tools/checkov-venv`; does not mutate the project test environment. |
| Terraform | 1.10.5 | Official HashiCorp Windows AMD64 archive, pinned SHA-256; backend-free init with `-lockfile=readonly`. |
| Packer | 1.16.3 | Official HashiCorp Windows AMD64 archive, pinned SHA-256; `init`, `fmt -check`, static `validate` only. |
| ShellCheck | 0.10.0 | Windows release ZIP, pinned SHA-256. |
| TFLint | 0.66.0 | Upstream checksums manifest hash and Windows AMD64 archive hash pinned. |
| Bash | Git for Windows Bash | Located without global PATH edits; tracked shell paths normalized for Git Bash. |
| Docker Compose | v2 | Docker Desktop local daemon; Linux-container mode. |

Tool archives are cached under ignored `.tools/cache/`. Each run rechecks cached archive SHA-256 and re-extracts its executable under ignored `.tools/bin/`; an altered cache is refused. Python environments live in ignored `.venv/` and `.tools/checkov-venv/`.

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
