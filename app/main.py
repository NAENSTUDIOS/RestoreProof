from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

try:
    import psycopg
    from psycopg.rows import dict_row
    from psycopg.types.json import Jsonb
    _PSYCOPG_ERROR: type[Exception] = psycopg.Error
except ImportError:  # Allows in-process FastAPI TestClient contract testing without libpq/psycopg
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]

    class Jsonb:  # type: ignore[no-redef]
        def __init__(self, obj: Any) -> None:
            self.obj = obj

    class _PsycopgUnavailableError(RuntimeError):
        pass

    _PSYCOPG_ERROR = _PsycopgUnavailableError

from app.core import chain_digest, make_payload, payload_digest

def _get_db_config() -> dict[str, Any]:
    return {
        "host": os.environ.get("DB_HOST", "db"),
        "port": int(os.environ.get("DB_PORT", "5432")),
        "dbname": os.environ.get("DB_NAME", "restoreproof"),
        "user": os.environ.get("DB_USER", "restoreproof_app"),
        "password": os.environ["DB_PASSWORD"],
        "connect_timeout": 5,
    }
app = FastAPI(title="RestoreProof Local Workload API", version="0.1.0")


class AppendRequest(BaseModel):
    batch_id: UUID
    count: int = Field(ge=1, le=500)
    seed: str = Field(min_length=1, max_length=128)


@contextmanager
def db_connection():
    conn = psycopg.connect(**_get_db_config(), row_factory=dict_row)
    try:
        yield conn
    finally:
        conn.close()


def _receipt(conn: Any, run_id: UUID) -> dict[str, Any]:
    metadata = conn.execute(
        "SELECT run_id::text AS run_id, seed FROM restoreproof.run_metadata WHERE run_id=%s",
        (run_id,),
    ).fetchone()
    if metadata is None:
        raise HTTPException(status_code=404, detail="run_not_found")

    rows = conn.execute(
        """SELECT sequence, payload, payload_sha256, committed_at
           FROM restoreproof.committed_writes
           WHERE run_id=%s ORDER BY sequence""",
        (run_id,),
    ).fetchall()

    high_watermark = 0
    valid = True
    reasons: list[str] = []
    digests: list[tuple[int, str]] = []
    for row in rows:
        sequence = int(row["sequence"])
        expected_sequence = high_watermark + 1
        if sequence != expected_sequence:
            valid = False
            reasons.append(f"sequence_gap_expected_{expected_sequence}_found_{sequence}")
            break
        expected_payload = make_payload(metadata["run_id"], sequence, metadata["seed"])
        actual_payload = row["payload"]
        expected_hash = payload_digest(expected_payload)
        if actual_payload != expected_payload:
            valid = False
            reasons.append(f"payload_mismatch_at_{sequence}")
            break
        if row["payload_sha256"].strip() != expected_hash:
            valid = False
            reasons.append(f"payload_hash_mismatch_at_{sequence}")
            break
        high_watermark = sequence
        digests.append((sequence, expected_hash))

    return {
        "run_id": metadata["run_id"],
        "row_count": len(rows),
        "highest_contiguous_sequence": high_watermark,
        "chain_sha256": chain_digest(digests),
        "integrity": "INTEGRITY_OK" if valid and high_watermark == len(rows) else "INTEGRITY_MISMATCH",
        "reasons": reasons,
        "last_commit_time": rows[-1]["committed_at"].isoformat() if rows else None,
    }


@app.get("/live")
def live() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health")
def health() -> dict[str, str]:
    try:
        with db_connection() as conn:
            conn.execute("SELECT 1").fetchone()
        return {"status": "ok", "database": "reachable"}
    except Exception as exc:  # noqa: BLE001 - health endpoint must surface DB dependency failure
        raise HTTPException(status_code=503, detail="database_unavailable") from exc


@app.post("/v1/runs/{run_id}/append")
def append_batch(run_id: UUID, request: AppendRequest) -> dict[str, Any]:
    try:
        with db_connection() as conn:
            with conn.transaction():
                conn.execute(
                    """INSERT INTO restoreproof.run_metadata(run_id, seed)
                       VALUES (%s, %s) ON CONFLICT (run_id) DO NOTHING""",
                    (run_id, request.seed),
                )
                metadata = conn.execute(
                    """SELECT seed FROM restoreproof.run_metadata
                       WHERE run_id=%s FOR UPDATE""",
                    (run_id,),
                ).fetchone()
                if metadata is None or metadata["seed"] != request.seed:
                    raise HTTPException(status_code=409, detail="run_seed_conflict")

                prior_batch = conn.execute(
                    """SELECT first_sequence, last_sequence, item_count
                       FROM restoreproof.append_batches
                       WHERE run_id=%s AND batch_id=%s""",
                    (run_id, request.batch_id),
                ).fetchone()
                if prior_batch is not None:
                    if int(prior_batch["item_count"]) != request.count:
                        raise HTTPException(status_code=409, detail="batch_id_reused_with_different_count")
                else:
                    last = conn.execute(
                        """SELECT COALESCE(MAX(sequence), 0) AS last_sequence
                           FROM restoreproof.committed_writes WHERE run_id=%s""",
                        (run_id,),
                    ).fetchone()
                    first_sequence = int(last["last_sequence"]) + 1
                    last_sequence = first_sequence + request.count - 1
                    conn.execute(
                        """INSERT INTO restoreproof.append_batches
                           (run_id, batch_id, first_sequence, last_sequence, item_count)
                           VALUES (%s, %s, %s, %s, %s)""",
                        (run_id, request.batch_id, first_sequence, last_sequence, request.count),
                    )
                    values = []
                    for sequence in range(first_sequence, last_sequence + 1):
                        payload = make_payload(str(run_id), sequence, request.seed)
                        values.append((
                            run_id,
                            sequence,
                            request.batch_id,
                            f"{run_id}:{sequence}",
                            Jsonb(payload),
                            payload_digest(payload),
                        ))
                    conn.cursor().executemany(
                        """INSERT INTO restoreproof.committed_writes
                           (run_id, sequence, batch_id, idempotency_key, payload, payload_sha256)
                           VALUES (%s, %s, %s, %s, %s, %s)""",
                        values,
                    )

            receipt = _receipt(conn, run_id)
            receipt["batch_id"] = str(request.batch_id)
            receipt["requested_count"] = request.count
            return receipt
    except HTTPException:
        raise
    except _PSYCOPG_ERROR as exc:
        raise HTTPException(status_code=500, detail="database_operation_failed") from exc


@app.get("/v1/runs/{run_id}/watermark")
def watermark(run_id: UUID) -> dict[str, Any]:
    try:
        with db_connection() as conn:
            return _receipt(conn, run_id)
    except _PSYCOPG_ERROR as exc:
        raise HTTPException(status_code=503, detail="database_operation_failed") from exc


@app.get("/v1/runs/{run_id}/verify")
def verify(run_id: UUID) -> dict[str, Any]:
    try:
        with db_connection() as conn:
            receipt = _receipt(conn, run_id)
    except _PSYCOPG_ERROR as exc:
        raise HTTPException(status_code=503, detail="database_operation_failed") from exc
    if receipt["integrity"] != "INTEGRITY_OK":
        raise HTTPException(status_code=409, detail=receipt)
    return receipt
