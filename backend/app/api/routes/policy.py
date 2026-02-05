from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ...core.runtime import orchestrator
from ...schemas.policy import PolicyConfig


router = APIRouter(prefix="/policy", tags=["policy"])


@router.get("", response_model=PolicyConfig)
def get_policy() -> PolicyConfig:
    return orchestrator.policy.policy


@router.put("", response_model=PolicyConfig)
def update_policy(payload: PolicyConfig) -> PolicyConfig:
    try:
        orchestrator.policy.update_policy(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return orchestrator.policy.policy
