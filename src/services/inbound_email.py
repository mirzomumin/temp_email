"""Orchestrates inbound webhooks: authenticate, parse, normalize, deliver.

Every flow authenticates the request *before* parsing its payload, hands the
typed payload to the provider (which returns ``IncomingEmail`` objects) and
delivers those through the provider-agnostic ``IncomingEmailProcessor``.

Unknown or expired recipients still get a 2xx response (``accepted: false``)
so providers don't keep retrying mail that can never be delivered.
"""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.domain.email.entities import DeliveryStatus, IncomingEmail
from src.domain.email.exceptions import (
    EmailProviderAuthenticationError,
    EmailTooLarge,
    InvalidEmailPayload,
)
from src.infrastructure.email.processor import IncomingEmailProcessor
from src.infrastructure.email.providers import (
    AwsSesEmailProvider,
    CloudflareEmailPayload,
    CloudflareEmailProvider,
    CloudflareWebhookAuthenticator,
    MailgunEmailProvider,
    MailgunInboundPayload,
    MailgunSignatureVerifier,
    SesNotification,
    SnsMessageVerifier,
)
from src.schemas.webhook import DeliveryResult, WebhookResponse

logger = logging.getLogger(__name__)

# JSON envelopes carry base64 MIME (4/3 overhead) plus some metadata.
ENVELOPE_OVERHEAD_BYTES = 64 * 1024


@contextmanager
def provider_errors(provider: str) -> Iterator[None]:
    """Translate provider-neutral domain errors into HTTP errors."""
    try:
        yield
    except EmailProviderAuthenticationError as exc:
        # Log the reason, but don't tell the caller which check failed.
        logger.warning("%s webhook authentication failed: %s", provider, exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Webhook authentication failed",
        ) from exc
    except EmailTooLarge as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except InvalidEmailPayload as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


def envelope_limit() -> int:
    return settings.MAX_EMAIL_SIZE_BYTES * 4 // 3 + ENVELOPE_OVERHEAD_BYTES


def check_content_length(request: Request, max_bytes: int) -> None:
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > max_bytes:
        raise EmailTooLarge(f"Request exceeds {max_bytes} bytes")


async def read_body(request: Request, max_bytes: int) -> bytes:
    """Read the body without ever buffering more than ``max_bytes``."""
    check_content_length(request, max_bytes)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > max_bytes:
            raise EmailTooLarge(f"Request exceeds {max_bytes} bytes")
    return bytes(body)


def parse_json_object(data: str | bytes) -> dict[str, Any]:
    try:
        value = json.loads(data)
    except ValueError as exc:
        raise InvalidEmailPayload("Body is not valid JSON") from exc
    if not isinstance(value, dict):
        raise InvalidEmailPayload("Expected a JSON object")
    return value


class InboundEmailService:
    @staticmethod
    async def deliver(emails: list[IncomingEmail], db: AsyncSession) -> WebhookResponse:
        processor = IncomingEmailProcessor(db)
        deliveries = [
            DeliveryResult(
                recipient=email.recipient, status=await processor.process(email)
            )
            for email in emails
        ]
        delivered = (DeliveryStatus.ACCEPTED, DeliveryStatus.DUPLICATE)
        return WebhookResponse(
            status="processed",
            accepted=any(delivery.status in delivered for delivery in deliveries),
            deliveries=deliveries,
        )

    @staticmethod
    async def receive_cloudflare(
        request: Request,
        authorization: str | None,
        authenticator: CloudflareWebhookAuthenticator,
        provider: CloudflareEmailProvider,
        db: AsyncSession,
    ) -> WebhookResponse:
        with provider_errors("Cloudflare"):
            authenticator.verify(authorization)

            body = await read_body(request, envelope_limit())
            payload = CloudflareEmailPayload.from_json(parse_json_object(body))
            emails = await provider.receive(payload)

        return await InboundEmailService.deliver(emails, db)

    @staticmethod
    async def receive_aws_ses(
        request: Request,
        verifier: SnsMessageVerifier,
        provider: AwsSesEmailProvider,
        db: AsyncSession,
    ) -> WebhookResponse:
        with provider_errors("AWS SES"):
            # SNS posts JSON with Content-Type: text/plain, so parse it manually.
            body = await read_body(request, envelope_limit())
            envelope = parse_json_object(body)
            await verifier.verify(envelope)

            match envelope.get("Type"):
                case "SubscriptionConfirmation":
                    if not settings.AWS_SNS_AUTO_CONFIRM_SUBSCRIPTIONS:
                        logger.warning(
                            "SNS subscription needs manual confirmation: %s",
                            envelope.get("SubscribeURL"),
                        )
                        return WebhookResponse(status="ignored", accepted=False)
                    await verifier.confirm_subscription(envelope)
                    return WebhookResponse(
                        status="subscription_confirmed", accepted=True
                    )
                case "UnsubscribeConfirmation":
                    return WebhookResponse(status="ignored", accepted=False)

            message = parse_json_object(str(envelope.get("Message", "")))
            if SesNotification.is_setup_notification(message):
                return WebhookResponse(status="ignored", accepted=False)

            notification = SesNotification.from_payload(message)
            emails = await provider.receive(notification)

        return await InboundEmailService.deliver(emails, db)

    @staticmethod
    async def receive_mailgun(
        request: Request,
        verifier: MailgunSignatureVerifier,
        provider: MailgunEmailProvider,
        db: AsyncSession,
    ) -> WebhookResponse:
        # Multipart uploads are spooled while parsing: insist on a declared size.
        if request.headers.get("content-length") is None:
            raise HTTPException(
                status_code=status.HTTP_411_LENGTH_REQUIRED,
                detail="Content-Length required",
            )

        with provider_errors("Mailgun"):
            check_content_length(request, envelope_limit())
            async with request.form(
                max_part_size=settings.MAX_EMAIL_SIZE_BYTES
            ) as form:
                # The signature is part of the form: verify it before reading
                # any other field.
                verifier.verify(form)
                payload = MailgunInboundPayload.from_form(form)
            emails = await provider.receive(payload)

        return await InboundEmailService.deliver(emails, db)
