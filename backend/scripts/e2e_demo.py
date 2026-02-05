from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db.memory import InMemoryRunRepository
from app.orchestration.graph import Orchestrator


def run_demo() -> None:
    repo = InMemoryRunRepository()
    orchestrator = Orchestrator(repo)

    print("Starting run...")
    run = orchestrator.start(
        user_id="slack:U123",
        text="Create a Jira ticket for login failures in EU, P1",
        source="slack",
    )
    print(f"run_id={run.run_id} status={run.status} node={run.current_node}")

    if run.status.value == "awaiting_approval":
        print("Approving run...")
        run = orchestrator.resume(run.run_id, decision="approve", actor_id="slack:lead", reason="ok")

    print(f"final_status={run.status}")
    print(f"messages={len(run.messages)} tool_calls={len(run.tool_calls)}")
    if run.tool_calls:
        print(f"tool_result={run.tool_calls[-1].output}")


if __name__ == "__main__":
    run_demo()
