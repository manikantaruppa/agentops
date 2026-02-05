from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List

from pydantic import BaseModel

from .repository import RunRepository
from ..schemas.messages import Message, ToolCall
from ..schemas.run import RunState


class SQLiteRunRepository(RunRepository):
    def __init__(self, db_path: str) -> None:
        self._lock = threading.Lock()
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def create(self, run: RunState) -> RunState:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO runs
                (run_id, status, current_node, created_at, updated_at, messages,
                 tool_calls, approvals, errors, data)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                self._row_from_run(run),
            )
        return run

    def get(self, run_id: str) -> RunState | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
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
            where_clause = "WHERE status = ?"
            params.append(status)
        count_query = f"SELECT COUNT(*) as total FROM runs {where_clause}"
        list_query = (
            "SELECT * FROM runs "
            f"{where_clause} "
            "ORDER BY updated_at DESC "
            "LIMIT ? OFFSET ?"
        )
        with self._lock:
            total_row = self._conn.execute(count_query, params).fetchone()
            total = int(total_row["total"]) if total_row else 0
            rows = self._conn.execute(
                list_query, params + [limit, offset]
            ).fetchall()
        return [self._run_from_row(row) for row in rows], total

    def list_snapshots(self, run_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, run_id, node, state, created_at
                FROM run_snapshots
                WHERE run_id = ?
                ORDER BY created_at ASC
                """,
                (run_id,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "run_id": row["run_id"],
                "node": row["node"],
                "state": json.loads(row["state"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def list_audit_logs(self, run_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, run_id, event_type, actor, detail, created_at
                FROM audit_logs
                WHERE run_id = ?
                ORDER BY created_at ASC
                """,
                (run_id,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "run_id": row["run_id"],
                "event_type": row["event_type"],
                "actor": row["actor"],
                "detail": json.loads(row["detail"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def add_timeline_event(
        self, run_id: str, event_type: str, actor: str | None, payload: Dict[str, Any]
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO timeline_events (run_id, event_type, actor, payload, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    event_type,
                    actor,
                    self._serialize_json(payload),
                    datetime.utcnow().isoformat(),
                ),
            )

    def list_timeline_events(self, run_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, run_id, event_type, actor, payload, created_at
                FROM timeline_events
                WHERE run_id = ?
                ORDER BY created_at ASC
                """,
                (run_id,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "run_id": row["run_id"],
                "event_type": row["event_type"],
                "actor": row["actor"],
                "payload": json.loads(row["payload"]),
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
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, run_id, event_type, actor, detail, created_at
                FROM audit_logs
                ORDER BY created_at DESC
                """
            ).fetchall()
        logs: list[dict] = []
        for row in rows:
            detail = json.loads(row["detail"])
            if run_id and row["run_id"] != run_id:
                continue
            if event_type and row["event_type"] != event_type:
                continue
            if actor and row["actor"] != actor:
                continue
            if tool and detail.get("tool") != tool:
                continue
            if status and detail.get("status") != status:
                continue
            logs.append(
                {
                    "id": row["id"],
                    "run_id": row["run_id"],
                    "event_type": row["event_type"],
                    "actor": row["actor"],
                    "detail": detail,
                    "created_at": row["created_at"],
                }
            )
        total = len(logs)
        return logs[offset : offset + limit], total

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    current_node TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    messages TEXT NOT NULL,
                    tool_calls TEXT NOT NULL,
                    approvals TEXT NOT NULL,
                    errors TEXT NOT NULL,
                    data TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS run_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    node TEXT NOT NULL,
                    state TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT,
                    detail TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS timeline_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _serialize_models(items: List[BaseModel]) -> str:
        return json.dumps([json.loads(item.json()) for item in items])

    @staticmethod
    def _serialize_json(value: Any) -> str:
        def _default(obj: Any) -> str:
            if isinstance(obj, Enum):
                return obj.value
            return str(obj)

        return json.dumps(value, default=_default)

    def _row_from_run(self, run: RunState) -> tuple:
        return (
            run.run_id,
            run.status.value,
            run.current_node,
            run.created_at.isoformat(),
            run.updated_at.isoformat(),
            self._serialize_models(run.messages),
            self._serialize_models(run.tool_calls),
            self._serialize_json(run.approvals),
            self._serialize_json(run.errors),
            self._serialize_json(run.data),
        )

    @staticmethod
    def _parse_datetime(raw: str) -> datetime:
        return datetime.fromisoformat(raw)

    def _run_from_row(self, row: sqlite3.Row) -> RunState:
        messages = [Message.parse_obj(item) for item in json.loads(row["messages"])]
        tool_calls = [ToolCall.parse_obj(item) for item in json.loads(row["tool_calls"])]
        return RunState(
            run_id=row["run_id"],
            status=row["status"],
            current_node=row["current_node"],
            created_at=self._parse_datetime(row["created_at"]),
            updated_at=self._parse_datetime(row["updated_at"]),
            messages=messages,
            tool_calls=tool_calls,
            approvals=json.loads(row["approvals"]),
            errors=json.loads(row["errors"]),
            data=json.loads(row["data"]),
        )

    def add_snapshot(self, run_id: str, node: str, state: Dict[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO run_snapshots (run_id, node, state, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (run_id, node, self._serialize_json(state), datetime.utcnow().isoformat()),
            )

    def add_audit(self, run_id: str, event_type: str, actor: str | None, detail: Dict[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO audit_logs (run_id, event_type, actor, detail, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    event_type,
                    actor,
                    self._serialize_json(detail),
                    datetime.utcnow().isoformat(),
                ),
            )
