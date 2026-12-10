from fastapi import APIRouter

from src.router.v1.email_messages import router as email_message_router
from src.router.v1.mailboxes import router as mailbox_router
from src.router.v1.webhooks import router as webhook_router

router_v1 = APIRouter(prefix="/v1")
router_v1.include_router(mailbox_router)
router_v1.include_router(email_message_router)
router_v1.include_router(webhook_router)
