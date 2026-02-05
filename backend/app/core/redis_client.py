from __future__ import annotations

from typing import Any

import logging

import redis

from .config import settings


logger = logging.getLogger(__name__)


def get_redis_client() -> redis.Redis | None:
    if not settings.redis_host or not settings.redis_port:
        return None
    try:
        client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            password=settings.redis_password or None,
            decode_responses=True,
        )
        client.ping()
        return client
    except Exception:
        logger.exception("Redis connection failed")
        return None


def redis_get_json(client: redis.Redis, key: str) -> Any | None:
    raw = client.get(key)
    if not raw:
        return None
    try:
        import json

        return json.loads(raw)
    except Exception:
        return None


def redis_set_json(client: redis.Redis, key: str, value: Any, ttl_seconds: int) -> None:
    try:
        import json
        from datetime import datetime

        def _default(obj: Any) -> str:
            if isinstance(obj, datetime):
                return obj.isoformat()
            return str(obj)

        client.setex(key, ttl_seconds, json.dumps(value, default=_default))
    except Exception:
        logger.exception("Redis set failed: key=%s", key)
