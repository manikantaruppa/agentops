from __future__ import annotations

from typing import Any, Dict

import logging

from ..core.config import settings
from .primary import RealMCPClient
from .tools import JiraTool, SlackTool


logger = logging.getLogger(__name__)


class LocalToolClient:
    def __init__(self) -> None:
        self._tools = {
            "jira:write": JiraTool(),
            "jira:read": JiraTool(),
            "jira:update": JiraTool(),
            "jira:comment": JiraTool(),
            "slack:notify": SlackTool(),
            "slack:thread": SlackTool(),
        }

    def execute(self, tool: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        handler = self._tools.get(tool)
        if not handler:
            return {"tool": tool, "payload": payload, "status": "error", "error": "unknown tool"}
        return handler.execute(tool, payload)


class MCPClient:
    def __init__(self) -> None:
        self._primary = RealMCPClient()
        self._fallback = LocalToolClient()

    def execute(self, tool: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if tool == "slack:thread":
            logger.info("MCP primary skipped for slack:thread; using local Slack API")
            fallback = self._fallback.execute(tool, payload)
            fallback["provider"] = "fallback"
            return fallback
        if tool == "jira:write":
            logger.info("MCP primary skipped for jira:write; using direct Jira REST")
            fallback = self._fallback.execute(tool, payload)
            fallback["provider"] = "fallback"
            return fallback
        if tool == "jira:update":
            logger.info("MCP primary skipped for jira:update; using direct Jira REST")
            fallback = self._fallback.execute(tool, payload)
            fallback["provider"] = "fallback"
            return fallback
        if tool == "jira:read":
            logger.info("MCP primary skipped for jira:read; using direct Jira REST")
            fallback = self._fallback.execute(tool, payload)
            fallback["provider"] = "fallback"
            return fallback
        if tool == "jira:comment":
            logger.info("MCP primary skipped for jira:comment; using direct Jira REST")
            fallback = self._fallback.execute(tool, payload)
            fallback["provider"] = "fallback"
            return fallback
        if settings.mcp_primary_enabled and not self._primary.enabled:
            logger.warning(
                "MCP primary enabled but not configured; tool=%s slack_url=%s jira_url=%s",
                tool,
                settings.mcp_slack_url or "unset",
                settings.mcp_jira_url or "unset",
            )
            if settings.mcp_primary_strict:
                return {"status": "error", "error": "mcp_primary_not_configured", "provider": "mcp"}
        if self._primary.enabled:
            logger.info("MCP primary enabled; attempting primary call: tool=%s", tool)
            try:
                result = self._primary.execute(tool, payload)
            except Exception as exc:
                logger.exception("Primary MCP client failed; falling back: tool=%s", tool)
                if settings.mcp_primary_strict:
                    return {"status": "error", "error": "mcp_primary_exception", "provider": "mcp"}
                logger.info("MCP fallback (local tools) engaged: tool=%s", tool)
                fallback = self._fallback.execute(tool, payload)
                fallback["provider"] = "fallback"
                return fallback
            if result.get("status") == "ok":
                result["provider"] = "mcp"
                logger.info("MCP primary succeeded: tool=%s", tool)
                return result
            if result.get("error") == "mcp_primary_blocks_unsupported":
                logger.warning(
                    "MCP primary does not support blocks; using fallback for slack notify: tool=%s",
                    tool,
                )
                fallback = self._fallback.execute(tool, payload)
                fallback["provider"] = "fallback"
                return fallback
            logger.warning(
                "Primary MCP client returned error; falling back: tool=%s error=%s",
                tool,
                result.get("error"),
            )
            if settings.mcp_primary_strict:
                result["provider"] = "mcp"
                return result
            logger.info("MCP fallback (local tools) engaged: tool=%s", tool)
            fallback = self._fallback.execute(tool, payload)
            if fallback.get("status") != "ok" and result.get("error_detail"):
                fallback["error_detail"] = result.get("error_detail")
            fallback["provider"] = "fallback"
            return fallback
        logger.info(
            "MCP primary disabled; using fallback local tools: tool=%s primary_enabled=%s",
            tool,
            settings.mcp_primary_enabled,
        )
        fallback = self._fallback.execute(tool, payload)
        fallback["provider"] = "fallback"
        return fallback
