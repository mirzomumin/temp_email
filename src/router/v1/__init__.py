from fastapi import APIRouter

from src.router.v1.webhooks import router as webhook_router

router_v1 = APIRouter(prefix="/v1")
router_v1.include_router(webhook_router)
