# RestoreProof (`v6.2-Hardening-RC5` engineering candidate)

**PostgreSQL 17 crash-consistent multi-volume EBS backup & private, internet-isolated cleanroom restore verification** for AWS `ap-south-1` (Mumbai), baseline preserved from `v6.2-Hardening-RC4` (RC4 archive SHA-256: `1383ccd732206a96cd3d53227eff59bc361298ee4e2ef6a219d8c0e00405fbdc`). RC5 engineering changes close seven RC4 findings and two additional final-review defects while re-verifying the nine RC3 audit closures.

> **Release status:** RC5 source hardening passes the offline suite (`141/141` tests, `29/29` ASL states reachable, `24/24` custom IaC policy checks) and the latest source/workflow GitHub CI run 51981933263 (source/workflow head c273e41b83d36dd1a8bb883a7ce1bc9d20268cf9) (ShellCheck, Terraform fmt/validate across all three roots, Checkov `219 passed / 0 failed / 27 documented skips`, and TFLint across all three roots). **Design Freeze and AWS deployment are NOT approved.** Hosted CI Gate F has passed. Hosted Gate A strict lock generation is now complete (`requirements.lock` and all three Terraform provider lockfiles; strict checker `all_present: true`, `all_valid: true`; Packer 1.16.3 initialized Amazon plugin 1.3.3). Connected Workstation Gates B–E and formal Gate G remain open: workstation Terraform/Packer validation, workstation linters, Docker Compose PostgreSQL 17 graceful/crash recovery, and owner/board sign-off. RC5 additionally closes the durable-lease lost-update race, enforces the orphan reaper's two-factor expiry/terminal-SFN gate without bypasses, declares S3 remote state for all three Terraform roots, and audits the complete regional/global teardown resource inventory. Hosted CI is not a substitute for the local crash-recovery drill. Target completion date: **January 30, 2027**.

RestoreProof proves recoverability—not just backup existence—by verifying separate `PGDATA`/`PGWAL` mount boundaries, Nitro NVMe EBS device resolution, contiguous row counts and canonical 64-hex `payload_sha256` integrity (`scripts/verify_row_stream.py`) across graceful and forced-crash recovery, online `pg_amcheck`, `pg_is_in_recovery()` completion, offline `pg_checksums --check`, strict two-stage schemas (`restoreproof.ssm_result.v1` and `restoreproof.evidence.v1` with `additionalProperties: false`), S3 Object Lock (`GOVERNANCE`) with future `RetainUntilDate` verification, durable S3 run leases with two-factor expired-lease orphan recovery, and paginated direct-API teardown audits including ENIs and `--include-untagged`.

## Repository Layout

```text
RestoreProof/
├── app/                         # FastAPI workload & deterministic watermark service
├── db/init/                     # PostgreSQL 17 role/schema bootstrap
├── schemas/                     # Strict Stage 1 (ssm_result.v1) & Stage 2 (evidence.v1) JSON Schemas
├── scripts/                     # Local harness, restoreproof_validate.sh, verify_row_stream.py, verify_evidence.py, iac_policy_audit.py (24 rules), structural_audit.py, generate_lockfiles.py, resolve_ebs_device.py, pg_checksums.py, teardown_audit.py
├── fixtures/synthetic_scenarios/# Deterministic offline chaos fixtures (strictly tagged synthetic_fixture)
├── infra/
│   ├── bootstrap-oidc/          # One-time GitHub OIDC provider + separated Plan/Apply IAM roles + remote state bucket
│   ├── evidence/                # Isolated long-lived Terraform state: S3 Object Lock (GOVERNANCE), mandatory VPCE PrincipalArn precondition, separated lifecycle & break-glass principals
│   └── cleanroom/               # Ephemeral Terraform state: private, internet-isolated VPC (0 NAT, 0 IGW), SSM + ssmmessages + S3 Gateway EPs, SFN, Budgets, durable-lease Reaper
├── statemachine/                # Fully async Step Functions Standard ASL (29/29 reachable states, zero blocking Lambda waiters, persistent poll counters)
├── lambdas/                     # Async Orchestrator (fail-closed durable lease & S3 snapshot journal, Object Lock retention verification) & two-factor Orphan Reaper
├── packer/                      # AL2023 arm64 PG17 Validator AMI (source_ami_filter binding image-id + owner with most_recent=false, pinned AWS CLI v2 SHA-256, SSM >= 3.3.40.0)
├── .github/workflows/           # Node 24 SHA-pinned CI + dual-role OIDC ephemeral-ops (separate plan/apply roles + S3 use_lockfile=true)
├── web/index.html               # Static Evidence Console (Web Crypto SHA-256 + Ed25519 signature verification + duplicate-key rejection + interactive pipeline)
├── docs/                        # architecture.md, threat-model.md, cost-model.md, compliance-and-benchmark.md, adr/, jan20-execution-playbook.md, runbook-teardown.md
└── tests/                       # 141 offline unit, control-plane, verifier, policy, RC2/RC3/RC4/RC5 hardening, and Node-vs-Python parity tests
```

## 1. Run Offline Verification First (₹0, Zero AWS Credentials)

```powershell
py -m compileall -q app scripts lambdas tests
py scripts/structural_audit.py
py scripts/iac_policy_audit.py
py -m unittest discover -s tests -p "test_*.py" -v
```

### Offline Tamper & Forged-Verdict Detection CLI

```powershell
# Valid 3-link synthetic hash chain (exits 0)
py scripts/verify_evidence.py fixtures/synthetic_scenarios/01_synthetic_pass.json fixtures/synthetic_scenarios/02_synthetic_watermark_regression.json fixtures/synthetic_scenarios/03_synthetic_checksum_corruption.json

# 1-byte tampered fixture attempting to hide corruption as PASS (exits 3: HASH_MISMATCH)
py scripts/verify_evidence.py fixtures/synthetic_scenarios/04_synthetic_tampered_forged_pass.json
```

### Open the Static Evidence Console

```powershell
py -m http.server 8080 --directory web
```

Then open `http://127.0.0.1:8080`.

### Local Docker Compose Crash-Recovery Harness (Connected Workstation Gate)

```powershell
py scripts/preflight.py
docker compose up -d --build --wait db api
docker compose exec -T db bash /usr/local/bin/check_restoreproof_mounts.sh
py scripts/run_scenario.py graceful
py scripts/run_scenario.py crash --crash-after-seconds 3  # includes pg_amcheck + verify_row_stream.py
py scripts/pg_checksums.py restored-db
docker compose --profile restore --profile tools down -v
```

## 2. Connected Workstation Gates & Gated AWS Deployment (`ap-south-1`)

> **Safety default:** Nothing in this repository deploys to AWS automatically. All AWS operations require explicit manual invocation or GitHub Environment approval (`aws-ephemeral-plan` / `aws-ephemeral-drill`).

1. **Generate & Verify Supply-Chain Lockfiles (Connected Workstation Gate A):**
   - `py scripts/generate_lockfiles.py --apply`
   - `py scripts/generate_lockfiles.py --strict` (verifies non-empty `--hash=sha256:` in `requirements.lock`, AWS provider hashes in all 3 `.terraform.lock.hcl` files, and the exact Packer Amazon plugin source/version pin in `packer/validator-ami.pkr.hcl`; Packer plugin initialization is verified with `packer init`, not a Terraform-style lockfile)
2. **Run Real Tooling Gates (Gates B–G):** `terraform validate` (all 3 roots), `packer validate`, `tflint`, `checkov`, `shellcheck`, Docker Compose PostgreSQL 17 integration, and GitHub Actions CI.
3. **Gated AWS Execution (Only After Design Freeze & Explicit Authorization):**
   - Provision `infra/bootstrap-oidc/` and `infra/evidence/` (S3 remote state with `use_lockfile=true`).
   - Build Validator AMI (`packer/validator-ami.pkr.hcl`) with pinned `source_ami_id`, `source_ami_owner`, `aws_cli_zip_sha256`, and `postgres:17-bookworm@sha256:<64-hex>`.
   - Run ephemeral cleanroom drill (`infra/cleanroom/`), verify evidence, destroy ephemeral stack, and prove zero leftovers:
     ```powershell
     py scripts/teardown_audit.py --live --include-untagged --region ap-south-1 --project RestoreProof
     ```

## Documentation

- [`BUILD_REPORT.md`](BUILD_REPORT.md) — latest source defect closures and remaining RC5 contract item
- [`docs/rc5-defect-ledger.md`](docs/rc5-defect-ledger.md) — RC4/RC5 findings, regression tests, and open Design Freeze work
- [`docs/jan20-execution-playbook.md`](docs/jan20-execution-playbook.md) — Connected workstation validation, GitHub CI, and gated AWS drill runbook (target completion: January 30, 2027)
- [`docs/compliance-and-benchmark.md`](docs/compliance-and-benchmark.md) — AWS Backup comparison, SOC 2 / ISO 27001 / NIST CSF 2.0 / MITRE T1490 / RBI mapping, and Nitro/PG17 traps
- [`docs/adr/`](docs/adr/) — Four numbered Architecture Decision Records (`ADR-001` through `ADR-004`)
- [`docs/architecture.md`](docs/architecture.md), [`docs/threat-model.md`](docs/threat-model.md), [`docs/cost-model.md`](docs/cost-model.md), [`docs/console-guide.md`](docs/console-guide.md), [`docs/runbook-teardown.md`](docs/runbook-teardown.md)
