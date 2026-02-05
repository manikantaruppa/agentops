from __future__ import annotations

import json
import re
from typing import Any, Dict
from fastapi import APIRouter, HTTPException, Request

import requests
import logging

from ...core.config import settings
from ...integrations.slack.security import verify_slack_signature

from ...core.runtime import orchestrator, run_repository
from ...core.redis_client import get_redis_client, redis_get_json
from ...schemas.common import RiskLevel, utc_now
from ...schemas.run import RunResponse


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/slack", tags=["slack"])


@router.post("/events")
async def slack_events(request: Request) -> Any:
    body = await request.body()
    if not settings.slack_signing_secret:
        raise HTTPException(status_code=500, detail="slack signing secret not configured")
    if not verify_slack_signature(request.headers, body, settings.slack_signing_secret):
        raise HTTPException(status_code=401, detail="invalid slack signature")
    retry_num = request.headers.get("X-Slack-Retry-Num")
    if retry_num:
        return {"ok": True}
    payload: Dict[str, Any]
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:
        form = await request.form()
        payload = dict(form)
    print("Slack event payload received:", payload)
    if payload.get("type") == "url_verification":
        challenge = payload.get("challenge", "")
        if not challenge:
            raise HTTPException(status_code=400, detail="missing challenge")
        return {"challenge": challenge}
    event = payload.get("event", {})
    event_id = payload.get("event_id") or event.get("client_msg_id")
    if event_id:
        client = get_redis_client()
        if client:
            cache_key = f"slack:event:{event_id}"
            if client.setnx(cache_key, "1"):
                client.expire(cache_key, 300)
            else:
                return {"ok": True}
    subtype = event.get("subtype")
    if subtype and subtype != "thread_broadcast":
        return {"ok": True}
    if event.get("bot_id"):
        return {"ok": True}
    user = event.get("user")
    text = event.get("text", "")
    channel = event.get("channel")
    channel_type = event.get("channel_type")
    ts = event.get("ts")
    thread_ts = event.get("thread_ts")
    if not user or not text:
        raise HTTPException(status_code=400, detail="missing user or text")
    normalized_status = _status_from_text(text)
    if channel_type == "im":
        if normalized_status:
            issue_data = _lookup_assignee_issue(user)
            if issue_data:
                issue_key = issue_data.get("issue_key")
                issue_channel = issue_data.get("channel") or channel
                issue_thread_ts = issue_data.get("thread_ts")
                if issue_key:
                    metadata = {
                        "slack_channel": issue_channel,
                        "slack_ts": ts,
                        "assignee_auto_update": True,
                    }
                    if issue_thread_ts:
                        metadata["thread_ts"] = issue_thread_ts
                    run = orchestrator.start(
                        user_id=f"slack:{user}",
                        text=f"{issue_key} {normalized_status}",
                        source="slack",
                        metadata=metadata,
                    )
                    return RunResponse(run=run)
            issue_key = _extract_issue_key(text)
            if issue_key:
                run = orchestrator.start(
                    user_id=f"slack:{user}",
                    text=f"{issue_key} {normalized_status}",
                    source="slack",
                    metadata={"slack_channel": channel, "slack_ts": ts, "assignee_auto_update": True},
                )
                return RunResponse(run=run)
            return {"ok": True}
        if user and user == settings.slack_manager_user_id:
            if _has_issue_key(text) or _should_create_ticket(text) or text.strip():
                run = orchestrator.start(
                    user_id=f"slack:{user}",
                    text=text,
                    source="slack",
                    metadata={"slack_channel": channel, "slack_ts": ts},
                )
                return RunResponse(run=run)
        return {"ok": True}
    if settings.slack_monitor_channel and channel != settings.slack_monitor_channel:
        return {"ok": True}
    if normalized_status and thread_ts:
        issue_key = _lookup_thread_issue(channel, thread_ts)
        if not issue_key:
            issue_key = _extract_issue_key(text)
        if issue_key:
            run = orchestrator.start(
                user_id=f"slack:{user}",
                text=f"{issue_key} {normalized_status}",
                source="slack",
                metadata={
                    "slack_channel": channel,
                    "slack_ts": ts,
                    "thread_ts": thread_ts,
                    "assignee_auto_update": True,
                },
            )
            return RunResponse(run=run)
    if thread_ts and not normalized_status:
        issue_key = _lookup_thread_issue(channel, thread_ts)
        if issue_key:
            run = orchestrator.start(
                user_id=f"slack:{user}",
                text=text,
                source="slack",
                metadata={
                    "slack_channel": channel,
                    "slack_ts": ts,
                    "thread_ts": thread_ts,
                    "issue_key": issue_key,
                    "comment_text": text,
                    "intent": "add_comment",
                },
            )
            return RunResponse(run=run)
    if thread_ts:
        logger.info(
            "Slack thread candidate received: channel=%s thread_ts=%s user=%s",
            channel,
            thread_ts,
            user,
        )
        if _thread_analysis_locked(channel, thread_ts, ts):
            logger.info("Slack thread analysis locked; skipping: channel=%s thread_ts=%s", channel, thread_ts)
            return {"ok": True}
        thread_messages = _fetch_thread_messages(channel, thread_ts)
        logger.info(
            "Slack thread messages fetched: channel=%s thread_ts=%s count=%d",
            channel,
            thread_ts,
            len(thread_messages),
        )
        if len(thread_messages) < 2:
            return {"ok": True}
        input_text = _thread_to_text(thread_messages)
        run = orchestrator.start(
            user_id=f"slack:{user}",
            text=input_text,
            source="slack",
            metadata={
                "slack_channel": channel,
                "slack_ts": ts,
                "thread_ts": thread_ts,
                "thread_messages": thread_messages,
                "assignee_id": settings.slack_employee_user_id,
            },
        )
        return RunResponse(run=run)
    if channel_type != "im" and not thread_ts:
        if not _has_issue_key(text) and not _should_create_ticket(text):
            return {"ok": True}
    run = orchestrator.start(
        user_id=f"slack:{user}",
        text=text,
        source="slack",
        metadata={"slack_channel": channel, "slack_ts": ts},
    )
    return RunResponse(run=run)


@router.post("/actions")
async def slack_actions(request: Request) -> Any:
    body = await request.body()
    if not settings.slack_signing_secret:
        raise HTTPException(status_code=500, detail="slack signing secret not configured")
    if not verify_slack_signature(request.headers, body, settings.slack_signing_secret):
        raise HTTPException(status_code=401, detail="invalid slack signature")
    form = await request.form()
    raw_payload = form.get("payload")
    if not raw_payload:
        raise HTTPException(status_code=400, detail="missing payload")
    try:
        payload = json.loads(raw_payload)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="invalid payload") from exc
    action_list = payload.get("actions", [])
    if not action_list:
        return {"ok": True}
    action = action_list[0]
    decision = action.get("action_id")
    run_id = action.get("value")
    user = payload.get("user", {}).get("id")
    response_url = payload.get("response_url")
    if decision in ("task_doing", "task_done"):
        issue_key = run_id
        status = "In Progress" if decision == "task_doing" else "Done"
        channel = (payload.get("channel") or {}).get("id")
        if not issue_key or not user or not channel:
            raise HTTPException(status_code=400, detail="invalid action")
        orchestrator.start(
            user_id=f"slack:{user}",
            text=f"{issue_key} {status}",
            source="slack",
            metadata={"slack_channel": channel, "assignee_auto_update": True},
        )
        _post_interactive_response(
            response_url,
            f"Updated {issue_key} to {status}.",
            blocks=[
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"Updated *{issue_key}* to *{status}*."},
                }
            ],
        )
        return {"ok": True}
    assignee_override = ""
    if decision in ("approve_assignee", "approve_assignee_primary", "approve_assignee_secondary") and run_id and "|" in run_id:
        run_id, assignee_override = run_id.split("|", 1)
        decision = "approve"
    if decision not in ("approve", "reject") or not run_id or not user:
        raise HTTPException(status_code=400, detail="invalid action")
    run = run_repository.get(run_id)
    if not run:
        _post_interactive_response(
            response_url,
            f"Run {run_id} not found. Please resend the request; approvals only apply to active runs.",
            blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": "Run not found."}}],
        )
        return {"ok": True}
    orchestration_state = run.data.get("orchestration_state", {})
    if assignee_override:
        orchestration_state["assignee_id"] = assignee_override
        run.data["orchestration_state"] = orchestration_state
        run.updated_at = utc_now()
        run_repository.update(run)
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
    role = settings.slack_role_map.get(user, "viewer")
    if not orchestrator.policy.allows_approval(role, tool_scope, risk_level):
        _post_interactive_response(
            response_url,
            "Not authorized to approve this request.",
            blocks=[
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"Not authorized to approve. Role `{role}` is insufficient.",
                    },
                }
            ],
        )
        return {"ok": True}
    if run.status.value != "awaiting_approval":
        _post_interactive_response(
            response_url,
            f"Run {run_id} already {run.status.value}.",
            blocks=[
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"Run `{run_id}` already {run.status.value}."},
                }
            ],
        )
        return {"ok": True}
    status_text = (
        f"Approved \u2705 Working on it... (run {run_id})"
        if decision == "approve"
        else f"Rejected \u26d4 Request closed. (run {run_id})"
    )
    _post_interactive_response(
        response_url,
        status_text,
        blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": status_text}}],
    )
    orchestrator.resume(
        run_id=run_id,
        decision=decision,
        actor_id=f"slack:{user}",
        reason="slack_action",
    )
    return {"ok": True}


def _post_interactive_response(
    response_url: str | None, text: str, blocks: list[dict] | None = None
) -> None:
    if not response_url:
        return
    body: Dict[str, Any] = {"replace_original": True, "text": text}
    if blocks:
        body["blocks"] = blocks
    try:
        requests.post(response_url, json=body, timeout=5)
    except Exception:
        pass


def _status_from_text(text: str) -> str | None:
    normalized = (text or "").strip().lower()
    if any(
        phrase in normalized
        for phrase in (
            "investigate",
            "investigating",
            "investigation",
            "doing",
            "in progress",
            "working on it",
            "working on",
            "working",
            "started",
            "starting",
            "on it",
            "taking this",
            "i will take",
            "i'll take",
            "i will handle",
            "i'll handle",
            "looking into",
            "looking into it",
            "triaging",
            "digging into",
            "fixing",
        )
    ):
        return "In Progress"
    if any(
        phrase in normalized
        for phrase in (
            "done",
            "finished",
            "resolved",
            "fixed",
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
    return None


def _lookup_thread_issue(channel: str | None, thread_ts: str | None) -> str | None:
    if not channel or not thread_ts:
        return None
    client = get_redis_client()
    if not client:
        return None
    data = redis_get_json(client, f"slack:thread:issue:{channel}:{thread_ts}")
    if isinstance(data, dict):
        return data.get("issue_key")
    return None


def _lookup_assignee_issue(user: str | None) -> Dict[str, Any] | None:
    if not user:
        return None
    client = get_redis_client()
    if not client:
        return None
    data = redis_get_json(client, f"slack:assignee:last_issue:{user}")
    if isinstance(data, dict):
        return data
    return None


def _thread_analysis_locked(
    channel: str | None, thread_ts: str | None, message_ts: str | None = None
) -> bool:
    if not channel or not thread_ts:
        return False
    client = get_redis_client()
    if not client:
        return False
    cache_key = f"slack:thread:analysis:{channel}:{thread_ts}"
    if message_ts:
        try:
            incoming = float(message_ts)
        except (TypeError, ValueError):
            incoming = None
        existing = client.get(cache_key)
        if existing is not None and incoming is not None:
            try:
                last = float(existing)
            except (TypeError, ValueError):
                last = None
            if last is not None and last >= incoming:
                return True
        if incoming is not None:
            client.set(cache_key, str(incoming))
            client.expire(cache_key, 600)
            return False
    if client.setnx(cache_key, "1"):
        client.expire(cache_key, 600)
        return False
    return True


def _fetch_thread_messages(channel: str, thread_ts: str) -> list[Dict[str, Any]]:
    result = orchestrator.mcp.execute(
        "slack:thread",
        {"channel": channel, "thread_ts": thread_ts},
    )
    if result.get("status") != "ok":
        return []
    return result.get("messages") or []


def _thread_to_text(thread_messages: list[Dict[str, Any]]) -> str:
    lines = []
    for msg in thread_messages[-30:]:
        user = msg.get("user") or "unknown"
        text = (msg.get("text") or "").strip()
        if not text:
            continue
        if len(text) > 500:
            text = text[:500] + "..."
        lines.append(f"{user}: {text}")
    return "\n".join(lines) or "Slack thread summary request."


def _has_issue_key(text: str) -> bool:
    return bool(re.search(r"\b[a-z][a-z0-9]+-\d+\b", text or "", re.IGNORECASE))


def _extract_issue_key(text: str) -> str | None:
    match = re.search(r"\b[a-z][a-z0-9]+-\d+\b", text or "", re.IGNORECASE)
    if not match:
        return None
    return match.group(0).upper()


def _should_create_ticket(text: str) -> bool:
    lowered = (text or "").lower()
    return "create" in lowered or "ticket" in lowered
