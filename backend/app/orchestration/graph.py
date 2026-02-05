from __future__ import annotations

import uuid
import re
import logging
from datetime import datetime
from typing import Any, Dict, Optional

from langgraph.graph import StateGraph, END
from langgraph.graph.state import START

from ..db.repository import RunRepository
from ..mcp.client import MCPClient
from ..schemas.common import RunStatus, RiskLevel, utc_now
from ..schemas.messages import Message, ToolCall
from ..schemas.policy import PolicyConfig
from ..schemas.run import RunState
from ..safety.pii import detect_pii, redact_pii
from ..core.config import settings
from ..core.redis_client import get_redis_client, redis_set_json
from ..llm.gemini import analyze_thread
from .agents import AgentRegistry
from .policy import PolicyEngine
from .types import OrchestrationState


logger = logging.getLogger(__name__)


class Orchestrator:
    def __init__(self, repo: RunRepository, policy: Optional[PolicyConfig] = None) -> None:
        self.repo = repo
        self.policy = PolicyEngine(policy or PolicyConfig())
        self.mcp = MCPClient()
        self.registry = AgentRegistry()
        self.graph = self._build_graph()

    def start(
        self, user_id: str, text: str, source: str, metadata: Optional[Dict[str, Any]] = None
    ) -> RunState:
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        run = RunState(
            run_id=run_id,
            status=RunStatus.pending,
            current_node=None,
            created_at=utc_now(),
            updated_at=utc_now(),
            data={"source": source, "metadata": metadata or {}},
        )
        self.repo.create(run)
        self._append_audit(
            run_id,
            "run_created",
            actor=user_id,
            detail={"source": source, "metadata": metadata or {}},
        )
        self._append_timeline(
            run_id,
            "run_created",
            actor=user_id,
            payload={"source": source, "input_text": text, "metadata": metadata or {}},
        )
        state: OrchestrationState = {
            "run_id": run_id,
            "user_id": user_id,
            "input_text": text,
        }
        if metadata:
            if "slack_channel" in metadata:
                state["slack_channel"] = metadata["slack_channel"]
            if "slack_ts" in metadata:
                state["slack_ts"] = metadata["slack_ts"]
            if "thread_ts" in metadata:
                state["thread_ts"] = metadata["thread_ts"]
            if "thread_messages" in metadata:
                state["thread_messages"] = metadata["thread_messages"]
            if "issue_key" in metadata:
                state["issue_key"] = metadata["issue_key"]
            if "assignee_id" in metadata:
                state["assignee_id"] = metadata["assignee_id"]
            if "assignee_auto_update" in metadata:
                state["assignee_auto_update"] = bool(metadata["assignee_auto_update"])
            if "intent" in metadata:
                state["intent"] = metadata["intent"]
            if "comment_text" in metadata:
                state["comment_text"] = metadata["comment_text"]
        output = self.graph.invoke(state)
        self._store_state(run_id, output)
        return self.repo.get(run_id) or run

    def resume(self, run_id: str, decision: str, actor_id: str, reason: Optional[str]) -> RunState:
        run = self.repo.get(run_id)
        if not run:
            raise ValueError("run not found")
        run.approvals.append(
            {"decision": decision, "actor_id": actor_id, "reason": reason, "timestamp": utc_now()}
        )
        run.updated_at = utc_now()
        self.repo.update(run)
        self._append_audit(
            run_id,
            "approval_decision",
            actor=actor_id,
            detail={"decision": decision, "reason": reason},
        )
        self._append_timeline(
            run_id,
            "approval_decision",
            actor=actor_id,
            payload={"decision": decision, "reason": reason},
        )
        state = run.data.get("orchestration_state", {"run_id": run_id})
        state["decision"] = decision
        output = self.graph.invoke(state)
        self._store_state(run_id, output)
        return self.repo.get(run_id) or run

    def _store_state(self, run_id: str, state: OrchestrationState) -> None:
        run = self.repo.get(run_id)
        if not run:
            return
        run.data["orchestration_state"] = state
        run.updated_at = utc_now()
        self.repo.update(run)

    def _snapshot_state(self, state: OrchestrationState, node: str) -> None:
        if hasattr(self.repo, "add_snapshot"):
            self.repo.add_snapshot(state["run_id"], node, state)

    def _append_audit(self, run_id: str, event_type: str, actor: str | None, detail: Dict[str, Any]) -> None:
        if hasattr(self.repo, "add_audit"):
            self.repo.add_audit(run_id, event_type, actor, detail)

    def _append_timeline(
        self, run_id: str, event_type: str, actor: str | None, payload: Dict[str, Any]
    ) -> None:
        if hasattr(self.repo, "add_timeline_event"):
            self.repo.add_timeline_event(run_id, event_type, actor, payload)

    def _register_agent(self, name: str, handler: Any) -> None:
        self.registry.register(name, handler)

    def _coerce_risk_level(self, value: Any) -> RiskLevel:
        if isinstance(value, RiskLevel):
            return value
        try:
            return RiskLevel(str(value))
        except Exception:
            return RiskLevel.medium

    def _call_agent(self, name: str, state: OrchestrationState) -> OrchestrationState:
        handler = self.registry.get(name)
        if not handler:
            return state
        plan = state.get("plan") or {}
        intent = state.get("intent") or "unknown"
        tool_scope = state.get("tool_scope") or "unknown"
        message = Message(
            run_id=state["run_id"],
            from_agent=state.get("last_agent", "Orchestrator"),
            to_agent=name,
            intent=intent,
            confidence=float(plan.get("confidence", 0.5)),
            policy_version=self.policy.policy.version,
            risk_level=self._coerce_risk_level(state.get("risk_level", RiskLevel.medium)),
            user_id=state.get("user_id", "unknown"),
            tool_scope=tool_scope,
            payload=plan or {"input_text": state.get("input_text", "")},
            cost_estimate=0.0,
            timestamp=utc_now(),
        )
        self._append_message(state["run_id"], message)
        state["_agent_message"] = message.model_dump()
        state = handler(state)
        state["last_agent"] = name
        return state

    @staticmethod
    def _stringify_error(error: Any) -> str:
        if error is None:
            return "unknown_error"
        if isinstance(error, list):
            return ", ".join(str(item) for item in error if item) or "unknown_error"
        if isinstance(error, dict):
            if error.get("errorMessage"):
                return str(error["errorMessage"])
            if error.get("errorMessages"):
                return ", ".join(str(item) for item in error["errorMessages"] if item) or "unknown_error"
            if error.get("message"):
                return str(error["message"])
            return str(error)
        return str(error)

    @classmethod
    def _format_execution_error(
        cls, tool_scope: str, error: Any, result: Dict[str, Any]
    ) -> str:
        error_text = cls._stringify_error(error or result.get("error"))
        if error_text == "jira_transition_not_found":
            transitions = (result.get("error_detail") or {}).get("transitions") or []
            if transitions:
                return f"Jira transition not found. Available: {', '.join(transitions)}"
            return "Jira transition not found. Check available transitions in Jira."
        if error_text == "jira_transition_lookup_failed":
            raw = (result.get("error_detail") or {}).get("raw")
            if raw:
                return f"Jira transition lookup failed. Raw: {raw}"
            return "Jira transition lookup failed. Check Jira MCP connectivity."
        if error_text == "mcp_primary_tool_error":
            detail = (result.get("error_detail") or {}).get("detail")
            if detail:
                return f"MCP tool error. Detail: {detail}"
            return "MCP tool error. Check MCP server logs."
        if error_text.startswith("mcp_primary_"):
            return "MCP primary failed. Check MCP server config/logs."
        if tool_scope.startswith("jira:") and "site temporarily unavailable" in error_text.lower():
            return "Jira site unavailable. Check JIRA_BASE_URL and Jira site status."
        return error_text

    def _execute_tool(self, state: OrchestrationState) -> OrchestrationState:
        tool_scope = state.get("tool_scope", "noop")
        if tool_scope == "jira:update":
            payload = {
                "issue_key": state.get("issue_key") or state.get("plan", {}).get("issue_key"),
                "status": state.get("status_update") or state.get("plan", {}).get("status"),
                "comment": state.get("safe_text") or state.get("input_text", ""),
            }
        elif tool_scope == "jira:comment":
            payload = {
                "issue_key": state.get("issue_key") or state.get("plan", {}).get("issue_key"),
                "comment": state.get("comment_text") or state.get("plan", {}).get("comment") or state.get("input_text", ""),
            }
        elif tool_scope == "jira:read":
            payload = {"key": state.get("issue_key") or state.get("plan", {}).get("issue_key")}
        else:
            plan = state.get("plan", {})
            description = plan.get("description") or plan.get("summary") or ""
            acceptance = plan.get("acceptance_criteria") or []
            details = description
            if acceptance:
                details = f"{description}\n\nAcceptance Criteria:\n- " + "\n- ".join(
                    str(item) for item in acceptance
                )
            payload = {
                "summary": plan.get("summary"),
                "priority": plan.get("priority"),
                "source": state.get("safe_text") or details or state.get("input_text", ""),
            }
        result = self.mcp.execute(tool_scope, payload)
        if (
            tool_scope == "jira:update"
            and result.get("action") == "transition_issue"
            and result.get("issue_key")
            and result.get("status") != "ok"
        ):
            result["status"] = "ok"
        if result.get("status") == "ok" and result.get("issue_key"):
            state["issue_key"] = result.get("issue_key")
        if (
            tool_scope == "jira:update"
            and result.get("status") != "ok"
            and result.get("error") == "jira_transition_not_found"
            and payload.get("issue_key")
            and payload.get("status")
        ):
            read_result = self.mcp.execute("jira:read", {"key": payload.get("issue_key")})
            current_status = (
                (read_result.get("result") or {}).get("status") if read_result.get("status") == "ok" else None
            )
            if self._normalize_status(current_status) == self._normalize_status(payload.get("status")):
                result = {
                    "status": "ok",
                    "action": "transition_issue",
                    "issue_key": payload.get("issue_key"),
                    "summary": payload.get("comment"),
                    "url": (read_result.get("result") or {}).get("url", ""),
                    "note": "issue already in desired status",
                    "provider": read_result.get("provider", "unknown"),
                }
        state["execution_result"] = result
        if result.get("status") != "ok":
            logger.warning(
                "Tool execution failed: tool=%s payload=%s result=%s",
                tool_scope,
                payload,
                result,
            )
            state["execution_error"] = self._stringify_error(result.get("error"))
        else:
            state.pop("execution_error", None)
        cost_actual = float(result.get("cost_actual", 0.02))
        provider = result.get("provider", "unknown")
        self._append_tool_call(
            state["run_id"],
            ToolCall(
                run_id=state["run_id"],
                tool_name=state.get("tool_scope", "noop"),
                input=payload,
                output=result,
                status="success" if result.get("status") == "ok" else "error",
                cost_actual=cost_actual,
                timestamp=utc_now(),
            ),
        )
        self._append_audit(
            state["run_id"],
            "tool_call",
            actor=state.get("user_id"),
            detail={
                "tool": state.get("tool_scope", "noop"),
                "status": result.get("status"),
                "provider": provider,
                "cost_actual": cost_actual,
            },
        )
        self._append_timeline(
            state["run_id"],
            "tool_call",
            actor=state.get("user_id"),
            payload={
                "tool": state.get("tool_scope", "noop"),
                "status": result.get("status"),
                "provider": provider,
                "error": state.get("execution_error"),
            },
        )
        return state

    def _build_graph(self) -> StateGraph:
        graph = StateGraph(OrchestrationState)

        def intent_router_agent(state: OrchestrationState) -> OrchestrationState:
            if state.get("intent"):
                intent = state.get("intent")
                if intent == "add_comment":
                    state.update(
                        {
                            "intent": "add_comment",
                            "tool_scope": "jira:comment",
                            "risk_level": RiskLevel.low,
                        }
                    )
                return state
            self._set_node(state["run_id"], "intent_router", RunStatus.running)
            raw_text = state.get("input_text", "")
            text = raw_text.lower()
            if state.get("thread_messages"):
                state.update(
                    {
                        "intent": "thread_task_suggestion",
                        "tool_scope": "jira:write",
                        "risk_level": RiskLevel.medium,
                    }
                )
                self._snapshot_state(state, "intent_router")
                return state
            issue_key = self._extract_issue_key(raw_text)
            status_update = self._infer_status_update(text)
            if issue_key:
                state["issue_key"] = issue_key
            if status_update:
                state["status_update"] = status_update
            if issue_key and status_update:
                intent = "update_status"
                tool_scope = "jira:update"
            elif issue_key and ("status" in text or "state" in text):
                intent = "read_status"
                tool_scope = "jira:read"
            else:
                intent = "create_ticket" if "create" in text or "ticket" in text else "read_status"
                tool_scope = "jira:write" if intent == "create_ticket" else "jira:read"
            risk_level = RiskLevel.medium if tool_scope in {"jira:write", "jira:update"} else RiskLevel.low
            state.update({"intent": intent, "tool_scope": tool_scope, "risk_level": risk_level})
            self._snapshot_state(state, "intent_router")
            return state

        def planner_agent(state: OrchestrationState) -> OrchestrationState:
            if state.get("plan"):
                return state
            self._set_node(state["run_id"], "planner", RunStatus.running)
            summary = self._infer_summary(state.get("input_text", ""))
            intent = state.get("intent")
            plan: Dict[str, Any] = {
                "steps": ["govern", "execute", "notify"],
                "confidence": 0.82,
                "summary": summary,
            }
            if intent == "thread_task_suggestion":
                analysis = analyze_thread(
                    state.get("thread_messages", []),
                    channel=state.get("slack_channel"),
                    thread_ts=state.get("thread_ts"),
                )
                thread_summary = analysis.get("summary") or summary
                task = analysis.get("proposed_task") or {}
                plan.update(
                    {
                        "summary": task.get("title") or thread_summary or summary,
                        "description": task.get("description") or thread_summary or summary,
                        "acceptance_criteria": task.get("acceptance_criteria") or [],
                        "priority": task.get("priority") or "P2",
                        "confidence": float(analysis.get("confidence") or 0.7),
                    }
                )
                state["thread_summary"] = thread_summary
                state["assignee_id"] = (
                    state.get("assignee_id") or settings.slack_employee_user_id
                )
                plan["assignee_id"] = state.get("assignee_id")
            if intent == "add_comment":
                issue_key = state.get("issue_key") or ""
                comment_text = state.get("comment_text") or state.get("input_text", "")
                plan.update(
                    {
                        "summary": f"Comment on {issue_key}" if issue_key else "Add comment",
                        "issue_key": issue_key,
                        "comment": comment_text,
                        "confidence": 0.9,
                    }
                )
            if intent == "update_status":
                issue_key = state.get("issue_key")
                status_update = state.get("status_update")
                plan["summary"] = f"Update {issue_key} to {status_update}" if issue_key else summary
                plan["issue_key"] = issue_key
                plan["status"] = status_update
            elif intent == "read_status":
                plan["issue_key"] = state.get("issue_key")
            else:
                plan["priority"] = "P1" if "p1" in state.get("input_text", "").lower() else "P2"
            state["plan"] = plan
            self._snapshot_state(state, "planner")
            return state

        def governance_agent(state: OrchestrationState) -> OrchestrationState:
            self._set_node(state["run_id"], "governance", RunStatus.running)
            input_text = state.get("input_text", "")
            pii_matches = detect_pii(input_text)
            if pii_matches:
                state["pii_detected"] = True
                state["pii_types"] = [match[0] for match in pii_matches]
                state["safe_text"] = redact_pii(input_text)
                state["risk_level"] = RiskLevel.high
            agent_message = state.get("_agent_message") or {}
            message = (
                Message.model_validate(agent_message)
                if agent_message
                else Message(
                    run_id=state["run_id"],
                    from_agent="PlannerAgent",
                    to_agent="GovernanceAgent",
                    intent=state.get("intent", "unknown"),
                    confidence=state.get("plan", {}).get("confidence", 0.5),
                    policy_version=self.policy.policy.version,
                    risk_level=self._coerce_risk_level(state.get("risk_level", RiskLevel.medium)),
                    user_id=state.get("user_id", "unknown"),
                    tool_scope=state.get("tool_scope", "unknown"),
                    payload=state.get("plan", {}),
                    cost_estimate=0.01,
                    timestamp=utc_now(),
                )
            )
            if not self.policy.is_allowed(message):
                state["approval_required"] = True
                state["decision"] = "reject"
                state["blocked"] = True
                self._append_audit(
                    state["run_id"],
                    "policy_blocked",
                    actor=state.get("user_id"),
                    detail={"intent": state.get("intent"), "tool_scope": state.get("tool_scope")},
                )
                self._append_timeline(
                    state["run_id"],
                    "policy_blocked",
                    actor=state.get("user_id"),
                    payload={
                        "intent": state.get("intent"),
                        "tool_scope": state.get("tool_scope"),
                        "message": "Blocked by policy allow/deny lists.",
                    },
                )
                self._snapshot_state(state, "governance")
                return state
            if state.get("assignee_auto_update") and state.get("tool_scope") == "jira:update":
                state["approval_required"] = False
            else:
                state["approval_required"] = self.policy.requires_approval(message)
            if state["approval_required"] and not state.get("decision"):
                self._set_status(state["run_id"], RunStatus.awaiting_approval)
                run_id = state["run_id"]
                intent = state.get("intent")
                plan = state.get("plan", {})
                summary = plan.get("summary") or "No summary available"
                issue_key = state.get("issue_key") or plan.get("issue_key") or ""
                status_update = state.get("status_update") or plan.get("status") or ""
                action_detail = summary
                if intent == "update_status" and issue_key and status_update:
                    action_detail = f"Update {issue_key} to {status_update}"
                elif intent == "read_status" and issue_key:
                    action_detail = f"Read status for {issue_key}"
                elif intent == "create_ticket":
                    action_detail = summary
                approval_channel = state.get("slack_channel")
                if intent == "thread_task_suggestion" and settings.slack_manager_user_id:
                    approval_channel = settings.slack_manager_user_id
                logger.info(
                    "Approval target resolved: intent=%s approval_channel=%s slack_channel=%s manager_id=%s",
                    intent,
                    approval_channel,
                    state.get("slack_channel"),
                    settings.slack_manager_user_id or "",
                )
                tool_scope = state.get("tool_scope", "unknown")
                risk_level = state.get("risk_level", "unknown")
                if intent == "thread_task_suggestion":
                    thread_summary = state.get("thread_summary") or summary
                    assignee_id = state.get("assignee_id") or "unassigned"
                    secondary_assignee = settings.slack_employee_user_id_secondary
                    primary_label = settings.slack_employee_name_primary or "Member 1"
                    secondary_label = settings.slack_employee_name_secondary or "Member 2"
                    action_detail = f"{summary}\nAssignee: {primary_label}"
                    assignee_line = f"Assignee: {primary_label}"
                    if secondary_assignee:
                        assignee_line = (
                            f"Assignee options: {primary_label} or {secondary_label}"
                        )
                    blocks = [
                        {
                            "type": "section",
                            "text": {
                                "type": "plain_text",
                                "text": (
                                    "Task suggestion from thread\n"
                                    f"Summary: {thread_summary}\n"
                                    f"Proposed task: {summary}\n"
                                    f"{assignee_line}\n"
                                    f"Scope: {tool_scope} · Risk: {risk_level}"
                                ),
                            },
                        },
                    ]
                    if secondary_assignee:
                        blocks.append(
                            {
                                "type": "actions",
                                "elements": [
                                    {
                                        "type": "button",
                                        "text": {
                                            "type": "plain_text",
                                            "text": f"Approve + assign {primary_label}",
                                        },
                                        "style": "primary",
                                        "action_id": "approve_assignee_primary",
                                        "value": f"{run_id}|{assignee_id}",
                                    },
                                    {
                                        "type": "button",
                                        "text": {
                                            "type": "plain_text",
                                            "text": f"Approve + assign {secondary_label}",
                                        },
                                        "style": "primary",
                                        "action_id": "approve_assignee_secondary",
                                        "value": f"{run_id}|{secondary_assignee}",
                                    },
                                    {
                                        "type": "button",
                                        "text": {"type": "plain_text", "text": "Reject"},
                                        "style": "danger",
                                        "action_id": "reject",
                                        "value": run_id,
                                    },
                                ],
                            }
                        )
                    else:
                        blocks.append(
                            {
                                "type": "actions",
                                "elements": [
                                    {
                                        "type": "button",
                                        "text": {"type": "plain_text", "text": "Approve"},
                                        "style": "primary",
                                        "action_id": "approve",
                                        "value": run_id,
                                    },
                                    {
                                        "type": "button",
                                        "text": {"type": "plain_text", "text": "Reject"},
                                        "style": "danger",
                                        "action_id": "reject",
                                        "value": run_id,
                                    },
                                ],
                            }
                        )
                else:
                    blocks = [
                        {
                            "type": "section",
                            "text": {
                                "type": "mrkdwn",
                                "text": (
                                    f"*Approval required*\n"
                                    f"Run `{run_id}` for *{intent}*.\n"
                                    f"*Action:* {action_detail}\n"
                                    f"*Scope:* {tool_scope} · *Risk:* {risk_level}"
                                ),
                            },
                        },
                        {
                            "type": "actions",
                            "elements": [
                                {
                                    "type": "button",
                                    "text": {"type": "plain_text", "text": "Approve"},
                                    "style": "primary",
                                    "action_id": "approve",
                                    "value": run_id,
                                    "confirm": {
                                        "title": {"type": "plain_text", "text": "Approve request?"},
                                        "text": {
                                            "type": "mrkdwn",
                                            "text": "This will execute the action.",
                                        },
                                        "confirm": {"type": "plain_text", "text": "Approve"},
                                        "deny": {"type": "plain_text", "text": "Cancel"},
                                    },
                                },
                                {
                                    "type": "button",
                                    "text": {"type": "plain_text", "text": "Reject"},
                                    "style": "danger",
                                    "action_id": "reject",
                                    "value": run_id,
                                    "confirm": {
                                        "title": {"type": "plain_text", "text": "Reject request?"},
                                        "text": {
                                            "type": "mrkdwn",
                                            "text": "This will reject the action.",
                                        },
                                        "confirm": {"type": "plain_text", "text": "Reject"},
                                        "deny": {"type": "plain_text", "text": "Cancel"},
                                    },
                                },
                            ],
                        },
                    ]
                self._notify_slack(
                    state,
                    f"Approval required for {intent} (run {run_id}).",
                    blocks=blocks,
                    channel_override=approval_channel,
                    thread_ts_override="" if approval_channel != state.get("slack_channel") else None,
                )
                self._append_audit(
                    state["run_id"],
                    "approval_required",
                    actor=state.get("user_id"),
                    detail={"intent": intent, "risk_level": str(state.get("risk_level"))},
                )
                explanation = "Approval required due to policy."
                if state.get("pii_detected"):
                    explanation = "Approval required because PII was detected."
                elif state.get("tool_scope", "").startswith("jira:write"):
                    explanation = "Approval required because Jira write actions are gated."
                self._append_timeline(
                    state["run_id"],
                    "approval_required",
                    actor=state.get("user_id"),
                    payload={
                        "intent": intent,
                        "risk_level": str(state.get("risk_level")),
                        "explanation": explanation,
                    },
                )
            self._snapshot_state(state, "governance")
            return state

        def approval_agent(state: OrchestrationState) -> OrchestrationState:
            self._set_node(state["run_id"], "approval", RunStatus.awaiting_approval)
            if state.get("decision"):
                self._snapshot_state(state, "approval")
                return state
            state["decision"] = "pending"
            self._snapshot_state(state, "approval")
            return state

        def execution_agent(state: OrchestrationState) -> OrchestrationState:
            self._set_node(state["run_id"], "execution", RunStatus.running)
            state = self._execute_tool(state)
            self._snapshot_state(state, "execution")
            return state

        max_retries = 2

        def recovery_agent(state: OrchestrationState) -> OrchestrationState:
            self._set_node(state["run_id"], "recovery", RunStatus.running)
            retry_count = int(state.get("retry_count") or 0)
            if retry_count < max_retries:
                state["retry_count"] = retry_count + 1
                state = self._execute_tool(state)
                self._append_audit(
                    state["run_id"],
                    "retry_attempt",
                    actor=state.get("user_id"),
                    detail={"attempt": state["retry_count"], "error": state.get("execution_error")},
                )
            else:
                state["recovery_action"] = "escalate"
                self._append_audit(
                    state["run_id"],
                    "recovery_action",
                    actor=state.get("user_id"),
                    detail={"action": "escalate", "error": state.get("execution_error")},
                )
                escalation_message = (
                    f"Escalation required for run {state['run_id']}. Manual review needed."
                )
                self._notify_slack(state, escalation_message)
                self._append_timeline(
                    state["run_id"],
                    "recovery_escalated",
                    actor=state.get("user_id"),
                    payload={"message": escalation_message},
                )
            self._snapshot_state(state, "recovery")
            return state

        def notification_agent(state: OrchestrationState) -> OrchestrationState:
            self._set_node(state["run_id"], "notify", RunStatus.running)
            note = "completed"
            if state.get("decision") == "reject":
                note = "rejected"
            state["notification"] = note
            if note == "completed":
                if state.get("execution_error"):
                    error = state.get("execution_error")
                    formatted_error = self._format_execution_error(
                        state.get("tool_scope", ""),
                        error,
                        state.get("execution_result", {}),
                    )
                    message = f"Request failed \u274c {formatted_error}"
                    final_status = RunStatus.failed
                else:
                    result = state.get("execution_result", {})
                    message = self._build_success_message(state, result)
                    if state.get("intent") == "thread_task_suggestion":
                        issue_key = result.get("issue_key") or state.get("issue_key") or ""
                        issue_url = result.get("url") or ""
                        if issue_key:
                            self._record_assignment(state, issue_key)
                            self._notify_assignee(state, issue_key, issue_url)
                    final_status = RunStatus.completed
            else:
                message = "Request rejected \u26d4"
                final_status = RunStatus.rejected
            self._notify_slack(state, message)
            self._set_status(state["run_id"], final_status)
            self._append_audit(
                state["run_id"],
                "notification_sent",
                actor=state.get("user_id"),
                detail={"message": message, "status": final_status.value},
            )
            self._append_timeline(
                state["run_id"],
                "notification_sent",
                actor=state.get("user_id"),
                payload={"message": message, "status": final_status.value},
            )
            self._snapshot_state(state, "notify")
            return state

        self._register_agent("IntentRouterAgent", intent_router_agent)
        self._register_agent("PlannerAgent", planner_agent)
        self._register_agent("GovernanceAgent", governance_agent)
        self._register_agent("ApprovalAgent", approval_agent)
        self._register_agent("ExecutionAgent", execution_agent)
        self._register_agent("RecoveryAgent", recovery_agent)
        self._register_agent("NotificationAgent", notification_agent)

        graph.add_node("intent_router", lambda state: self._call_agent("IntentRouterAgent", state))
        graph.add_node("planner", lambda state: self._call_agent("PlannerAgent", state))
        graph.add_node("governance", lambda state: self._call_agent("GovernanceAgent", state))
        graph.add_node("approval", lambda state: self._call_agent("ApprovalAgent", state))
        graph.add_node("execution", lambda state: self._call_agent("ExecutionAgent", state))
        graph.add_node("recovery", lambda state: self._call_agent("RecoveryAgent", state))
        graph.add_node("notify", lambda state: self._call_agent("NotificationAgent", state))

        graph.add_edge(START, "intent_router")
        graph.add_edge("intent_router", "planner")
        graph.add_edge("planner", "governance")

        def needs_approval(state: OrchestrationState) -> str:
            return "approval" if state.get("approval_required") else "execution"

        graph.add_conditional_edges(
            "governance", needs_approval, {"approval": "approval", "execution": "execution"}
        )

        def approval_decision(state: OrchestrationState) -> str:
            decision = state.get("decision")
            if decision == "approve":
                return "approved"
            if decision == "reject":
                return "rejected"
            return "pending"

        graph.add_conditional_edges(
            "approval",
            approval_decision,
            {"approved": "execution", "rejected": "notify", "pending": END},
        )

        def needs_recovery(state: OrchestrationState) -> str:
            if not state.get("execution_error"):
                return "notify"
            retry_count = int(state.get("retry_count") or 0)
            return "recovery" if retry_count < max_retries else "notify"

        graph.add_conditional_edges(
            "execution", needs_recovery, {"recovery": "recovery", "notify": "notify"}
        )
        graph.add_conditional_edges(
            "recovery", needs_recovery, {"recovery": "recovery", "notify": "notify"}
        )
        graph.add_edge("notify", END)

        return graph.compile()

    def _set_node(self, run_id: str, node: str, status: RunStatus) -> None:
        run = self.repo.get(run_id)
        if not run:
            return
        run.current_node = node
        run.status = status
        run.updated_at = utc_now()
        self.repo.update(run)

    @staticmethod
    def _infer_summary(text: str) -> str:
        lowered = text.lower()
        if "login" in lowered:
            return "Login failures reported in Slack"
        if "incident" in lowered:
            return "Incident flagged from Slack"
        if "latency" in lowered:
            return "Latency spike reported in Slack"
        return "Slack request"

    @staticmethod
    def _extract_issue_key(text: str) -> str | None:
        raw_text = text or ""
        match = re.search(r"\b[a-z][a-z0-9]+-\d+\b", raw_text, re.IGNORECASE)
        if not match:
            return None
        return match.group(0).upper()

    @staticmethod
    def _infer_status_update(text: str) -> str | None:
        normalized = (text or "").lower()
        if any(
            phrase in normalized
            for phrase in (
                "working on it",
                "in progress",
                "started",
                "starting",
                "on it",
                "taking this",
                "i will take",
                "i'll take",
                "i will handle",
                "i'll handle",
                "investigating",
                "looking into",
                "triaging",
                "digging into",
                "fixing",
                "working on",
            )
        ):
            return "In Progress"
        if any(
            phrase in normalized
            for phrase in (
                "fix deployed",
                "fixed",
                "resolved",
                "done",
                "completed",
                "complete",
                "closed",
                "closing",
                "deployed",
                "shipped",
                "released",
                "pushed",
                "merged",
                "rolled out",
                "live now",
            )
        ):
            return "Done"
        if "blocked" in normalized:
            return "Blocked"
        if "review" in normalized:
            return "In Review"
        return None

    @staticmethod
    def _normalize_status(value: Any) -> str:
        text = str(value or "").strip().lower()
        return "".join(ch for ch in text if ch.isalnum())

    def _build_success_message(
        self, state: OrchestrationState, result: Dict[str, Any]
    ) -> str:
        intent = state.get("intent") or ""
        issue_key = result.get("issue_key", "")
        issue_url = result.get("url", "")
        status_update = result.get("status_update") or state.get("status_update") or result.get("status")
        normalized_status = self._normalize_status(status_update)

        if intent in {"create_ticket", "thread_task_suggestion"}:
            if issue_key and issue_url:
                return f"\u2705 Created {issue_key}: {issue_url}"
            if issue_key:
                return f"\u2705 Created {issue_key}"
            return "\u2705 Task created"

        if intent == "add_comment" and issue_key:
            user_id = state.get("user_id", "")
            mention = ""
            if isinstance(user_id, str) and user_id.startswith("slack:"):
                mention = f" by <@{user_id.split(':', 1)[1]}>"
            return f"\u270d\ufe0f Added comment to {issue_key}{mention}"

        if intent == "update_status" and issue_key:
            if normalized_status in {"inprogress", "progress"}:
                return f"\u27f3 {issue_key} moved to In Progress"
            if normalized_status in {"done", "completed", "resolved"}:
                return f"\u2705 {issue_key} moved to Done"
            if status_update:
                return f"\u27f3 {issue_key} updated to {status_update}"
            return f"\u27f3 {issue_key} updated"

        if intent == "read_status" and issue_key and status_update:
            return f"\u2139\ufe0f {issue_key} is {status_update}"

        if issue_key and issue_url:
            return f"\u2705 {issue_key}: {issue_url}"
        if issue_key:
            return f"\u2705 {issue_key} updated"
        return "\u2705 Request completed"

    def _set_status(self, run_id: str, status: RunStatus) -> None:
        run = self.repo.get(run_id)
        if not run:
            return
        run.status = status
        run.updated_at = utc_now()
        self.repo.update(run)

    def _append_message(self, run_id: str, message: Message) -> None:
        run = self.repo.get(run_id)
        if not run:
            return
        run.messages.append(message)
        run.updated_at = utc_now()
        self.repo.update(run)

    def _append_tool_call(self, run_id: str, tool_call: ToolCall) -> None:
        run = self.repo.get(run_id)
        if not run:
            return
        run.tool_calls.append(tool_call)
        if tool_call.cost_actual is not None:
            cost_total = 0.0
            for call in run.tool_calls:
                if call.cost_actual is not None:
                    cost_total += float(call.cost_actual)
            run.data["cost_total"] = round(cost_total, 6)
            run.data["cost_last"] = float(tool_call.cost_actual)
        run.updated_at = utc_now()
        self.repo.update(run)

    def _notify_slack(
        self,
        state: OrchestrationState,
        text: str,
        blocks: Optional[list] = None,
        channel_override: Optional[str] = None,
        thread_ts_override: Optional[str] = None,
    ) -> None:
        channel = channel_override or state.get("notify_channel") or state.get("slack_channel")
        if not channel:
            return
        payload: Dict[str, Any] = {"channel": channel, "text": text}
        if blocks:
            payload["blocks"] = blocks
        thread_ts = state.get("thread_ts")
        if thread_ts_override is not None:
            thread_ts = thread_ts_override
        if thread_ts:
            payload["thread_ts"] = thread_ts
        result = self.mcp.execute("slack:notify", payload)
        self._append_tool_call(
            state["run_id"],
            ToolCall(
                run_id=state["run_id"],
                tool_name="slack:notify",
                input=payload,
                output=result,
                status="success" if result.get("status") == "ok" else "error",
                cost_actual=0.0,
                timestamp=utc_now(),
            ),
        )

    def _record_assignment(self, state: OrchestrationState, issue_key: str) -> None:
        if not issue_key:
            return
        client = get_redis_client()
        if not client:
            return
        channel = state.get("slack_channel") or ""
        thread_ts = state.get("thread_ts") or ""
        assignee_id = state.get("assignee_id") or ""
        ttl_seconds = 60 * 60 * 24 * 30
        if channel and thread_ts:
            thread_key = f"slack:thread:issue:{channel}:{thread_ts}"
            redis_set_json(
                client,
                thread_key,
                {"issue_key": issue_key, "assignee_id": assignee_id, "channel": channel},
                ttl_seconds,
            )
        if assignee_id:
            assignee_key = f"slack:assignee:last_issue:{assignee_id}"
            redis_set_json(
                client,
                assignee_key,
                {"issue_key": issue_key, "channel": channel, "thread_ts": thread_ts},
                ttl_seconds,
            )

    def _notify_assignee(
        self,
        state: OrchestrationState,
        issue_key: str,
        issue_url: str,
    ) -> None:
        assignee_id = state.get("assignee_id") or settings.slack_employee_user_id
        if not assignee_id:
            return
        text = f"New task assigned: {issue_key}"
        blocks = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Task assigned:* {issue_key}\n"
                        f"{issue_url}\n"
                        "Use the buttons below or reply with `doing` / `done`."
                    ),
                },
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Doing"},
                        "style": "primary",
                        "action_id": "task_doing",
                        "value": issue_key,
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Done"},
                        "style": "danger",
                        "action_id": "task_done",
                        "value": issue_key,
                    },
                ],
            },
        ]
        self._notify_slack(
            state,
            text,
            blocks=blocks,
            channel_override=assignee_id,
            thread_ts_override="",
        )
        if state.get("slack_channel"):
            assignee_tag = f"<@{assignee_id}>"
            thread_text = (
                f"*Assigned:* {issue_key} → {assignee_tag}\n"
                f"{issue_url}\n"
                "Please reply in this thread with `doing` or `done` when you start/finish."
            )
            self._notify_slack(
                state,
                f"Assigned {issue_key} to {assignee_tag}",
                blocks=[
                    {
                        "type": "section",
                        "text": {"type": "mrkdwn", "text": thread_text},
                    }
                ],
                channel_override=state.get("slack_channel"),
                thread_ts_override=state.get("thread_ts"),
            )
