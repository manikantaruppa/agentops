from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, Field

from .common import RiskLevel


class PolicyRule(BaseModel):
    name: str
    action_type: str
    min_risk_level: RiskLevel = RiskLevel.medium
    required_role: Optional[str] = None
    tool_scope_prefix: Optional[str] = None


class PolicyConfig(BaseModel):
    version: str = "v1"
    rules: List[PolicyRule] = Field(default_factory=list)
    allow_tool_scopes: List[str] = Field(default_factory=list)
    deny_tool_scopes: List[str] = Field(default_factory=list)
    deny_users: List[str] = Field(default_factory=list)
    min_auto_approve_confidence: float = 0.8
