from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException
import requests
from requests.auth import HTTPBasicAuth
import psycopg2

from ...core.config import settings
from ...core.redis_client import get_redis_client


router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
def health() -> Dict[str, Any]:
    return {"status": "ok"}


@router.get("/slack")
def health_slack() -> Dict[str, Any]:
    if not settings.slack_bot_token:
        raise HTTPException(status_code=500, detail="slack bot token not configured")
    resp = requests.post(
        "https://slack.com/api/auth.test",
        headers={"Authorization": f"Bearer {settings.slack_bot_token}"},
        timeout=10,
    )
    data = resp.json()
    if not data.get("ok"):
        raise HTTPException(status_code=502, detail=data.get("error", "slack_auth_failed"))
    return {"status": "ok", "team": data.get("team"), "user": data.get("user")}


@router.get("/jira")
def health_jira() -> Dict[str, Any]:
    base_url = settings.jira_base_url.strip().rstrip("/")
    jira_user = settings.jira_user.strip()
    jira_api_token = settings.jira_api_token.strip()
    if not base_url or not jira_user or not jira_api_token:
        raise HTTPException(status_code=500, detail="jira credentials not configured")
    resp = requests.get(
        f"{base_url}/rest/api/3/myself",
        auth=HTTPBasicAuth(jira_user, jira_api_token),
        headers={"Accept": "application/json"},
        timeout=10,
    )
    if resp.status_code >= 300:
        fallback = requests.get(
            f"{base_url}/rest/api/3/serverInfo",
            auth=HTTPBasicAuth(jira_user, jira_api_token),
            headers={"Accept": "application/json"},
            timeout=10,
        )
        if fallback.status_code < 300:
            data = fallback.json()
            return {"status": "ok", "serverTitle": data.get("serverTitle")}
        detail = resp.text[:500] if resp.text else "jira_auth_failed"
        fallback_detail = fallback.text[:500] if fallback.text else "jira_fallback_failed"
        raise HTTPException(
            status_code=502,
            detail={
                "status": resp.status_code,
                "error": detail,
                "fallback_status": fallback.status_code,
                "fallback_error": fallback_detail,
            },
        )
    data = resp.json()
    return {"status": "ok", "accountId": data.get("accountId"), "displayName": data.get("displayName")}


@router.get("/redis")
def health_redis() -> Dict[str, Any]:
    client = get_redis_client()
    if not client:
        raise HTTPException(status_code=500, detail="redis not configured")
    return {"status": "ok"}


@router.get("/db")
def health_db() -> Dict[str, Any]:
    try:
        conn = psycopg2.connect(
            dbname=settings.postgres_db,
            user=settings.postgres_user,
            password=settings.postgres_password,
            host=settings.postgres_server,
            port=settings.postgres_port,
        )
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        conn.close()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"status": "ok"}
