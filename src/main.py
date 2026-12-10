from fastapi import FastAPI

from src.router import router as api_router

# async def purge_expired_mailboxes() -> None:
#     while True:
#         try:
#             async with AsyncSessionLocal() as db:
#                 purged = await MailboxService.purge_expired(db)
#             if purged:
#                 logger.info("Purged %d expired mailbox(es)", purged)
#         except Exception:
#             logger.exception("Failed to purge expired mailboxes")
#         await asyncio.sleep(settings.MAILBOX_CLEANUP_INTERVAL_SECONDS)


# @asynccontextmanager
# async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
#     cleanup_task = asyncio.create_task(purge_expired_mailboxes())
#     try:
#         yield
#     finally:
#         cleanup_task.cancel()
#         with suppress(asyncio.CancelledError):
#             await cleanup_task
#         await engine.dispose()


app = FastAPI(title="Temp Email")
app.include_router(api_router)
