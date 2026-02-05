from __future__ import annotations

from typing import Any, Dict
import logging

import requests
from requests.auth import HTTPBasicAuth

from ..core.config import settings


logger = logging.getLogger(__name__)


class JiraTool:
    def execute(self, tool: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if tool == "jira:write":
            base_url = settings.jira_base_url.strip().rstrip("/")
            jira_user = settings.jira_user.strip()
            jira_api_token = settings.jira_api_token.strip()
            if not base_url or not jira_user or not jira_api_token:
                return {"status": "error", "error": "missing jira credentials"}
            if not settings.jira_project_key.strip():
                return {"status": "error", "error": "missing jira project key"}
            summary = payload.get("summary", "Untitled Issue")
            source_text = payload.get("source", "")
            priority = _map_priority(payload.get("priority"))
            fields: Dict[str, Any] = {
                "project": {"key": settings.jira_project_key.strip()},
                "summary": summary,
                "issuetype": {"name": settings.jira_issue_type.strip()},
                "description": _as_adf(source_text or summary),
            }
            if priority:
                fields["priority"] = {"name": priority}
            resp = requests.post(
                f"{base_url}/rest/api/3/issue",
                auth=HTTPBasicAuth(jira_user, jira_api_token),
                headers={"Accept": "application/json"},
                json={"fields": fields},
                timeout=10,
            )
            try:
                data = resp.json()
            except Exception:
                data = {"error": "invalid_response", "raw": resp.text[:500]}
            if resp.status_code >= 300:
                logger.warning(
                    "Jira create issue failed: status=%s response=%s",
                    resp.status_code,
                    data,
                )
                return {
                    "status": "error",
                    "error": data.get("errorMessages") or data.get("errors") or data,
                }
            issue_key = data.get("key", "")
            if not issue_key:
                logger.warning(
                    "Jira create issue missing key: status=%s response=%s",
                    resp.status_code,
                    data,
                )
                return {"status": "error", "error": "jira_response_missing_key"}
            return {
                "status": "ok",
                "action": "create_issue",
                "issue_key": issue_key,
                "summary": summary,
                "url": f"{base_url}/browse/{issue_key}" if issue_key else base_url,
            }
        if tool == "jira:read":
            base_url = settings.jira_base_url.strip().rstrip("/")
            jira_user = settings.jira_user.strip()
            jira_api_token = settings.jira_api_token.strip()
            if not base_url or not jira_user or not jira_api_token:
                return {"status": "error", "error": "missing jira credentials"}
            issue_key = payload.get("key")
            if not issue_key:
                return {"status": "error", "error": "missing issue key"}
            resp = requests.get(
                f"{base_url}/rest/api/3/issue/{issue_key}",
                auth=HTTPBasicAuth(jira_user, jira_api_token),
                headers={"Accept": "application/json"},
                timeout=10,
            )
            try:
                data = resp.json()
            except Exception:
                data = {"error": "invalid_response", "raw": resp.text[:500]}
            if resp.status_code >= 300:
                logger.warning(
                    "Jira read issue failed: status=%s response=%s",
                    resp.status_code,
                    data,
                )
                return {
                    "status": "error",
                    "error": data.get("errorMessages") or data.get("errors") or data,
                }
            fields = data.get("fields", {})
            return {
                "status": "ok",
                "action": "read_issue",
                "result": {
                    "key": data.get("key"),
                    "summary": fields.get("summary"),
                    "status": fields.get("status", {}).get("name"),
                    "url": f"{base_url}/browse/{data.get('key')}",
                },
            }
        if tool == "jira:update":
            base_url = settings.jira_base_url.strip().rstrip("/")
            jira_user = settings.jira_user.strip()
            jira_api_token = settings.jira_api_token.strip()
            if not base_url or not jira_user or not jira_api_token:
                return {"status": "error", "error": "missing jira credentials"}
            issue_key = payload.get("issue_key") or payload.get("key")
            desired_status = payload.get("status")
            if not issue_key:
                return {"status": "error", "error": "missing issue key"}
            if not desired_status:
                return {"status": "error", "error": "missing status"}
            transitions_resp = requests.get(
                f"{base_url}/rest/api/3/issue/{issue_key}/transitions",
                auth=HTTPBasicAuth(jira_user, jira_api_token),
                headers={"Accept": "application/json"},
                timeout=10,
            )
            try:
                transitions_data = transitions_resp.json()
            except Exception:
                transitions_data = {"error": "invalid_response", "raw": transitions_resp.text[:500]}
            if transitions_resp.status_code >= 300:
                logger.warning(
                    "Jira get transitions failed: status=%s response=%s",
                    transitions_resp.status_code,
                    transitions_data,
                )
                return {
                    "status": "error",
                    "error": transitions_data.get("errorMessages")
                    or transitions_data.get("errors")
                    or transitions_data,
                }
            transition_id = _find_transition_id(transitions_data, desired_status)
            if not transition_id:
                transition_names = _transition_names(transitions_data)
                return {
                    "status": "error",
                    "error": "jira_transition_not_found",
                    "error_detail": {"transitions": transition_names},
                }
            update_resp = requests.post(
                f"{base_url}/rest/api/3/issue/{issue_key}/transitions",
                auth=HTTPBasicAuth(jira_user, jira_api_token),
                headers={"Accept": "application/json"},
                json={"transition": {"id": transition_id}},
                timeout=10,
            )
            if update_resp.status_code >= 300:
                try:
                    update_data = update_resp.json()
                except Exception:
                    update_data = {"error": "invalid_response", "raw": update_resp.text[:500]}
                logger.warning(
                    "Jira transition failed: status=%s response=%s",
                    update_resp.status_code,
                    update_data,
                )
                return {
                    "status": "error",
                    "error": update_data.get("errorMessages") or update_data.get("errors") or update_data,
                }
            return {
                "status": "ok",
                "action": "transition_issue",
                "issue_key": issue_key,
                "status": desired_status,
                "url": f"{base_url}/browse/{issue_key}",
            }
        if tool == "jira:comment":
            base_url = settings.jira_base_url.strip().rstrip("/")
            jira_user = settings.jira_user.strip()
            jira_api_token = settings.jira_api_token.strip()
            if not base_url or not jira_user or not jira_api_token:
                return {"status": "error", "error": "missing jira credentials"}
            issue_key = payload.get("issue_key") or payload.get("key")
            comment = payload.get("comment")
            if not issue_key:
                return {"status": "error", "error": "missing issue key"}
            if not comment:
                return {"status": "error", "error": "missing comment"}
            resp = requests.post(
                f"{base_url}/rest/api/3/issue/{issue_key}/comment",
                auth=HTTPBasicAuth(jira_user, jira_api_token),
                headers={"Accept": "application/json"},
                json={"body": comment},
                timeout=10,
            )
            try:
                data = resp.json()
            except Exception:
                data = {"error": "invalid_response", "raw": resp.text[:500]}
            if resp.status_code >= 300:
                logger.warning(
                    "Jira add comment failed: status=%s response=%s",
                    resp.status_code,
                    data,
                )
                return {
                    "status": "error",
                    "error": data.get("errorMessages") or data.get("errors") or data,
                }
            return {
                "status": "ok",
                "action": "add_comment",
                "issue_key": issue_key,
                "url": f"{base_url}/browse/{issue_key}",
            }
        return {"status": "error", "error": "unsupported jira action"}


def _as_adf(text: str) -> Dict[str, Any]:
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": text}]}
        ],
    }


def _map_priority(priority: Any) -> str | None:
    if not priority:
        return None
    mapping = {
        "p1": "Highest",
        "p2": "High",
        "p3": "Medium",
        "p4": "Low",
        "p5": "Lowest",
    }
    key = str(priority).strip().lower()
    return mapping.get(key)


def _find_transition_id(data: Dict[str, Any], desired_status: str) -> str | None:
    transitions = data.get("transitions") if isinstance(data, dict) else None
    if not transitions:
        return None
    desired = _normalize_status(desired_status)
    aliases = _status_aliases(desired)
    for transition in transitions:
        to_name = (
            (transition.get("to") or {}).get("name")
            if isinstance(transition, dict)
            else None
        )
        name = transition.get("name") if isinstance(transition, dict) else None
        candidate = _normalize_status(to_name or name or "")
        if candidate == desired:
            return str(transition.get("id"))
        if desired and candidate and (desired in candidate or candidate in desired):
            return str(transition.get("id"))
        if aliases and candidate and any(alias in candidate for alias in aliases):
            return str(transition.get("id"))
    return None


def _normalize_status(value: Any) -> str:
    text = str(value or "").strip().lower()
    return "".join(ch for ch in text if ch.isalnum())


def _status_aliases(normalized: str) -> list[str]:
    if not normalized:
        return []
    if normalized in {"inprogress", "progress"}:
        return ["progress", "start", "doing", "development"]
    if normalized in {"done", "completed", "resolved"}:
        return ["done", "complete", "resolved", "close"]
    if normalized in {"blocked"}:
        return ["block"]
    if normalized in {"inreview", "review"}:
        return ["review", "qa", "verify"]
    return []


def _transition_names(data: Dict[str, Any]) -> list[str]:
    transitions = data.get("transitions") if isinstance(data, dict) else None
    if not transitions:
        return []
    names: list[str] = []
    for transition in transitions:
        if not isinstance(transition, dict):
            continue
        to_name = (transition.get("to") or {}).get("name")
        name = transition.get("name")
        value = to_name or name
        if value:
            names.append(str(value))
    return names


class SlackTool:
    def execute(self, tool: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if tool == "slack:notify":
            token = settings.slack_bot_token
            channel = payload.get("channel")
            text = payload.get("text")
            blocks = payload.get("blocks")
            thread_ts = payload.get("thread_ts")
            if not token:
                return {"status": "error", "error": "missing slack bot token"}
            if not channel or not text:
                return {"status": "error", "error": "missing channel or text"}
            channel = str(channel)
            if channel.startswith("@"):
                channel = channel[1:]
            if channel.startswith(("U", "W")):
                resp = requests.post(
                    "https://slack.com/api/conversations.open",
                    headers={"Authorization": f"Bearer {token}"},
                    data={"users": channel},
                    timeout=10,
                )
                try:
                    data = resp.json()
                except Exception:
                    data = {"ok": False, "error": "invalid_response"}
                if not data.get("ok"):
                    logger.warning("Slack conversations.open failed: error=%s", data.get("error"))
                    return {"status": "error", "error": data.get("error", "unknown_error")}
                channel_id = (data.get("channel") or {}).get("id") or channel
                logger.info("Slack DM channel resolved: user=%s channel=%s", channel, channel_id)
                channel = channel_id
            body: Dict[str, Any] = {"channel": channel, "text": text}
            if blocks:
                sanitized = _sanitize_blocks(blocks)
                if sanitized:
                    body["blocks"] = sanitized
            if thread_ts:
                body["thread_ts"] = thread_ts
            resp = requests.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {token}"},
                json=body,
                timeout=10,
            )
            try:
                data = resp.json()
            except Exception:
                data = {"ok": False, "error": "invalid_response"}
            if not data.get("ok"):
                error = data.get("error", "unknown_error")
                if error == "invalid_blocks" and blocks:
                    try:
                        logger.warning(
                            "Slack postMessage invalid_blocks response=%s payload=%s",
                            data,
                            {**body, "blocks": "[redacted]"},
                        )
                    except Exception:
                        pass
                    logger.warning("Slack postMessage failed: invalid_blocks; retrying with sanitized blocks")
                    sanitized = _sanitize_blocks(blocks)
                    body = {"channel": channel, "text": text}
                    if sanitized:
                        body["blocks"] = sanitized
                    if thread_ts:
                        body["thread_ts"] = thread_ts
                    resp = requests.post(
                        "https://slack.com/api/chat.postMessage",
                        headers={"Authorization": f"Bearer {token}"},
                        json=body,
                        timeout=10,
                    )
                    try:
                        data = resp.json()
                    except Exception:
                        data = {"ok": False, "error": "invalid_response"}
                    if data.get("ok"):
                        return {
                            "status": "ok",
                            "action": "post_message",
                            "payload": payload,
                            "slack": data,
                        }
                    logger.warning("Slack postMessage sanitized retry failed: error=%s", data.get("error"))
                    logger.warning("Slack postMessage failed: invalid_blocks; retrying without blocks")
                    body = {"channel": channel, "text": text}
                    if thread_ts:
                        body["thread_ts"] = thread_ts
                    resp = requests.post(
                        "https://slack.com/api/chat.postMessage",
                        headers={"Authorization": f"Bearer {token}"},
                        json=body,
                        timeout=10,
                    )
                    try:
                        data = resp.json()
                    except Exception:
                        data = {"ok": False, "error": "invalid_response"}
                    if data.get("ok"):
                        return {
                            "status": "ok",
                            "action": "post_message",
                            "payload": payload,
                            "slack": data,
                        }
                    error = data.get("error", error)
                logger.warning("Slack postMessage failed: error=%s", error)
                return {"status": "error", "error": error}
            logger.info("Slack postMessage succeeded: channel=%s ts=%s", channel, data.get("ts"))
            return {"status": "ok", "action": "post_message", "payload": payload, "slack": data}
        if tool == "slack:thread":
            token = settings.slack_bot_token
            channel = payload.get("channel")
            thread_ts = payload.get("thread_ts")
            if not token:
                return {"status": "error", "error": "missing slack bot token"}
            if not channel or not thread_ts:
                return {"status": "error", "error": "missing channel or thread_ts"}
            resp = requests.get(
                "https://slack.com/api/conversations.replies",
                headers={"Authorization": f"Bearer {token}"},
                params={"channel": channel, "ts": thread_ts, "limit": 200},
                timeout=10,
            )
            try:
                data = resp.json()
            except Exception:
                data = {"ok": False, "error": "invalid_response"}
            if not data.get("ok"):
                return {"status": "error", "error": data.get("error", "unknown_error")}
            messages = data.get("messages") or []
            return {
                "status": "ok",
                "action": "thread_messages",
                "channel": channel,
                "thread_ts": thread_ts,
                "messages": messages,
            }
        return {"status": "error", "error": "unsupported slack action"}


def _sanitize_blocks(blocks: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
    sanitized: list[Dict[str, Any]] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "section":
            cleaned: Dict[str, Any] = {"type": "section"}
            text = block.get("text")
            if isinstance(text, dict):
                cleaned["text"] = _sanitize_text_object(text)
            fields = block.get("fields")
            if isinstance(fields, list):
                cleaned_fields = [_sanitize_text_object(f) for f in fields if isinstance(f, dict)]
                if cleaned_fields:
                    cleaned["fields"] = cleaned_fields
            accessory = block.get("accessory")
            if isinstance(accessory, dict):
                cleaned["accessory"] = _sanitize_element(accessory)
            sanitized.append(cleaned)
        elif btype == "actions":
            elements = block.get("elements")
            if isinstance(elements, list):
                cleaned_elements = [
                    _sanitize_element(e) for e in elements if isinstance(e, dict)
                ]
                cleaned_elements = [e for e in cleaned_elements if e]
                if cleaned_elements:
                    sanitized.append({"type": "actions", "elements": cleaned_elements})
    return sanitized


def _sanitize_text_object(text: Dict[str, Any]) -> Dict[str, Any]:
    ttype = text.get("type")
    if ttype not in {"mrkdwn", "plain_text"}:
        ttype = "mrkdwn"
    cleaned = {"type": ttype, "text": str(text.get("text") or "")}
    if ttype == "plain_text":
        cleaned["emoji"] = bool(text.get("emoji", True))
    else:
        cleaned["verbatim"] = bool(text.get("verbatim", False))
    return cleaned


def _sanitize_element(element: Dict[str, Any]) -> Dict[str, Any]:
    etype = element.get("type")
    if etype == "button":
        cleaned: Dict[str, Any] = {
            "type": "button",
            "text": _sanitize_text_object(element.get("text") or {"type": "plain_text", "text": "Action"}),
        }
        action_id = element.get("action_id")
        if action_id:
            cleaned["action_id"] = str(action_id)
        value = element.get("value")
        if value:
            cleaned["value"] = str(value)
        url = element.get("url")
        if url:
            cleaned["url"] = str(url)
        style = element.get("style")
        if style in {"primary", "danger"}:
            cleaned["style"] = style
        return cleaned
    return {}
