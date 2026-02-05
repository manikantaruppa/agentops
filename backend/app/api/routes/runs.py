from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ...core.runtime import orchestrator, run_repository
from ...schemas.common import RiskLevel, RunStatus, utc_now
from ...core.redis_client import get_redis_client, redis_get_json, redis_set_json
from ...schemas.run import (
    ApprovalRequest,
    RunAuditResponse,
    RunCreateRequest,
    RunListResponse,
    RunResponse,
    RunSnapshotsResponse,
    TimelineResponse,
)


router = APIRouter(prefix="/runs", tags=["runs"])


@router.post("", response_model=RunResponse)
def create_run(payload: RunCreateRequest) -> RunResponse:
    run = orchestrator.start(
        user_id=payload.user_id,
        text=payload.text,
        source=payload.source,
        metadata=payload.metadata,
    )
    return RunResponse(run=run)


@router.get("", response_model=RunListResponse)
def list_runs(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> RunListResponse:
    cache_key = f"runs:list:{status or 'all'}:{limit}:{offset}"
    client = get_redis_client()
    if client:
        cached = redis_get_json(client, cache_key)
        if cached:
            return RunListResponse(**cached)
    runs, total = run_repository.list(status=status, limit=limit, offset=offset)
    response = RunListResponse(runs=runs, total=total, limit=limit, offset=offset)
    if client:
        redis_set_json(client, cache_key, response.model_dump(), ttl_seconds=5)
    return response


@router.get("/{run_id}", response_model=RunResponse)
def get_run(run_id: str) -> RunResponse:
    run = run_repository.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    return RunResponse(run=run)


@router.get("/{run_id}/snapshots", response_model=RunSnapshotsResponse)
def get_run_snapshots(run_id: str) -> RunSnapshotsResponse:
    run = run_repository.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    snapshots = run_repository.list_snapshots(run_id)
    return RunSnapshotsResponse(run_id=run_id, snapshots=snapshots)


@router.get("/{run_id}/audit", response_model=RunAuditResponse)
def get_run_audit(run_id: str) -> RunAuditResponse:
    run = run_repository.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    logs = run_repository.list_audit_logs(run_id)
    return RunAuditResponse(run_id=run_id, logs=logs)


@router.get("/{run_id}/timeline", response_model=TimelineResponse)
def get_run_timeline(run_id: str) -> TimelineResponse:
    run = run_repository.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    events = run_repository.list_timeline_events(run_id)
    return TimelineResponse(run_id=run_id, events=events)


@router.post("/{run_id}/decision", response_model=RunResponse)
def decide_run(run_id: str, payload: ApprovalRequest) -> RunResponse:
    if payload.decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be approve or reject")
    run = run_repository.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    orchestration_state = run.data.get("orchestration_state", {})
    tool_scope = orchestration_state.get("tool_scope", "")
    raw_risk = orchestration_state.get("risk_level", RiskLevel.low)
    if isinstance(raw_risk, RiskLevel):
        risk_level = raw_risk
    else:
        raw_str = str(raw_risk).replace("RiskLevel.", "")
        try:
            risk_level = RiskLevel(raw_str)
        except ValueError:
            risk_level = RiskLevel.low
    role = (payload.actor_role or "viewer").lower()
    if not orchestrator.policy.allows_approval(role, tool_scope, risk_level):
        raise HTTPException(status_code=403, detail="not authorized to approve this request")
    try:
        run = orchestrator.resume(
            run_id=run_id,
            decision=payload.decision,
            actor_id=payload.actor_id,
            reason=payload.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return RunResponse(run=run)


@router.post("/cleanup/approvals")
def cleanup_approvals(limit: int = Query(default=200, ge=1, le=1000)) -> dict:
    cleaned = 0
    while True:
        runs, _ = run_repository.list(
            status=RunStatus.awaiting_approval.value, limit=limit, offset=0
        )
        if not runs:
            break
        for run in runs:
            run.status = RunStatus.rejected
            run.updated_at = utc_now()
            run.approvals.append(
                {
                    "decision": "reject",
                    "actor_id": "system:cleanup",
                    "reason": "bulk cleanup",
                    "timestamp": utc_now(),
                }
            )
            run_repository.update(run)
            add_audit = getattr(run_repository, "add_audit", None)
            if callable(add_audit):
                add_audit(
                    run.run_id,
                    "approval_cleanup",
                    "system:cleanup",
                    {"decision": "reject"},
                )
            cleaned += 1
        if len(runs) < limit:
            break
    return {"status": "ok", "rejected": cleaned}
