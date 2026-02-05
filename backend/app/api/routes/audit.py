from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Query

from ...core.runtime import run_repository
from ...schemas.run import AuditListResponse


router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", response_model=AuditListResponse)
def list_audit_logs(
    run_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    actor: str | None = Query(default=None),
    tool: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AuditListResponse:
    logs, total = run_repository.list_audit_logs_all(
        run_id=run_id,
        event_type=event_type,
        actor=actor,
        tool=tool,
        status=status,
        limit=limit,
        offset=offset,
    )
    return AuditListResponse(logs=logs, total=total, limit=limit, offset=offset)
