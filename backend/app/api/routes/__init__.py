from fastapi import APIRouter

from .health import router as health_router
from .mcp import router as mcp_router
from .audit import router as audit_router
from .events import router as events_router
from .policy import router as policy_router
from .runs import router as runs_router
from .slack import router as slack_router


api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(mcp_router)
api_router.include_router(audit_router)
api_router.include_router(events_router)
api_router.include_router(policy_router)
api_router.include_router(runs_router)
api_router.include_router(slack_router)
