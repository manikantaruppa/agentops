from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from .common import RunStatus
from .messages import Message, ToolCall


class RunCreateRequest(BaseModel):
    source: str = Field(description="slack or web")
    user_id: str
    text: str
    metadata: Optional[Dict[str, Any]] = None


class ApprovalRequest(BaseModel):
    decision: str = Field(description="approve or reject")
    actor_id: str
    actor_role: Optional[str] = Field(default=None, description="viewer, manager, or admin")
    reason: Optional[str] = None


class RunState(BaseModel):
    run_id: str
    status: RunStatus
    current_node: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    messages: List[Message] = Field(default_factory=list)
    tool_calls: List[ToolCall] = Field(default_factory=list)
    approvals: List[Dict[str, Any]] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    data: Dict[str, Any] = Field(default_factory=dict)


class RunResponse(BaseModel):
    run: RunState


class RunListResponse(BaseModel):
    runs: List[RunState]
    total: int
    limit: int
    offset: int


class RunSnapshot(BaseModel):
    id: int
    run_id: str
    node: str
    state: Dict[str, Any]
    created_at: datetime


class AuditLog(BaseModel):
    id: int
    run_id: str
    event_type: str
    actor: Optional[str] = None
    detail: Dict[str, Any]
    created_at: datetime


class RunSnapshotsResponse(BaseModel):
    run_id: str
    snapshots: List[RunSnapshot]


class RunAuditResponse(BaseModel):
    run_id: str
    logs: List[AuditLog]


class AuditListResponse(BaseModel):
    logs: List[AuditLog]
    total: int
    limit: int
    offset: int


class TimelineEvent(BaseModel):
    id: int
    run_id: str
    event_type: str
    actor: Optional[str] = None
    payload: Dict[str, Any]
    created_at: datetime


class TimelineResponse(BaseModel):
    run_id: str
    events: List[TimelineEvent]
