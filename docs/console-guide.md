# RestoreProof Evidence Console — User Guide

## Purpose

`web/index.html` is a static, browser-only evidence viewer. It helps beginners understand the RestoreProof recovery lifecycle and lets engineers inspect JSON artifacts produced by the local harness or an approved AWS drill.

The console is **not** an AWS control plane. It has no button or browser integration for starting snapshots, launching EC2, invoking Step Functions, changing IAM, or deleting resources. It does not call a backend, send telemetry, or upload selected files. Internal engineering audit logs and internal billing models are kept in `docs/` and are intentionally excluded from the public console UI.

## First visit and site tour

On the first visit, the console offers a seven-step tour covering Overview, empty-state honesty, Evidence runs, Verification checks, How it works, Compliance, and the Runbook. Use **Take the tour** in the top bar to replay it at any time.

## Beginner and Engineer views

- **Beginner** is the default. It prioritizes plain-language explanations, workflow steps, and clear next actions.
- **Engineer** reveals deeper implementation notes, review-summary export, and raw technical context.

## Main pages (6 pages)

1. **Overview:** Starts 100% empty (`AWAITING EVIDENCE`). Metrics update only after you load files or explicitly click the opt-in synthetic demo button.
2. **Evidence runs:** Drag-and-drop or select local JSON files (up to 5 MB each), or click **Load synthetic demo (not live)** to inspect 3 clearly tagged `SYNTHETIC FIXTURE` scenarios (`PASS`, `CHECKSUM_CORRUPTION`, and `FORGED VERDICT DETECTED`) without needing Docker first.
3. **Verification checks:** Evaluates local scenario results, API receipts, cluster-state records, and AWS manifests (`restoreproof-evidence/` and `restoreproof.evidence.v1`). Automatically flags `FORGED VERDICT DETECTED` if a file claims `PASS` while underlying checks failed.
4. **How it works:** Walks through the 5-stage recovery lifecycle from deterministic workload to cleanroom validation and teardown.
5. **Compliance:** Compares RestoreProof against native AWS Backup Restore Testing, maps controls to SOC 2, ISO 27001:2022, NIST CSF 2.0, MITRE ATT&CK T1490, and India RBI guidelines, and summarizes 6 verified EC2 Nitro / PostgreSQL 17 recovery safeguards.
6. **Runbook & commands:** Exact Windows PowerShell commands for local preflight, Docker Compose scenarios, offline `pg_checksums`, `verify_evidence.py`, and destructive volume cleanup warnings.

## Evidence interpretation rules

- `FILE REPORTS PASS` means the selected JSON fields report a passing result under the viewer's stated comparison. It does not mean the file is signed or authentic.
- `FILE REPORTS FAILURE` means the selected file reports a failed integrity, checksum, watermark, or forged-verdict check.
- `SYNTHETIC FIXTURE` identifies deterministic demonstration fixtures; they are never live runs.
- RTO is displayed only when an imported artifact includes `rto_seconds`.
- RPO is not calculated from a sequence watermark alone. It requires a timestamped recovery-point boundary and an agreed measurement rule.

## Local use

```powershell
py -m http.server 8080 --directory web
```

Then open `http://127.0.0.1:8080`. For GitHub Pages, publish `web/` as the static site root.
