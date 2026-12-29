"""HTTP API contract tests for RestoreProof Workload API.

Runs against a live Docker Compose PostgreSQL 17 API when `RESTOREPROOF_API_URL` is set,
or executes the exact same FastAPI routes in-process via `fastapi.testclient.TestClient`
backed by an in-memory transactional store when `RESTOREPROOF_API_URL` is unset (zero skips).
"""
from __future__ import annotations

import json
import os
import unittest
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.main as api_module


def _http_call(url: str, payload: dict | None = None) -> tuple[int, dict]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class _FakeCursor:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _InMemoryPgConn:
    """Minimal transactional in-memory adapter exercising real app/main.py SQL routes."""

    def __init__(self, store: dict[str, Any]) -> None:
        self.store = store

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
        norm = " ".join(sql.split()).upper()
        if norm == "SELECT 1":
            return _FakeCursor([{"?column?": 1}])
        if norm.startswith("INSERT INTO RESTOREPROOF.RUN_METADATA"):
            rid, seed = str(params[0]), params[1]
            self.store["runs"].setdefault(rid, seed)
            return _FakeCursor([])
        if "FROM RESTOREPROOF.RUN_METADATA" in norm:
            rid = str(params[0])
            if rid not in self.store["runs"]:
                return _FakeCursor([])
            return _FakeCursor([{"run_id": rid, "seed": self.store["runs"][rid]}])
        if "FROM RESTOREPROOF.APPEND_BATCHES" in norm:
            rid, bid = str(params[0]), str(params[1])
            b = self.store["batches"].get((rid, bid))
            return _FakeCursor([b] if b else [])
        if "COALESCE(MAX(SEQUENCE), 0)" in norm:
            rid = str(params[0])
            rows = self.store["writes"].get(rid, [])
            max_seq = max((r["sequence"] for r in rows), default=0)
            return _FakeCursor([{"last_sequence": max_seq}])
        if norm.startswith("INSERT INTO RESTOREPROOF.APPEND_BATCHES"):
            rid, bid, first_s, last_s, count = str(params[0]), str(params[1]), params[2], params[3], params[4]
            self.store["batches"][(rid, bid)] = {
                "first_sequence": first_s,
                "last_sequence": last_s,
                "item_count": count,
            }
            return _FakeCursor([])
        if "FROM RESTOREPROOF.COMMITTED_WRITES" in norm:
            rid = str(params[0])
            rows = sorted(self.store["writes"].get(rid, []), key=lambda r: r["sequence"])
            return _FakeCursor(rows)
        raise AssertionError(f"Unhandled SQL in in-memory contract adapter: {sql}")

    def cursor(self) -> _InMemoryPgConn:
        """Match psycopg.Connection.cursor() for bulk inserts."""
        return self

    def executemany(self, _sql: str, seq_of_params: list[tuple[Any, ...]]) -> None:
        now = datetime.now(timezone.utc)
        for row in seq_of_params:
            rid, seq, _bid, _idem, payload_obj, digest = row
            payload = payload_obj.obj if hasattr(payload_obj, "obj") else payload_obj
            self.store["writes"].setdefault(str(rid), []).append(
                {
                    "sequence": int(seq),
                    "payload": payload,
                    "payload_sha256": digest,
                    "committed_at": now,
                }
            )


class ApiIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.live_url = os.getenv("RESTOREPROOF_API_URL", "").rstrip("/")
        self._store: dict[str, Any] = {"runs": {}, "batches": {}, "writes": {}}
        self._patcher = None
        self._client: TestClient | None = None
        if not self.live_url:
            @contextmanager
            def _fake_db():
                yield _InMemoryPgConn(self._store)

            self._patcher = patch.object(api_module, "db_connection", _fake_db)
            self._patcher.start()
            self._client = TestClient(api_module.app)

    def tearDown(self) -> None:
        if self._patcher is not None:
            self._patcher.stop()

    def _call(self, path: str, payload: dict | None = None) -> tuple[int, dict]:
        if self.live_url:
            return _http_call(f"{self.live_url}{path}", payload)
        assert self._client is not None
        resp = self._client.post(path, json=payload) if payload is not None else self._client.get(path)
        return resp.status_code, resp.json()

    def test_health_and_liveness_endpoints(self) -> None:
        live_status, live_body = self._call("/live")
        self.assertEqual(live_status, 200)
        self.assertEqual(live_body["status"], "alive")

        status, result = self._call("/health")
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "ok")

    def test_append_is_idempotent_for_same_batch_id_and_verify_passes(self) -> None:
        run_id = str(uuid.uuid4())
        batch_id = str(uuid.uuid4())
        body = {"batch_id": batch_id, "count": 7, "seed": "integration-seed"}
        status1, result1 = self._call(f"/v1/runs/{run_id}/append", body)
        status2, result2 = self._call(f"/v1/runs/{run_id}/append", body)
        self.assertEqual(status1, 200)
        self.assertEqual(status2, 200)
        self.assertEqual(result1["highest_contiguous_sequence"], 7)
        self.assertEqual(result2["highest_contiguous_sequence"], 7)
        self.assertEqual(result2["integrity"], "INTEGRITY_OK")

        v_status, v_body = self._call(f"/v1/runs/{run_id}/verify")
        self.assertEqual(v_status, 200)
        self.assertEqual(v_body["integrity"], "INTEGRITY_OK")
        self.assertEqual(v_body["chain_sha256"], result2["chain_sha256"])

    def test_reusing_batch_id_with_different_count_is_rejected(self) -> None:
        run_id = str(uuid.uuid4())
        batch_id = str(uuid.uuid4())
        first = {"batch_id": batch_id, "count": 3, "seed": "integration-seed"}
        changed = {"batch_id": batch_id, "count": 4, "seed": "integration-seed"}
        self.assertEqual(self._call(f"/v1/runs/{run_id}/append", first)[0], 200)
        status, result = self._call(f"/v1/runs/{run_id}/append", changed)
        self.assertEqual(status, 409)
        self.assertIn("batch_id_reused_with_different_count", str(result))


if __name__ == "__main__":
    unittest.main()
