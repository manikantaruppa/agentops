from __future__ import annotations

from typing import Any, Dict

import logging

from fastapi import APIRouter, HTTPException

from ...mcp import server


router = APIRouter(prefix="/mcp", tags=["mcp"])
logger = logging.getLogger(__name__)


@router.post("/execute")
def mcp_execute(body: Dict[str, Any]) -> Dict[str, Any]:
    tool = body.get("tool")
    payload = body.get("payload")
    if not tool or not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="tool and payload are required")
    logger.info("MCP server execute: tool=%s", tool)
    return server.execute(tool, payload)
