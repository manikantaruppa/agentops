from __future__ import annotations

from ..schemas.common import RiskLevel
from ..schemas.messages import Message
from ..schemas.policy import PolicyConfig, PolicyRule


class PolicyEngine:
    def __init__(self, policy: PolicyConfig) -> None:
        self.policy = policy

    def update_policy(self, policy: PolicyConfig) -> None:
        self.policy = policy

    def is_allowed(self, message: Message) -> bool:
        user_id = (message.user_id or "").lower()
        if user_id and user_id in {u.lower() for u in self.policy.deny_users}:
            return False
        tool_scope = message.tool_scope or ""
        if tool_scope and tool_scope in self.policy.deny_tool_scopes:
            return False
        if self.policy.allow_tool_scopes:
            return tool_scope in self.policy.allow_tool_scopes
        return True

    def requires_approval(self, message: Message) -> bool:
        if message.confidence < self.policy.min_auto_approve_confidence:
            return True
        for rule in self.policy.rules:
            if not self._matches_rule(message, rule):
                continue
            return True
        if message.tool_scope.startswith("jira:write") or message.tool_scope.startswith("jira:update"):
            return True
        if message.risk_level in (RiskLevel.medium, RiskLevel.high):
            return True
        return False

    def allows_approval(self, role: str, tool_scope: str, risk_level: RiskLevel) -> bool:
        normalized = (role or "").lower()
        if normalized not in {"admin", "manager", "viewer"}:
            normalized = "viewer"
        if (tool_scope.startswith("jira:write") or tool_scope.startswith("jira:update")) and normalized == "viewer":
            return False
        if risk_level == RiskLevel.high and normalized != "admin":
            return False
        return normalized in {"admin", "manager"}

    @staticmethod
    def _matches_rule(message: Message, rule: PolicyRule) -> bool:
        if rule.tool_scope_prefix and not message.tool_scope.startswith(rule.tool_scope_prefix):
            return False
        if rule.min_risk_level and message.risk_level not in (
            rule.min_risk_level,
            RiskLevel.high,
        ):
            return False
        if rule.action_type and rule.action_type != message.intent:
            return False
        return True
