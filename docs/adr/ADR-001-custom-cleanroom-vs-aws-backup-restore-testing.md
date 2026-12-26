# ADR-001: Custom Ephemeral Cleanroom vs. Native AWS Backup Restore Testing

- **Status:** Accepted
- **Date:** 2026-12-24
- **Region:** `ap-south-1` (Mumbai)

## Context
RestoreProof must prove that a self-managed PostgreSQL 17 cluster running on EC2 arm64 with separate `PGDATA` and `PGWAL` EBS volumes can survive a forced crash, replay WAL cleanly, satisfy deterministic transaction watermarks, and pass offline `pg_checksums --check`.

## Options Considered
1. **Native AWS Backup Restore Testing** — Managed orchestration (`StartRestoreJob`), `$1.50`/recovery point evaluation fee (`us-east-1` baseline; `$3.00`/test for 2 EBS volumes) plus custom EventBridge/Lambda validation.
2. **Custom Step Functions + Packer Cleanroom (RestoreProof)** — Ephemeral private, internet-isolated VPC, `ec2:CreateSnapshots`, `t4g.small` validator AMI, SSM Run Command, `$0` evaluation fee (`~₹6.14`/1-hr drill incl. 18% GST).

## Decision
Adopt **Option 2 (Custom Ephemeral Cleanroom)** as the primary verification engine. Native AWS Backup Restore Testing only validates that EBS volumes can be recreated via API; it cannot mount split `PGDATA`/`PGWAL` volumes, run PostgreSQL 17 WAL replay, execute offline `pg_checksums --check`, or verify deterministic application watermarks without building the exact same custom VPC validator anyway.

## Residual Risk & Revisit Triggers
- **Residual Risk:** Custom Terraform, Packer, and Step Functions code must be maintained across PostgreSQL major upgrades.
- **Revisit Triggers:** Switch to or layer native AWS Backup Restore Testing if the database migrates to managed RDS/Aurora PostgreSQL, or if the fleet expands beyond 30 heterogeneous AWS resource types.
