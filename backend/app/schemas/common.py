from __future__ import annotations

from datetime import datetime
from enum import Enum


class RunStatus(str, Enum):
    pending = "pending"
    running = "running"
    awaiting_approval = "awaiting_approval"
    completed = "completed"
    failed = "failed"
    rejected = "rejected"


class RiskLevel(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"


class ApprovalDecision(str, Enum):
    approve = "approve"
    reject = "reject"


def utc_now() -> datetime:
    return datetime.utcnow()
