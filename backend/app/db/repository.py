from __future__ import annotations

from typing import Protocol

from ..schemas.run import RunState


class RunRepository(Protocol):
    def create(self, run: RunState) -> RunState:
        ...

    def get(self, run_id: str) -> RunState | None:
        ...

    def update(self, run: RunState) -> RunState:
        ...

    def list(
        self, *, status: str | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[list[RunState], int]:
        ...

    def list_snapshots(self, run_id: str) -> list[dict]:
        ...

    def list_audit_logs(self, run_id: str) -> list[dict]:
        ...

    def add_timeline_event(
        self, run_id: str, event_type: str, actor: str | None, payload: dict
    ) -> None:
        ...

    def list_timeline_events(self, run_id: str) -> list[dict]:
        ...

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
        ...
