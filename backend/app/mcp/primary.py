from __future__ import annotations

from typing import Any, Callable, Dict, Iterable

import asyncio
import json
import ast
import logging
import re
import threading

import anyio

from mcp.client.session import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError

from ..core.config import settings

logger = logging.getLogger(__name__)


class RealMCPClient:
    def __init__(self) -> None:
        self.slack_url = settings.mcp_slack_url.strip()
        self.jira_url = settings.mcp_jira_url.strip()
        self.slack_transport = settings.mcp_slack_transport.strip().lower()
        self.jira_transport = settings.mcp_jira_transport.strip().lower()
        self.enabled = bool(settings.mcp_primary_enabled and (self.slack_url or self.jira_url))
        self._slack_tools: list[str] | None = None
        self._jira_tools: list[str] | None = None
        self._slack_tool_schemas: dict[str, Any] = {}
        self._jira_tool_schemas: dict[str, Any] = {}
        if not settings.mcp_primary_enabled:
            logger.info("MCP primary disabled via configuration")
        elif not self.enabled:
            logger.warning("MCP primary enabled but MCP Slack/Jira URLs are not set")
        else:
            logger.info(
                "MCP primary enabled: slack_url=%s jira_url=%s slack_transport=%s jira_transport=%s",
                self.slack_url or "unset",
                self.jira_url or "unset",
                self.slack_transport,
                self.jira_transport,
            )

    def execute(self, tool: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not self.enabled:
            return {"status": "error", "error": "mcp_primary_not_configured"}
        if tool.startswith("slack:"):
            return self._run_async(self._call_slack, payload)
        if tool.startswith("jira:"):
            return self._run_async(self._call_jira, tool, payload)
        return {"status": "error", "error": "mcp_primary_unsupported_tool"}

    def _run_async(
        self, fn: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Dict[str, Any]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return self._run_anyio(fn, *args, **kwargs)

        result: Dict[str, Any] = {"status": "error", "error": "mcp_primary_thread_failed"}
        error: dict[str, Exception] = {}

        def runner() -> None:
            try:
                outcome = self._run_anyio(fn, *args, **kwargs)
            except Exception as exc:
                error["exc"] = exc
                return
            result.update(outcome)

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()
        thread.join()
        if "exc" in error:
            logger.exception("MCP primary async execution failed")
            return {"status": "error", "error": "mcp_primary_thread_failed"}
        return result

    def _run_anyio(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        async def runner() -> Any:
            return await fn(*args, **kwargs)

        return anyio.run(runner)

    async def _call_slack(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not self.slack_url:
            return {"status": "error", "error": "mcp_primary_slack_url_missing"}
        channel = payload.get("channel")
        raw_text = payload.get("text")
        text = "" if raw_text is None else str(raw_text)
        if not channel or not text:
            return {"status": "error", "error": "missing channel or text"}
        channel = str(channel)
        await self._prefetch_tools(self.slack_url, self.slack_transport, tool_cache="slack")
        tool_name = self._pick_cached_tool(
            "slack",
            preferred="conversations_add_message",
            aliases=[
                "conversations_add_message",
                "slack_post_message",
                "post_message",
                "chat_postMessage",
                "slack_send_message",
            ],
            token_groups=[
                ["conversations", "add", "message"],
                ["slack", "post", "message"],
                ["slack", "send", "message"],
                ["post", "message"],
            ],
        )
        schema = self._slack_tool_schemas.get(tool_name or "", {})
        tool_name = tool_name or "conversations_add_message"
        tool_args = self._build_slack_args(payload, schema)
        if payload.get("blocks") and "blocks" not in (schema.get("properties") or {}):
            return {"status": "error", "error": "mcp_primary_blocks_unsupported"}
        result = await self._call_mcp_tool(
            self.slack_url,
            self.slack_transport,
            tool_name,
            tool_args,
            tool_cache="slack",
        )
        if result.get("status") != "ok":
            return result
        return {"status": "ok", "action": "post_message", "payload": payload, "mcp": result.get("result")}

    async def _call_jira(self, tool: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not self.jira_url:
            return {"status": "error", "error": "mcp_primary_jira_url_missing"}
        if tool == "jira:write":
            tool_name = "jira_create_issue"
            tool_args = self._build_jira_create_args(payload)
            aliases = ["jira_create_issue", "create_issue", "jira_create_ticket", "create_ticket"]
            token_groups = [["jira", "create", "issue"], ["jira", "create", "ticket"], ["create", "issue"]]
        elif tool == "jira:read":
            tool_name = "jira_get_issue"
            issue_key = payload.get("key")
            if not issue_key:
                return {"status": "error", "error": "missing issue key"}
            tool_args = {"issue_key": issue_key}
            aliases = ["jira_get_issue", "jira_read_issue", "get_issue", "read_issue"]
            token_groups = [["jira", "get", "issue"], ["jira", "read", "issue"], ["get", "issue"]]
        elif tool == "jira:update":
            issue_key = payload.get("issue_key") or payload.get("key")
            desired_status = payload.get("status")
            if not issue_key:
                return {"status": "error", "error": "missing issue key"}
            if not desired_status:
                return {"status": "error", "error": "missing status"}
            transitions_result = await self._call_mcp_tool(
                self.jira_url,
                self.jira_transport,
                "jira_get_transitions",
                {"issue_key": issue_key},
                tool_cache="jira",
                aliases=["jira_get_transitions", "get_transitions", "transitions"],
                token_groups=[["jira", "get", "transitions"], ["get", "transitions"]],
            )
            if transitions_result.get("status") != "ok":
                return transitions_result
            if not self._extract_transitions(transitions_result.get("result", {})):
                raw_preview = str(transitions_result.get("result"))[:500]
                return {
                    "status": "error",
                    "error": "jira_transition_lookup_failed",
                    "error_detail": {"raw": raw_preview},
                }
            transition_id = self._extract_transition_id(
                transitions_result.get("result", {}), desired_status
            )
            if not transition_id:
                transition_names = self._extract_transition_names(
                    transitions_result.get("result", {})
                )
                return {
                    "status": "error",
                    "error": "jira_transition_not_found",
                    "error_detail": {"transitions": transition_names},
                }
            tool_name = "jira_transition_issue"
            tool_args = {"issue_key": issue_key, "transition_id": transition_id}
            aliases = ["jira_transition_issue", "transition_issue", "jira_transition"]
            token_groups = [["jira", "transition", "issue"], ["transition", "issue"]]
        else:
            return {"status": "error", "error": "mcp_primary_unsupported_tool"}
        result = await self._call_mcp_tool(
            self.jira_url,
            self.jira_transport,
            tool_name,
            tool_args,
            tool_cache="jira",
            aliases=aliases,
            token_groups=token_groups,
        )
        if result.get("status") != "ok":
            return result
        issue_key = self._extract_issue_key(result.get("result", {}))
        response: Dict[str, Any] = {
            "status": "ok",
            "action": tool_name,
            "issue_key": issue_key,
            "summary": payload.get("summary"),
            "url": f"{settings.jira_base_url.rstrip('/')}/browse/{issue_key}" if issue_key else "",
            "mcp": result.get("result"),
        }
        if tool == "jira:update":
            response["status_update"] = payload.get("status")
        return response

    async def _call_mcp_tool(
        self,
        url: str,
        transport: str,
        name: str,
        arguments: Dict[str, Any],
        *,
        tool_cache: str | None = None,
        aliases: Iterable[str] | None = None,
        token_groups: Iterable[Iterable[str]] | None = None,
    ) -> Dict[str, Any]:
        try:
            if transport == "streamable-http":
                client_cm = streamable_http_client(url)
            elif transport == "sse":
                client_cm = sse_client(url)
            else:
                return {"status": "error", "error": f"mcp_primary_invalid_transport:{transport}"}
            async with client_cm as (read_stream, write_stream, *_):
                async with ClientSession(read_stream, write_stream) as session:
                    await self._await_with_timeout(session.initialize())
                    tool_name, available = await self._resolve_tool_name(
                        session,
                        name,
                        tool_cache=tool_cache,
                        aliases=aliases,
                        token_groups=token_groups,
                    )
                    if not tool_name:
                        return {
                            "status": "error",
                            "error": "mcp_primary_tool_not_found",
                            "available_tools": available,
                        }
                    result = await self._await_with_timeout(session.call_tool(tool_name, arguments))
        except McpError as exc:
            logger.exception("MCP primary tool error: tool=%s url=%s", name, url)
            return {"status": "error", "error": str(exc), "error_detail": {"exception": str(exc)}}
        except Exception as exc:
            logger.exception("MCP primary call failed: tool=%s url=%s", name, url)
            return {"status": "error", "error": "mcp_primary_call_failed"}
        if result.isError:
            logger.warning(
                "MCP primary tool error: tool=%s detail=%s",
                name,
                result.structuredContent or result.content,
            )
            detail = result.structuredContent or result.content
            return {
                "status": "error",
                "error": "mcp_primary_tool_error",
                "error_detail": {"detail": detail},
            }
        return {"status": "ok", "result": result.structuredContent or result.content}

    async def _await_with_timeout(self, coro: Any) -> Any:
        timeout = settings.mcp_primary_timeout
        if timeout and timeout > 0:
            return await asyncio.wait_for(coro, timeout=timeout)
        return await coro

    async def _resolve_tool_name(
        self,
        session: ClientSession,
        desired_name: str,
        *,
        tool_cache: str | None,
        aliases: Iterable[str] | None,
        token_groups: Iterable[Iterable[str]] | None,
    ) -> tuple[str | None, list[str]]:
        if tool_cache == "slack":
            cached = self._slack_tools
        elif tool_cache == "jira":
            cached = self._jira_tools
        else:
            cached = None

        tools = cached or await self._fetch_tools(session, tool_cache)
        if not tools:
            return desired_name, []
        if desired_name in tools:
            return desired_name, tools
        if aliases:
            for alias in aliases:
                if alias in tools:
                    return alias, tools
        if token_groups:
            resolved = self._match_tool_tokens(tools, token_groups)
            if resolved:
                return resolved, tools
        logger.warning(
            "MCP primary tool not found: desired=%s cache=%s tools=%s",
            desired_name,
            tool_cache or "none",
            tools,
        )
        return None, tools

    async def _fetch_tools(
        self, session: ClientSession, tool_cache: str | None
    ) -> list[str]:
        try:
            result = await self._await_with_timeout(session.list_tools())
        except Exception:
            logger.exception("MCP primary list_tools failed: cache=%s", tool_cache or "none")
            return []
        tools = [tool.name for tool in result.tools]
        schemas = {tool.name: tool.inputSchema for tool in result.tools}
        if tool_cache == "slack":
            self._slack_tools = tools
            self._slack_tool_schemas = schemas
            for tool_name, schema in schemas.items():
                logger.info("Slack MCP tool schema: tool=%s schema=%s", tool_name, schema)
        elif tool_cache == "jira":
            self._jira_tools = tools
            self._jira_tool_schemas = schemas
            for tool_name, schema in schemas.items():
                logger.info("Jira MCP tool schema: tool=%s schema=%s", tool_name, schema)
        logger.info(
            "MCP primary tool cache populated: cache=%s count=%s",
            tool_cache or "none",
            len(tools),
        )
        return tools

    async def _prefetch_tools(self, url: str, transport: str, tool_cache: str) -> None:
        if tool_cache == "slack" and self._slack_tools:
            return
        if tool_cache == "jira" and self._jira_tools:
            return
        try:
            if transport == "streamable-http":
                client_cm = streamable_http_client(url)
            elif transport == "sse":
                client_cm = sse_client(url)
            else:
                return
            async with client_cm as (read_stream, write_stream, *_):
                async with ClientSession(read_stream, write_stream) as session:
                    await self._await_with_timeout(session.initialize())
                    await self._fetch_tools(session, tool_cache)
        except Exception:
            logger.exception("MCP primary prefetch tools failed: cache=%s", tool_cache)

    def _pick_cached_tool(
        self,
        cache: str,
        *,
        preferred: str,
        aliases: Iterable[str],
        token_groups: Iterable[Iterable[str]],
    ) -> str | None:
        if cache == "slack":
            tools = self._slack_tools or []
        else:
            tools = self._jira_tools or []
        if preferred in tools:
            return preferred
        for alias in aliases:
            if alias in tools:
                return alias
        resolved = self._match_tool_tokens(tools, token_groups)
        return resolved

    def _build_slack_args(self, payload: Dict[str, Any], schema: Any) -> Dict[str, Any]:
        channel = payload.get("channel")
        text = payload.get("text")
        blocks = payload.get("blocks")
        thread_ts = payload.get("thread_ts")
        if not isinstance(text, str):
            text = "" if text is None else str(text)

        props = {}
        if isinstance(schema, dict):
            props = schema.get("properties", {}) or {}

        args: Dict[str, Any] = {}
        if "channel_id" in props:
            args["channel_id"] = channel
        elif "channel" in props:
            args["channel"] = channel
        else:
            args["channel_id"] = channel

        if "payload" in props:
            args["payload"] = text
            content_type = props.get("content_type", {}).get("default") if isinstance(props.get("content_type"), dict) else None
            args["content_type"] = content_type or "text/markdown"
        elif "text" in props:
            args["text"] = text
        elif "message" in props:
            message_schema = props.get("message") or {}
            message_type = message_schema.get("type")
            if message_type == "string":
                args["message"] = text
            elif message_type == "object":
                message_props = message_schema.get("properties", {}) or {}
                message: Dict[str, Any] = {}
                if "text" in message_props:
                    message["text"] = text
                else:
                    message["text"] = text
                if blocks and "blocks" in message_props:
                    message["blocks"] = blocks
                args["message"] = message
            else:
                args["message"] = text
        else:
            args["text"] = text

        if blocks and "blocks" in props:
            args["blocks"] = blocks
        if thread_ts and "thread_ts" in props:
            args["thread_ts"] = thread_ts

        return args

    def _match_tool_tokens(
        self, tools: Iterable[str], token_groups: Iterable[Iterable[str]]
    ) -> str | None:
        normalized = [(tool, tool.lower()) for tool in tools]
        for group in token_groups:
            tokens = [token.lower() for token in group]
            for tool, lower in normalized:
                if all(token in lower for token in tokens):
                    return tool
        return None

    def _build_jira_create_args(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        summary = str(payload.get("summary") or "Untitled Issue")
        description = str(payload.get("source") or summary)
        priority = payload.get("priority")
        args: Dict[str, Any] = {
            "project_key": str(settings.jira_project_key),
            "summary": summary,
            "description": description,
            "issue_type": str(settings.jira_issue_type),
        }
        if priority:
            mapped = self._map_jira_priority(priority)
            if mapped:
                args["additional_fields"] = {"priority": {"name": mapped}}
        return args

    def _extract_issue_key(self, result: Any) -> str:
        if isinstance(result, dict):
            for key in ("key", "issue_key", "issueKey", "idOrKey"):
                value = result.get(key)
                if isinstance(value, str) and value:
                    return value
            for nested_key in ("issue", "data", "result"):
                nested = result.get(nested_key)
                if nested:
                    extracted = self._extract_issue_key(nested)
                    if extracted:
                        return extracted
            for nested_key in ("url", "self"):
                value = result.get(nested_key)
                if isinstance(value, str):
                    extracted = self._extract_issue_key(value)
                    if extracted:
                        return extracted
        if isinstance(result, list):
            for item in result:
                extracted = self._extract_issue_key(item)
                if extracted:
                    return extracted
        if isinstance(result, str):
            return self._extract_issue_key_from_text(result)
        text = getattr(result, "text", None)
        if isinstance(text, str):
            return self._extract_issue_key_from_text(text)
        return ""

    def _extract_issue_key_from_text(self, text: str) -> str:
        match = re.search(r"\b[A-Z][A-Z0-9]+-\d+\b", text)
        return match.group(0) if match else ""

    @staticmethod
    def _extract_transition_id(result: Any, desired_status: Any) -> str | None:
        desired = RealMCPClient._normalize_status(desired_status)
        transitions = RealMCPClient._extract_transitions(result)
        if transitions:
            aliases = RealMCPClient._status_aliases(desired)
            for transition in transitions:
                if not isinstance(transition, dict):
                    continue
                to_name = (transition.get("to") or {}).get("name")
                name = transition.get("name")
                candidate = RealMCPClient._normalize_status(to_name or name or "")
                if candidate == desired:
                    return str(transition.get("id"))
                if desired and candidate and (desired in candidate or candidate in desired):
                    return str(transition.get("id"))
                if aliases and candidate and any(alias in candidate for alias in aliases):
                    return str(transition.get("id"))
        return None

    @staticmethod
    def _normalize_status(value: Any) -> str:
        text = str(value or "").strip().lower()
        return "".join(ch for ch in text if ch.isalnum())

    @staticmethod
    def _extract_transitions(result: Any) -> list[dict]:
        if isinstance(result, str):
            return RealMCPClient._extract_transitions_from_text(result)
        if isinstance(result, dict):
            transitions = result.get("transitions")
            if isinstance(transitions, list):
                return transitions
            nested = result.get("result")
            if isinstance(nested, dict):
                return RealMCPClient._extract_transitions(nested)
            if isinstance(nested, list):
                return RealMCPClient._extract_transitions(nested)
            if isinstance(nested, str):
                return RealMCPClient._extract_transitions_from_text(nested)
        if isinstance(result, list):
            transitions: list[dict] = []
            for item in result:
                if isinstance(item, dict):
                    if "transitions" in item:
                        extracted = RealMCPClient._extract_transitions(item)
                        if extracted:
                            transitions.extend(extracted)
                    else:
                        transitions.append(item)
                else:
                    text = getattr(item, "text", None)
                    if isinstance(text, str):
                        transitions.extend(RealMCPClient._extract_transitions_from_text(text))
            return transitions
        text = getattr(result, "text", None)
        if isinstance(text, str):
            return RealMCPClient._extract_transitions_from_text(text)
        return []

    @staticmethod
    def _extract_transitions_from_text(text: str) -> list[dict]:
        try:
            data = json.loads(text)
        except Exception:
            data = None
        if data is None:
            try:
                data = ast.literal_eval(text)
            except Exception:
                data = None
        if data is None:
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            if not lines:
                return []
            header = lines[0].lower().split(",")
            if "id" in header and "name" in header:
                idx_id = header.index("id")
                idx_name = header.index("name")
                idx_to = header.index("to") if "to" in header else None
                transitions: list[dict] = []
                for line in lines[1:]:
                    parts = [part.strip() for part in line.split(",")]
                    if len(parts) <= max(idx_id, idx_name):
                        continue
                    entry: dict = {
                        "id": parts[idx_id],
                        "name": parts[idx_name],
                    }
                    if idx_to is not None and len(parts) > idx_to:
                        entry["to"] = {"name": parts[idx_to]}
                    transitions.append(entry)
                return transitions
            return []
        if isinstance(data, dict):
            transitions = data.get("transitions")
            if isinstance(transitions, list):
                return transitions
            nested = data.get("result")
            if isinstance(nested, list):
                return [item for item in nested if isinstance(item, dict)]
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        return []

    @staticmethod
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

    @staticmethod
    def _extract_transition_names(result: Any) -> list[str]:
        transitions = RealMCPClient._extract_transitions(result)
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

    def _map_jira_priority(self, priority: Any) -> str | None:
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
        return mapping.get(key, str(priority).strip())
