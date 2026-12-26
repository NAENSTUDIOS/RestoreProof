# RestoreProof Cost Model (`ap-south-1` Mumbai — v1.1 Audited)

This cost model documents the exact billing assumptions, India AISPL GST math, orphan-leak risk, and cost-control guardrails for running RestoreProof on a paid AWS account.

- **Exchange Rate Assumption (Illustrative, Dec 2026):** `1 USD = ₹92.83 INR` (pre-tax)
- **India AISPL GST (18%):** `₹92.83 × 1.18 = ₹109.54 INR per USD` (tax-inclusive cash outflow; GST-registered businesses may reclaim 18% as Input Tax Credit)
- **Local Harness Mode (Docker Compose / Python unit tests):** **₹0.00** (zero AWS calls, zero cloud resources)

## 1. Per-Drill Ephemeral Cost (1-Hour Live Window, `ap-south-1`)

| Service / Resource | Usage in 1-Hour Drill | Unit Rate (USD, Pre-Tax) | Pre-Tax USD | Net Pre-GST INR (`₹92.83`) | Cash Outflow Incl. 18% GST (`₹109.54`) |
| :--- | :--- | :--- | ---: | ---: | ---: |
| 2× EC2 `t4g.small` (Source + Validator, `cpu_credits = "standard"`) | 2 instance-hours | `$0.0112 / hr` | `$0.0224` | `₹2.08` | `₹2.45` |
| 1× Public IPv4 (Source only; Cleanroom EC2 has `AssociatePublicIpAddress = False`) | 1 IP-hour | `$0.0050 / hr` | `$0.0050` | `₹0.46` | `₹0.55` |
| 2× VPC Interface Endpoints (`ssm`, `ssmmessages`, 1 AZ — no `ec2messages` needed on SSM Agent `>= 3.3.40.0`) | 2 endpoint-hours | `$0.0110 / hr` (verify regional rate) | `$0.0220` | `₹2.04` | `₹2.41` |
| EBS `gp3` volumes (~48 GB total across source + restored volumes) | 48 GB for 1 hr (`48 / 730` GB-mo) | `$0.096 / GB-mo` | `$0.0063` | `₹0.59` | `₹0.69` |
| Temporary EBS snapshots (deleted post-drill) | ~2–4 GB for 1 hr | `$0.050 / GB-mo` | `< $0.0003` | `< ₹0.03` | `< ₹0.03` |
| S3 Evidence Bucket (`< 10 MB` logs & manifests, 7-day dev retention) | `< 0.01 GB-mo` | `$0.025 / GB-mo` | `< $0.0001` | `< ₹0.01` | `< ₹0.01` |
| Account Free-Allowance Services (SFN Standard, Lambda, SSM Run Command, S3 Gateway EP, CloudWatch 7-day, EventBridge, AWS-managed SSE-S3) | Within shared account monthly free allowances | `$0.00` | `$0.0000` | `₹0.00` | `₹0.00` |
| **Total per 1-Hour Live Drill** | **All 16 services** | — | **`~$0.0560`** | **`~₹5.20`** | **`~₹6.14`** |

## 2. Optional Retained Asset vs. 24×7 Orphan Leak Risk (`RP-LOC-05`)

| Scenario | Resource State | Pre-Tax USD / mo | Net Pre-GST INR / mo | Incl. 18% GST INR / mo |
| :--- | :--- | ---: | ---: | ---: |
| **Intentional AMI Retention** | 8 GB Validator AMI backing snapshot kept between drills (`$0.05/GB-mo`) | `$0.40` | `₹37.13` | `₹43.82` |
| **24×7 Orphan Leak (2 SSM EPs, 1 AZ)** | Cleanroom `ssm` + `ssmmessages` endpoints forgotten running all month (730 hrs) | `$16.06` | `₹1,490.85` | `₹1,759.21` |
| **24×7 Orphan Leak (2 SSM EPs, 2 AZs)** | Same leak across 2 AZs (1,460 endpoint-hours) | `$32.12` | `₹2,981.70` | `₹3,518.42` |

> **Why teardown discipline matters:** A single forgotten cleanroom VPC endpoint costs ~**285× more** over a month than a 1-hour drill. Always run `terraform destroy` + `python3 scripts/teardown_audit.py --live --region ap-south-1 --project RestoreProof` immediately after every session.

## 3. `t4g.small` Performance Trade-Off (`RP-LOC-06`)

Setting `CreditSpecification: {CpuCredits: "standard"}` eliminates `$0.04/vCPU-hr` Unlimited surplus charges, but caps sustained CPU at **20% baseline** (24 credits/hr) once burst credits are exhausted, and `t4g.small` EBS baseline throughput is **21.75 MB/s** (260.6 MB/s burst). For datasets larger than ~10–20 GB, expect longer `pg_checksums --check` RTO or bump the validator instance size during the drill.
