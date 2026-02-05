from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db.memory import InMemoryRunRepository
from app.orchestration.graph import Orchestrator
from app.schemas.policy import PolicyConfig


class FakeMCPClient:
    def __init__(self, fail_tools: Iterable[str] | None = None) -> None:
        self.fail_tools = set(fail_tools or [])

    def execute(self, tool: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if tool in self.fail_tools:
            return {"status": "error", "error": "simulated_failure", "provider": "fake"}
        if tool == "jira:write":
            return {
                "status": "ok",
                "issue_key": "KAN-100",
                "url": "http://example.local/browse/KAN-100",
                "provider": "fake",
            }
        if tool == "jira:update":
            issue_key = payload.get("issue_key") or "KAN-100"
            status_update = payload.get("status") or "In Progress"
            return {
                "status": "ok",
                "issue_key": issue_key,
                "status_update": status_update,
                "url": f"http://example.local/browse/{issue_key}",
                "provider": "fake",
            }
        if tool == "jira:read":
            issue_key = payload.get("key") or "KAN-100"
            return {
                "status": "ok",
                "issue_key": issue_key,
                "status_update": "In Progress",
                "url": f"http://example.local/browse/{issue_key}",
                "result": {"status": "In Progress", "url": f"http://example.local/browse/{issue_key}"},
                "provider": "fake",
            }
        if tool == "slack:notify":
            return {"status": "ok", "provider": "fake"}
        return {"status": "error", "error": "unsupported_tool", "provider": "fake"}


def _assert(condition: bool, message: str, failures: List[str]) -> None:
    if not condition:
        failures.append(message)


def run_acceptance() -> Tuple[bool, List[str]]:
    failures: List[str] = []

    repo = InMemoryRunRepository()
    orchestrator = Orchestrator(repo)
    orchestrator.mcp = FakeMCPClient()

    run = orchestrator.start(
        user_id="slack:U123",
        text="Create a Jira ticket for login failures in EU, P1",
        source="slack",
    )
    _assert(run.status.value == "awaiting_approval", "create requires approval", failures)
    run = orchestrator.resume(run.run_id, decision="approve", actor_id="slack:lead", reason="ok")
    _assert(run.status.value == "completed", "create completes after approval", failures)
    _assert(len(run.tool_calls) >= 1, "create triggers tool call", failures)
    _assert("cost_total" in run.data, "cost_total set on run", failures)

    run = orchestrator.start(
        user_id="slack:U123",
        text="KAN-27 working on it",
        source="slack",
    )
    _assert(run.status.value == "awaiting_approval", "update_status requires approval", failures)
    run = orchestrator.resume(run.run_id, decision="approve", actor_id="slack:lead", reason="ok")
    _assert(run.status.value == "completed", "update_status completes after approval", failures)
    state = run.data.get("orchestration_state", {})
    _assert(state.get("status_update") == "In Progress", "status_update inferred", failures)

    run = orchestrator.start(
        user_id="slack:U123",
        text="KAN-27 status",
        source="slack",
    )
    _assert(run.status.value == "completed", "read_status auto-approves", failures)

    policy = PolicyConfig(deny_tool_scopes=["jira:update"])
    repo_block = InMemoryRunRepository()
    orchestrator_block = Orchestrator(repo_block, policy=policy)
    orchestrator_block.mcp = FakeMCPClient()
    run = orchestrator_block.start(
        user_id="slack:U123",
        text="KAN-27 working on it",
        source="slack",
    )
    _assert(run.status.value == "rejected", "policy deny blocks update", failures)

    repo_fail = InMemoryRunRepository()
    orchestrator_fail = Orchestrator(repo_fail)
    orchestrator_fail.mcp = FakeMCPClient(fail_tools=["jira:update"])
    run = orchestrator_fail.start(
        user_id="slack:U123",
        text="KAN-27 working on it",
        source="slack",
    )
    run = orchestrator_fail.resume(run.run_id, decision="approve", actor_id="slack:lead", reason="ok")
    _assert(run.status.value == "failed", "failed tool triggers failure", failures)

    return (len(failures) == 0, failures)


if __name__ == "__main__":
    ok, failures = run_acceptance()
    if ok:
        print("Phase 1 acceptance: PASS")
        sys.exit(0)
    print("Phase 1 acceptance: FAIL")
    for failure in failures:
        print(f"- {failure}")
    sys.exit(1)
