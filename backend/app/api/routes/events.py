from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import AsyncGenerator

from fastapi import APIRouter, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

from ...core.runtime import orchestrator, run_repository


router = APIRouter(prefix="/events", tags=["events"])


def _build_payload(
    *,
    limit: int,
    offset: int,
    audit_limit: int,
    audit_offset: int,
    audit_run_id: str | None,
    audit_event_type: str | None,
    audit_actor: str | None,
    audit_tool: str | None,
    audit_status: str | None,
) -> dict:
    runs, total = run_repository.list(status=None, limit=limit, offset=offset)
    latest_run = runs[0] if runs else None
    snapshots = (
        run_repository.list_snapshots(latest_run.run_id) if latest_run else []
    )
    timeline = (
        run_repository.list_timeline_events(latest_run.run_id) if latest_run else []
    )
    audit_logs, audit_total = run_repository.list_audit_logs_all(
        run_id=audit_run_id,
        event_type=audit_event_type,
        actor=audit_actor,
        tool=audit_tool,
        status=audit_status,
        limit=audit_limit,
        offset=audit_offset,
    )
    payload = {
        "type": "snapshot",
        "runs": runs,
        "total": total,
        "limit": limit,
        "offset": offset,
        "snapshots": {
            "run_id": latest_run.run_id if latest_run else "",
            "snapshots": snapshots,
        }
        if latest_run
        else None,
        "timeline": {
            "run_id": latest_run.run_id if latest_run else "",
            "events": timeline,
        }
        if latest_run
        else None,
        "audit": {
            "logs": audit_logs,
            "total": audit_total,
            "limit": audit_limit,
            "offset": audit_offset,
        },
        "policy": orchestrator.policy.policy,
        "server_time": datetime.utcnow().isoformat() + "Z",
    }
    return jsonable_encoder(payload)


async def _event_stream(
    *,
    interval_seconds: float,
    limit: int,
    offset: int,
    audit_limit: int,
    audit_offset: int,
    audit_run_id: str | None,
    audit_event_type: str | None,
    audit_actor: str | None,
    audit_tool: str | None,
    audit_status: str | None,
) -> AsyncGenerator[str, None]:
    while True:
        payload = _build_payload(
            limit=limit,
            offset=offset,
            audit_limit=audit_limit,
            audit_offset=audit_offset,
            audit_run_id=audit_run_id,
            audit_event_type=audit_event_type,
            audit_actor=audit_actor,
            audit_tool=audit_tool,
            audit_status=audit_status,
        )
        data = f"data: {json.dumps(payload)}\n\n"
        yield data
        await asyncio.sleep(interval_seconds)


@router.get("/stream")
async def stream_events(
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    audit_limit: int = Query(default=50, ge=1, le=200),
    audit_offset: int = Query(default=0, ge=0),
    audit_run_id: str | None = Query(default=None),
    audit_event_type: str | None = Query(default=None),
    audit_actor: str | None = Query(default=None),
    audit_tool: str | None = Query(default=None),
    audit_status: str | None = Query(default=None),
    interval_seconds: float = Query(default=2.5, ge=0.5, le=30.0),
) -> StreamingResponse:
    return StreamingResponse(
        _event_stream(
            interval_seconds=interval_seconds,
            limit=limit,
            offset=offset,
            audit_limit=audit_limit,
            audit_offset=audit_offset,
            audit_run_id=audit_run_id,
            audit_event_type=audit_event_type,
            audit_actor=audit_actor,
            audit_tool=audit_tool,
            audit_status=audit_status,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
