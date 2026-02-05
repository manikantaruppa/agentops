from __future__ import annotations

import threading
from typing import Dict

from .repository import RunRepository
from ..schemas.run import RunState


class InMemoryRunRepository(RunRepository):
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: Dict[str, RunState] = {}

    def create(self, run: RunState) -> RunState:
        with self._lock:
            self._runs[run.run_id] = run
            return run

    def get(self, run_id: str) -> RunState | None:
        with self._lock:
            return self._runs.get(run_id)

    def update(self, run: RunState) -> RunState:
        with self._lock:
            self._runs[run.run_id] = run
            return run

    def list(
        self, *, status: str | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[list[RunState], int]:
        with self._lock:
            runs = list(self._runs.values())
        if status:
            runs = [run for run in runs if run.status == status]
        runs.sort(key=lambda run: run.updated_at, reverse=True)
        total = len(runs)
        return runs[offset : offset + limit], total

    def list_snapshots(self, run_id: str) -> list[dict]:
        return []

    def list_audit_logs(self, run_id: str) -> list[dict]:
        return []

    def add_timeline_event(
        self, run_id: str, event_type: str, actor: str | None, payload: dict
    ) -> None:
        return None

    def list_timeline_events(self, run_id: str) -> list[dict]:
        return []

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
        return [], 0
