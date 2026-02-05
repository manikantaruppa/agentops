import json
from pathlib import Path
from typing import Any, Dict

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILES = (BACKEND_DIR / ".env", BACKEND_DIR.parent / ".env")


class Settings(BaseSettings):
    environment: str = "dev"
    run_store_path: str = "backend/data/runs.db"
    postgres_server: str = "localhost"
    postgres_user: str = "postgres"
    postgres_password: str = ""
    postgres_db: str = "agenticops"
    postgres_port: int = 5432
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str = ""
    slack_signing_secret: str = ""
    slack_bot_token: str = ""
    slack_role_map: Dict[str, str] = {}
    slack_monitor_channel: str = ""
    slack_manager_user_id: str = ""
    slack_employee_user_id: str = ""
    slack_employee_user_id_secondary: str = ""
    slack_employee_name_primary: str = ""
    slack_employee_name_secondary: str = ""
    jira_base_url: str = ""
    jira_user: str = ""
    jira_api_token: str = ""
    jira_project_key: str = ""
    jira_issue_type: str = "Task"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_request_timeout: int = 20
    mcp_primary_enabled: bool = False
    mcp_primary_timeout: int = 10
    mcp_primary_strict: bool = False
    mcp_slack_url: str = ""
    mcp_jira_url: str = ""
    mcp_slack_transport: str = "sse"
    mcp_jira_transport: str = "streamable-http"
    policy_config: Dict[str, Any] = {}

    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
    )

    @field_validator("slack_role_map", mode="before")
    def _parse_slack_roles(cls, value: object) -> Dict[str, str]:
        if not value:
            return {}
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return {}
            if isinstance(parsed, dict):
                return parsed
        return {}

    @field_validator("policy_config", mode="before")
    def _parse_policy_config(cls, value: object) -> Dict[str, Any]:
        if not value:
            return {}
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return {}
            if isinstance(parsed, dict):
                return parsed
        return {}


settings = Settings()
