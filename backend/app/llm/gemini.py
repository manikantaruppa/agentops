from __future__ import annotations

import json
import re
import logging
from typing import Any, Dict, List

import requests

from ..core.config import settings


logger = logging.getLogger(__name__)


def analyze_thread(
    thread_messages: List[Dict[str, Any]],
    *,
    channel: str | None = None,
    thread_ts: str | None = None,
) -> Dict[str, Any]:
    if not settings.gemini_api_key:
        logger.warning("Gemini API key missing; using fallback analysis")
        return _fallback_analysis(thread_messages)

    prompt = _build_prompt(thread_messages, channel=channel, thread_ts=thread_ts)
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent"
    )
    params = {"key": settings.gemini_api_key}
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "response_mime_type": "application/json",
        },
    }
    try:
        response = requests.post(
            url,
            params=params,
            json=body,
            timeout=settings.gemini_request_timeout,
        )
        if response.status_code >= 300:
            logger.warning(
                "Gemini API error: status=%s body=%s",
                response.status_code,
                response.text[:500],
            )
            return _fallback_analysis(thread_messages)
        data = response.json()
    except Exception:
        logger.exception("Gemini API call failed; using fallback analysis")
        return _fallback_analysis(thread_messages)

    text = (
        ((data.get("candidates") or [{}])[0].get("content") or {})
        .get("parts", [{}])[0]
        .get("text")
    )
    parsed = _extract_json(text or "")
    if not parsed:
        logger.warning("Gemini response not valid JSON; using fallback. text=%s", (text or "")[:500])
        return _fallback_analysis(thread_messages)
    return _normalize_analysis(parsed, thread_messages)


def _fallback_analysis(thread_messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    summary = _basic_summary(thread_messages)
    return {
        "summary": summary or "Thread discussion summary unavailable.",
        "proposed_task": {
            "title": summary or "Follow-up task from Slack thread",
            "description": summary or "Create a task based on the latest thread discussion.",
            "acceptance_criteria": [],
            "priority": "P2",
        },
        "assignee_suggestions": [],
        "confidence": 0.4,
        "needs_task": True,
    }


def _build_prompt(
    thread_messages: List[Dict[str, Any]],
    *,
    channel: str | None,
    thread_ts: str | None,
) -> str:
    message_lines = []
    for msg in thread_messages[-30:]:
        user = msg.get("user") or "unknown"
        text = str(msg.get("text") or "").strip()
        ts = msg.get("ts") or ""
        if len(text) > 800:
            text = text[:800] + "..."
        message_lines.append(f"- {user} ({ts}): {text}")
    messages_block = "\n".join(message_lines) if message_lines else "- (no messages)"
    context = []
    if channel:
        context.append(f"channel={channel}")
    if thread_ts:
        context.append(f"thread_ts={thread_ts}")
    context_text = ", ".join(context) if context else "unknown"
    return (
        "You are an operations analyst. Read the Slack thread and propose a concrete task.\n"
        "Return ONLY valid JSON with this schema:\n"
        "{\n"
        '  "summary": "short summary of the discussion",\n'
        '  "proposed_task": {\n'
        '    "title": "task title",\n'
        '    "description": "task description",\n'
        '    "acceptance_criteria": ["bullet 1", "bullet 2"],\n'
        '    "priority": "P1|P2|P3|P4|P5"\n'
        "  },\n"
        '  "assignee_suggestions": [\n'
        '    {"user_reason": "why this person", "confidence": 0.0}\n'
        "  ],\n"
        '  "confidence": 0.0,\n'
        '  "needs_task": true\n'
        "}\n"
        f"Context: {context_text}\n"
        "Slack thread messages:\n"
        f"{messages_block}\n"
    )


def _extract_json(text: str) -> Dict[str, Any] | None:
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except Exception:
        return None
    return parsed if isinstance(parsed, dict) else None


def _normalize_analysis(
    parsed: Dict[str, Any],
    thread_messages: List[Dict[str, Any]],
) -> Dict[str, Any]:
    summary = str(parsed.get("summary") or "").strip() or _basic_summary(thread_messages)
    proposed = parsed.get("proposed_task") or {}
    task = {
        "title": str(proposed.get("title") or summary or "Follow-up task").strip(),
        "description": str(proposed.get("description") or summary or "").strip(),
        "acceptance_criteria": proposed.get("acceptance_criteria") or [],
        "priority": str(proposed.get("priority") or "P2").strip().upper(),
    }
    confidence = float(parsed.get("confidence") or 0.5)
    needs_task = bool(parsed.get("needs_task", True))
    return {
        "summary": summary or "Thread discussion summary unavailable.",
        "proposed_task": task,
        "assignee_suggestions": parsed.get("assignee_suggestions") or [],
        "confidence": confidence,
        "needs_task": needs_task,
    }


def _basic_summary(thread_messages: List[Dict[str, Any]]) -> str:
    if not thread_messages:
        return ""
    recent = thread_messages[-3:]
    snippets = []
    for msg in recent:
        text = str(msg.get("text") or "").strip()
        if text:
            snippets.append(text)
    return " / ".join(snippets)[:200]
