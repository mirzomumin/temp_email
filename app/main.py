import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.database import SessionLocal, engine, init_db
from app.domain.email.exceptions import (
    DomainNotAllowed,
    EmailProviderAuthenticationError,
    EmailProviderError,
    EmailProviderNotEnabled,
    EmailTooLarge,
    InvalidEmailPayload,
    InvalidMailboxAddress,
    InvalidMailboxToken,
    MailboxAlreadyExists,
    MailboxError,
    MailboxExpired,
    MailboxNotFound,
    MessageNotFound,
)
from app.routes import mailboxes, webhooks
from app.services.mailbox import MailboxService

logger = logging.getLogger(__name__)

# Most specific class wins (looked up along the exception's MRO).
_STATUS_CODES: dict[type[Exception], int] = {
    EmailProviderNotEnabled: status.HTTP_404_NOT_FOUND,
    EmailProviderAuthenticationError: status.HTTP_401_UNAUTHORIZED,
    EmailTooLarge: status.HTTP_413_CONTENT_TOO_LARGE,
    InvalidEmailPayload: status.HTTP_400_BAD_REQUEST,
    EmailProviderError: status.HTTP_400_BAD_REQUEST,
    MailboxNotFound: status.HTTP_404_NOT_FOUND,
    MessageNotFound: status.HTTP_404_NOT_FOUND,
    MailboxExpired: status.HTTP_410_GONE,
    MailboxAlreadyExists: status.HTTP_409_CONFLICT,
    InvalidMailboxToken: status.HTTP_401_UNAUTHORIZED,
    InvalidMailboxAddress: status.HTTP_422_UNPROCESSABLE_CONTENT,
    DomainNotAllowed: status.HTTP_422_UNPROCESSABLE_CONTENT,
    MailboxError: status.HTTP_400_BAD_REQUEST,
}


def _status_code_for(exc: Exception) -> int:
    for cls in type(exc).__mro__:
        if cls in _STATUS_CODES:
            return _STATUS_CODES[cls]
    return status.HTTP_500_INTERNAL_SERVER_ERROR


async def _handle_domain_error(request: Request, exc: Exception) -> JSONResponse:
    status_code = _status_code_for(exc)
    if isinstance(exc, EmailProviderAuthenticationError):
        # Log the reason, but don't tell the caller which check failed.
        logger.warning("Webhook authentication failed on %s: %s", request.url.path, exc)
        detail = "Webhook authentication failed"
    elif isinstance(exc, EmailProviderNotEnabled):
        detail = "Not Found"
    else:
        detail = str(exc) or exc.__class__.__name__
    return JSONResponse(status_code=status_code, content={"detail": detail})


async def _purge_expired_mailboxes(settings: Settings) -> None:
    while True:
        try:
            async with SessionLocal() as session:
                purged = await MailboxService(session, settings).purge_expired()
            if purged:
                logger.info("Purged %d expired mailbox(es)", purged)
        except Exception:
            logger.exception("Failed to purge expired mailboxes")
        await asyncio.sleep(settings.cleanup_interval_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    await init_db()
    cleanup_task = asyncio.create_task(_purge_expired_mailboxes(settings))
    logger.info(
        "Enabled inbound providers: %s", ", ".join(settings.enabled_email_providers)
    )
    try:
        yield
    finally:
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=logging.DEBUG if settings.debug else logging.INFO)

    app = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)
    app.add_exception_handler(EmailProviderError, _handle_domain_error)
    app.add_exception_handler(MailboxError, _handle_domain_error)

    app.include_router(mailboxes.router)
    app.include_router(webhooks.router)

    @app.get("/health", tags=["Health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
