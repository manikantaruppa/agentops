from __future__ import annotations

from typing import Any, Dict

from .client import LocalToolClient


_local_tools = LocalToolClient()


def execute(tool: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return _local_tools.execute(tool, payload)
