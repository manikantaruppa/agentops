from __future__ import annotations

from typing import Callable, Dict

from .types import OrchestrationState


AgentHandler = Callable[[OrchestrationState], OrchestrationState]


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: Dict[str, AgentHandler] = {}

    def register(self, name: str, handler: AgentHandler) -> None:
        self._agents[name] = handler

    def get(self, name: str) -> AgentHandler | None:
        return self._agents.get(name)

    def list(self) -> list[str]:
        return sorted(self._agents.keys())
