#!/usr/bin/env python3
"""RestoreProof Detached Ed25519 Offline Operator Evidence Signer & Verifier (v6.2-Hardening-RC1).

Provenance contract (NEW-ARCH-06):
- Signs exact canonical JSON bytes (sort_keys=True, separators=(",", ":"), ensure_ascii=False)
  of a RestoreProof evidence manifest using Ed25519.
- Emits a detached signature document (.sig.json) with key_id, public_key_fingerprint,
  algorithm="Ed25519", manifest_sha256, signer_identity, signer_class="operator_offline",
  and signed_at.
- Verification REQUIRES an external trusted public-key allowlist (never trusts a public key
  bundled inside the evidence or signature file itself).
- Offline operator signatures prove operator-signed integrity/authenticity only — they do NOT
  establish AWS-origin attestation (`aws_origin_established` is always False for operator_offline).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def canonical_manifest_bytes(manifest: dict[str, Any]) -> bytes:
    """Deterministic canonical UTF-8 JSON bytes over the full manifest object."""
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def public_key_raw_bytes(pub: Ed25519PublicKey) -> bytes:
    return pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def public_key_fingerprint(pub: Ed25519PublicKey) -> str:
    return hashlib.sha256(public_key_raw_bytes(pub)).hexdigest()


def public_key_to_spki_b64(pub: Ed25519PublicKey) -> str:
    """DER SubjectPublicKeyInfo base64 — directly importable by Web Crypto SubtleCrypto.importKey('spki', ...)."""
    der = pub.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return base64.b64encode(der).decode("ascii")


def load_public_key_from_entry(entry: dict[str, Any]) -> Ed25519PublicKey:
    if "public_key_spki_b64" in entry:
        der = base64.b64decode(entry["public_key_spki_b64"], validate=True)
        key = serialization.load_der_public_key(der)
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError("Trusted key is not Ed25519")
        return key
    if "public_key_raw_b64" in entry:
        raw = base64.b64decode(entry["public_key_raw_b64"], validate=True)
        return Ed25519PublicKey.from_public_bytes(raw)
    if "public_key_pem" in entry:
        key = serialization.load_pem_public_key(entry["public_key_pem"].encode("utf-8"))
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError("Trusted key is not Ed25519")
        return key
    raise ValueError("Trusted key entry must contain public_key_spki_b64, public_key_raw_b64, or public_key_pem")


def generate_operator_keypair(key_id: str, signer_identity: str) -> tuple[Ed25519PrivateKey, dict[str, Any]]:
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    trusted_entry = {
        "key_id": key_id,
        "signer_identity": signer_identity,
        "signer_class": "operator_offline",
        "algorithm": "Ed25519",
        "public_key_spki_b64": public_key_to_spki_b64(pub),
        "public_key_raw_b64": base64.b64encode(public_key_raw_bytes(pub)).decode("ascii"),
        "public_key_fingerprint": public_key_fingerprint(pub),
        "revoked": False,
    }
    return priv, trusted_entry


def sign_manifest(
    manifest: dict[str, Any],
    private_key: Ed25519PrivateKey,
    *,
    key_id: str,
    signer_identity: str,
    signed_at: str | None = None,
) -> dict[str, Any]:
    """Create detached Ed25519 signature over canonical manifest bytes."""
    canonical = canonical_manifest_bytes(manifest)
    digest = hashlib.sha256(canonical).hexdigest()
    sig_bytes = private_key.sign(canonical)
    pub = private_key.public_key()
    return {
        "schema_version": "restoreproof.detached_signature.v1",
        "algorithm": "Ed25519",
        "key_id": key_id,
        "public_key_fingerprint": public_key_fingerprint(pub),
        "manifest_sha256": digest,
        "signer_identity": signer_identity,
        "signer_class": "operator_offline",
        "aws_origin_established": False,
        "signed_at": signed_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "signature_b64": base64.b64encode(sig_bytes).decode("ascii"),
    }


def verify_detached_signature(
    manifest: dict[str, Any],
    signature_doc: dict[str, Any],
    trusted_keys: list[dict[str, Any]],
    *,
    raw_signature_text: str | None = None,
    raw_manifest_bytes_override: bytes | None = None,
) -> dict[str, Any]:
    """Verify detached Ed25519 signature strictly against an external trusted public-key allowlist.

    Separates:
      - hash_verified: canonical manifest SHA-256 matches signature_doc["manifest_sha256"]
      - signature_verified: cryptographic Ed25519 signature verifies over canonical bytes
      - signer_trusted: key_id exists in external trusted allowlist, is not revoked, and fingerprint matches
      - aws_origin_established: always False for operator_offline signatures
    """
    errors: list[str] = []

    # Reject duplicate JSON keys in raw signature metadata if raw text supplied
    if raw_signature_text is not None:
        def _reject_dupes(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for k, v in pairs:
                if k in out:
                    raise ValueError(f"Duplicate key in signature metadata: {k!r}")
                out[k] = v
            return out
        try:
            json.loads(raw_signature_text, object_pairs_hook=_reject_dupes)
        except Exception as exc:  # noqa: BLE001
            return {
                "hash_verified": False,
                "signature_verified": False,
                "signer_trusted": False,
                "aws_origin_established": False,
                "errors": [f"duplicate_or_malformed_signature_metadata: {exc}"],
            }

    # Reject any embedded/bundle-supplied public key inside signature_doc if no matching external trusted key
    if signature_doc.get("algorithm") != "Ed25519":
        errors.append(f"Unsupported algorithm: {signature_doc.get('algorithm')!r}")

    key_id = signature_doc.get("key_id")
    sig_b64 = signature_doc.get("signature_b64")
    claimed_digest = signature_doc.get("manifest_sha256")
    claimed_fp = signature_doc.get("public_key_fingerprint")

    canonical = raw_manifest_bytes_override if raw_manifest_bytes_override is not None else canonical_manifest_bytes(manifest)
    actual_digest = hashlib.sha256(canonical).hexdigest()
    hash_verified = bool(claimed_digest and actual_digest == claimed_digest)
    if not hash_verified:
        errors.append("manifest_sha256_mismatch")

    # Find key in EXTERNAL trusted allowlist only
    matched_entry: dict[str, Any] | None = None
    for entry in trusted_keys:
        if entry.get("key_id") == key_id:
            matched_entry = entry
            break

    signer_trusted = False
    signature_verified = False

    if matched_entry is None:
        errors.append(f"untrusted_or_unknown_key_id:{key_id}")
        # If caller supplied an untrusted verification key explicitly via signature_doc.get("untrusted_embedded_public_key_spki_b64"),
        # we can still check cryptographic validity separately while keeping signer_trusted=False (V62-18).
        embedded = signature_doc.get("untrusted_public_key_spki_b64")
        if embedded and sig_b64:
            try:
                pub = load_public_key_from_entry({"public_key_spki_b64": embedded})
                pub.verify(base64.b64decode(sig_b64, validate=True), canonical)
                signature_verified = hash_verified
            except Exception:  # noqa: BLE001
                signature_verified = False
    else:
        if matched_entry.get("revoked", False):
            errors.append(f"key_revoked:{key_id}")
        try:
            pub = load_public_key_from_entry(matched_entry)
            actual_fp = public_key_fingerprint(pub)
            if claimed_fp and claimed_fp != actual_fp:
                errors.append("public_key_fingerprint_mismatch")
            else:
                sig_bytes = base64.b64decode(sig_b64 or "", validate=True)
                pub.verify(sig_bytes, canonical)
                signature_verified = hash_verified
                if not matched_entry.get("revoked", False) and signature_verified:
                    signer_trusted = True
        except InvalidSignature:
            errors.append("invalid_ed25519_signature")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"signature_verification_error:{exc}")

    return {
        "hash_verified": hash_verified,
        "signature_verified": signature_verified,
        "signer_trusted": signer_trusted,
        "signer_class": signature_doc.get("signer_class", "unknown"),
        "signer_identity": signature_doc.get("signer_identity"),
        "key_id": key_id,
        "aws_origin_established": False,  # Operator offline signature NEVER establishes AWS origin
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="RestoreProof detached Ed25519 offline operator signer/verifier")
    sub = parser.add_subparsers(dest="cmd", required=True)

    gen = sub.add_parser("keygen", help="Generate offline operator Ed25519 keypair + trusted allowlist entry")
    gen.add_argument("--key-id", required=True)
    gen.add_argument("--signer-identity", required=True)
    gen.add_argument("--private-out", required=True, type=Path)
    gen.add_argument("--trusted-out", required=True, type=Path)

    sgn = sub.add_parser("sign", help="Sign an evidence manifest JSON with an offline Ed25519 private key")
    sgn.add_argument("--manifest", required=True, type=Path)
    sgn.add_argument("--private-key", required=True, type=Path)
    sgn.add_argument("--key-id", required=True)
    sgn.add_argument("--signer-identity", required=True)
    sgn.add_argument("--out", required=True, type=Path)

    ver = sub.add_parser("verify", help="Verify a detached Ed25519 signature against an external trusted key allowlist")
    ver.add_argument("--manifest", required=True, type=Path)
    ver.add_argument("--signature", required=True, type=Path)
    ver.add_argument("--trusted-keys", required=True, type=Path)

    args = parser.parse_args()
    if args.cmd == "keygen":
        priv, entry = generate_operator_keypair(args.key_id, args.signer_identity)
        pem = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        args.private_out.write_bytes(pem)
        args.trusted_out.write_text(json.dumps({"trusted_keys": [entry]}, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "KEYGEN_OK", "key_id": args.key_id, "fingerprint": entry["public_key_fingerprint"]}))
        return 0
    if args.cmd == "sign":
        priv = serialization.load_pem_private_key(args.private_key.read_bytes(), password=None)
        if not isinstance(priv, Ed25519PrivateKey):
            raise SystemExit("Private key must be Ed25519")
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        sig_doc = sign_manifest(manifest, priv, key_id=args.key_id, signer_identity=args.signer_identity)
        args.out.write_text(json.dumps(sig_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"status": "SIGNED_OFFLINE", "out": str(args.out), "manifest_sha256": sig_doc["manifest_sha256"]}))
        return 0
    if args.cmd == "verify":
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        raw_sig = args.signature.read_text(encoding="utf-8")
        sig_doc = json.loads(raw_sig)
        trusted_doc = json.loads(args.trusted_keys.read_text(encoding="utf-8"))
        trusted_list = trusted_doc.get("trusted_keys", trusted_doc) if isinstance(trusted_doc, dict) else trusted_doc
        res = verify_detached_signature(manifest, sig_doc, trusted_list, raw_signature_text=raw_sig)
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0 if (res["hash_verified"] and res["signature_verified"] and res["signer_trusted"]) else 3
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
