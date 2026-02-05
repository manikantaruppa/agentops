from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field

from .common import RiskLevel


class Message(BaseModel):
    run_id: str
    from_agent: str
    to_agent: str
    intent: str
    confidence: float = Field(ge=0.0, le=1.0)
    policy_version: str
    risk_level: RiskLevel
    user_id: str
    tool_scope: str
    payload: Dict[str, Any]
    cost_estimate: float = Field(ge=0.0)
    timestamp: datetime


class ToolCall(BaseModel):
    run_id: str
    tool_name: str
    input: Dict[str, Any]
    output: Optional[Dict[str, Any]] = None
    status: str
    cost_actual: Optional[float] = None
    timestamp: datetime
