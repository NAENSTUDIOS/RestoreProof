# ADR-004: Tamper-Evident Evidence Attestation (₹0 Dev Path to Production Signing)

- **Status:** Accepted
- **Date:** 2026-12-24

## Context
Evidence manifests must detect single-byte tampering and forged `PASS` verdicts while keeping developer AWS spend at ₹0 idle (avoiding a `$1/month` AWS KMS asymmetric CMK in dev).

## Options Considered
1. **Canonical JSON + SHA-256 Hash Chain + S3 `x-amz-checksum-sha256` (single `PutObject`) + S3 Object Lock** — `$0` extra fee; offline verifier (`scripts/verify_evidence.py`) validates strict JSON, canonical SHA-256, chain linkage, and independent semantic verdict reconciliation.
2. **AWS KMS Asymmetric Signing (`Sign` / `GetPublicKey`)** — Hardware-backed non-repudiation, `$1/month` per CMK + `$0.15/10,000` `Sign` calls (excluded from KMS free tier).
3. **Sigstore / Cosign (`cosign sign-blob --bundle`)** — Keyless OIDC or self-managed key signing with offline bundle verification.

## Decision
Implement **Option 1** as the default ₹0 developer baseline (enforced by `scripts/verify_evidence.py` and the static Evidence Console), with **Option 2 (AWS KMS Asymmetric)** or **Option 3 (Cosign self-managed key)** documented as the drop-in production attestation upgrade. Never treat an unsigned local JSON file as a cryptographically authenticated AWS attestation.

## Residual Risk & Revisit Triggers
- **Residual Risk:** Without an asymmetric signature, an attacker who obtains write access to both the manifest and its hash could rewrite a local JSON copy (though S3 Object Lock blocks overwriting locked S3 versions).
- **Revisit Triggers:** Enable AWS KMS asymmetric signing or Cosign bundle verification before presenting evidence to external SOC 2 / ISO 27001 / RBI auditors.
