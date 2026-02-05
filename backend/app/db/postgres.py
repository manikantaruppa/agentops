from __future__ import annotations

import json
import threading
from datetime import datetime
from typing import Any, Dict, List

import psycopg2
from psycopg2.extras import Json, RealDictCursor

from .repository import RunRepository
from ..schemas.messages import Message, ToolCall
from ..schemas.run import RunState


class PostgresRunRepository(RunRepository):
    def __init__(self, dsn: str) -> None:
        self._lock = threading.Lock()
        self._dsn = dsn
        self._conn = psycopg2.connect(dsn)
        self._conn.autocommit = True
        self._init_schema()

    def create(self, run: RunState) -> RunState:
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO runs
                (run_id, status, current_node, created_at, updated_at, messages,
                 tool_calls, approvals, errors, data)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    current_node = EXCLUDED.current_node,
                    created_at = EXCLUDED.created_at,
                    updated_at = EXCLUDED.updated_at,
                    messages = EXCLUDED.messages,
                    tool_calls = EXCLUDED.tool_calls,
                    approvals = EXCLUDED.approvals,
                    errors = EXCLUDED.errors,
                    data = EXCLUDED.data
                """,
                self._row_from_run(run),
            )
        return run

    def get(self, run_id: str) -> RunState | None:
        with self._lock, self._conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM runs WHERE run_id = %s", (run_id,))
            row = cur.fetchone()
        if not row:
            return None
        return self._run_from_row(row)

    def update(self, run: RunState) -> RunState:
        return self.create(run)

    def list(
        self, *, status: str | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[list[RunState], int]:
        where_clause = ""
        params: list[Any] = []
        if status:
            where_clause = "WHERE status = %s"
            params.append(status)
        with self._lock, self._conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"SELECT COUNT(*) as total FROM runs {where_clause}", params)
            total_row = cur.fetchone()
            total = int(total_row["total"]) if total_row else 0
            cur.execute(
                f"""
                SELECT * FROM runs
                {where_clause}
                ORDER BY updated_at DESC
                LIMIT %s OFFSET %s
                """,
                params + [limit, offset],
            )
            rows = cur.fetchall()
        return [self._run_from_row(row) for row in rows], total

    def list_snapshots(self, run_id: str) -> list[dict]:
        with self._lock, self._conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, run_id, node, state, created_at
                FROM run_snapshots
                WHERE run_id = %s
                ORDER BY created_at ASC
                """,
                (run_id,),
            )
            rows = cur.fetchall()
        return [
            {
                "id": row["id"],
                "run_id": row["run_id"],
                "node": row["node"],
                "state": row["state"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def list_audit_logs(self, run_id: str) -> list[dict]:
        with self._lock, self._conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, run_id, event_type, actor, detail, created_at
                FROM audit_logs
                WHERE run_id = %s
                ORDER BY created_at ASC
                """,
                (run_id,),
            )
            rows = cur.fetchall()
        return [
            {
                "id": row["id"],
                "run_id": row["run_id"],
                "event_type": row["event_type"],
                "actor": row["actor"],
                "detail": row["detail"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def list_audit_logs_all(
        self,
        *,
        run_id: str | None = None,
        event_type: str | None = None,
        actor: str | None = None,
        tool: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        clauses = []
        params: list[Any] = []
        if run_id:
            clauses.append("run_id = %s")
            params.append(run_id)
        if event_type:
            clauses.append("event_type = %s")
            params.append(event_type)
        if actor:
            clauses.append("actor = %s")
            params.append(actor)
        if tool:
            clauses.append("detail->>'tool' = %s")
            params.append(tool)
        if status:
            clauses.append("detail->>'status' = %s")
            params.append(status)
        where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"SELECT COUNT(*) as total FROM audit_logs {where_clause}",
                params,
            )
            total_row = cur.fetchone()
            total = int(total_row["total"]) if total_row else 0
            cur.execute(
                f"""
                SELECT id, run_id, event_type, actor, detail, created_at
                FROM audit_logs
                {where_clause}
                ORDER BY created_at DESC
                LIMIT %s OFFSET %s
                """,
                params + [limit, offset],
            )
            rows = cur.fetchall()
        return (
            [
                {
                    "id": row["id"],
                    "run_id": row["run_id"],
                    "event_type": row["event_type"],
                    "actor": row["actor"],
                    "detail": row["detail"],
                    "created_at": row["created_at"],
                }
                for row in rows
            ],
            total,
        )

    def add_snapshot(self, run_id: str, node: str, state: Dict[str, Any]) -> None:
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO run_snapshots (run_id, node, state, created_at)
                VALUES (%s, %s, %s, %s)
                """,
                (run_id, node, Json(state, dumps=self._json_dumps), datetime.utcnow()),
            )

    def add_audit(self, run_id: str, event_type: str, actor: str | None, detail: Dict[str, Any]) -> None:
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO audit_logs (run_id, event_type, actor, detail, created_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (run_id, event_type, actor, Json(detail, dumps=self._json_dumps), datetime.utcnow()),
            )

    def add_timeline_event(
        self, run_id: str, event_type: str, actor: str | None, payload: Dict[str, Any]
    ) -> None:
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO timeline_events (run_id, event_type, actor, payload, created_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (run_id, event_type, actor, Json(payload, dumps=self._json_dumps), datetime.utcnow()),
            )

    def list_timeline_events(self, run_id: str) -> list[dict]:
        with self._lock, self._conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, run_id, event_type, actor, payload, created_at
                FROM timeline_events
                WHERE run_id = %s
                ORDER BY created_at ASC
                """,
                (run_id,),
            )
            rows = cur.fetchall()
        return [
            {
                "id": row["id"],
                "run_id": row["run_id"],
                "event_type": row["event_type"],
                "actor": row["actor"],
                "payload": row["payload"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def _init_schema(self) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    current_node TEXT,
                    created_at TIMESTAMPTZ NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL,
                    messages JSONB NOT NULL,
                    tool_calls JSONB NOT NULL,
                    approvals JSONB NOT NULL,
                    errors JSONB NOT NULL,
                    data JSONB NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS run_snapshots (
                    id SERIAL PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    node TEXT NOT NULL,
                    state JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id SERIAL PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT,
                    detail JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS timeline_events (
                    id SERIAL PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT,
                    payload JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL
                )
                """
            )

    @staticmethod
    def _serialize_models(items: List[Any]) -> list[dict]:
        return [json.loads(item.model_dump_json()) for item in items]

    @staticmethod
    def _json_default(value: Any) -> str:
        if isinstance(value, datetime):
            return value.isoformat()
        return str(value)

    @classmethod
    def _json_dumps(cls, value: Any) -> str:
        return json.dumps(value, default=cls._json_default)

    def _row_from_run(self, run: RunState) -> tuple:
        return (
            run.run_id,
            run.status.value,
            run.current_node,
            run.created_at,
            run.updated_at,
            Json(self._serialize_models(run.messages), dumps=self._json_dumps),
            Json(self._serialize_models(run.tool_calls), dumps=self._json_dumps),
            Json(run.approvals, dumps=self._json_dumps),
            Json(run.errors, dumps=self._json_dumps),
            Json(run.data, dumps=self._json_dumps),
        )

    @staticmethod
    def _run_from_row(row: Dict[str, Any]) -> RunState:
        messages = [Message.model_validate(item) for item in row["messages"]]
        tool_calls = [ToolCall.model_validate(item) for item in row["tool_calls"]]
        return RunState(
            run_id=row["run_id"],
            status=row["status"],
            current_node=row.get("current_node"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            messages=messages,
            tool_calls=tool_calls,
            approvals=row["approvals"],
            errors=row["errors"],
            data=row["data"],
        )
