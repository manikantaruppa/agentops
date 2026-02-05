from __future__ import annotations

from pathlib import Path

from ..core.config import settings
from ..db.postgres import PostgresRunRepository
from ..orchestration.graph import Orchestrator
from ..schemas.policy import PolicyConfig


dsn = (
    f"dbname={settings.postgres_db} "
    f"user={settings.postgres_user} "
    f"password={settings.postgres_password} "
    f"host={settings.postgres_server} "
    f"port={settings.postgres_port}"
)
run_repository = PostgresRunRepository(dsn)
policy = PolicyConfig(**settings.policy_config) if settings.policy_config else PolicyConfig()
orchestrator = Orchestrator(run_repository, policy=policy)
