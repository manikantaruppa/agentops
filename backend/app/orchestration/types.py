from __future__ import annotations

from typing import Any, Dict, Optional, TypedDict

from ..schemas.common import RiskLevel


class OrchestrationState(TypedDict, total=False):
    run_id: str
    user_id: str
    input_text: str
    slack_channel: str
    slack_ts: str
    thread_ts: str
    thread_messages: list[Dict[str, Any]]
    thread_summary: str
    assignee_id: str
    notify_channel: str
    assignee_auto_update: bool
    intent: str
    tool_scope: str
    risk_level: RiskLevel
    plan: Dict[str, Any]
    issue_key: str
    status_update: str
    approval_required: bool
    execution_result: Dict[str, Any]
    execution_error: str
    retry_count: int
    safe_text: str
    pii_detected: bool
    pii_types: list[str]
    error: str
    decision: str
    notification: str
