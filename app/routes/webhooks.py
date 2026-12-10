"""Inbound email webhooks: one explicit, separately authenticated route per provider.

Each route: (1) checks the provider is enabled, (2) authenticates the request,
(3) parses it into the provider's typed payload, (4) lets the provider
normalize it into ``IncomingEmail`` objects, (5) hands those to the
provider-agnostic processor.

Unknown or expired recipients still get a 2xx response (with ``accepted: false``)
so providers don't keep retrying mail that can never be delivered.
"""

import json
import logging
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel

from app.config import AWS_SES, CLOUDFLARE, MAILGUN, SettingsDep, get_settings
from app.database import DbSession
from app.domain.email.entities import DeliveryStatus, IncomingEmail
from app.domain.email.exceptions import (
    EmailProviderNotEnabled,
    EmailTooLarge,
    InvalidEmailPayload,
)
from app.infrastructure.email.processor import IncomingEmailProcessor
from app.infrastructure.email.providers import (
    AwsSesEmailProvider,
    CloudflareEmailPayload,
    CloudflareEmailProvider,
    CloudflareWebhookAuthenticator,
    MailgunEmailProvider,
    MailgunInboundPayload,
    MailgunSignatureVerifier,
    SesNotification,
    SnsMessageVerifier,
    build_aws_ses_provider,
    build_cloudflare_authenticator,
    build_cloudflare_provider,
    build_mailgun_provider,
    build_mailgun_verifier,
    build_sns_verifier,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])

# JSON envelopes carry base64 MIME (4/3 overhead) plus some metadata.
_ENVELOPE_OVERHEAD_BYTES = 64 * 1024


# --- Schemas -----------------------------------------------------------------


class DeliveryResult(BaseModel):
    recipient: str
    status: DeliveryStatus


class WebhookResponse(BaseModel):
    status: Literal["processed", "subscription_confirmed", "ignored"]
    accepted: bool
    deliveries: list[DeliveryResult] = []


# --- Dependencies --------------------------------------------------------------


def require_provider(name: str) -> Callable[..., None]:
    def dependency(settings: SettingsDep) -> None:
        if not settings.is_provider_enabled(name):
            raise EmailProviderNotEnabled(name)

    return dependency


def get_processor(db: DbSession) -> IncomingEmailProcessor:
    return IncomingEmailProcessor(db)


def get_cloudflare_authenticator(
    settings: SettingsDep,
) -> CloudflareWebhookAuthenticator:
    return build_cloudflare_authenticator(settings)


def get_cloudflare_provider(settings: SettingsDep) -> CloudflareEmailProvider:
    return build_cloudflare_provider(settings)


def get_sns_verifier(settings: SettingsDep) -> SnsMessageVerifier:
    return build_sns_verifier(settings)


@lru_cache
def get_aws_ses_provider() -> AwsSesEmailProvider:
    # Cached: building the boto3 S3 client is too slow to do per request.
    return build_aws_ses_provider(get_settings())


def get_mailgun_verifier(settings: SettingsDep) -> MailgunSignatureVerifier:
    return build_mailgun_verifier(settings)


def get_mailgun_provider(settings: SettingsDep) -> MailgunEmailProvider:
    return build_mailgun_provider(settings)


ProcessorDep = Annotated[IncomingEmailProcessor, Depends(get_processor)]


# --- Helpers -----------------------------------------------------------------


def _envelope_limit(max_email_size_bytes: int) -> int:
    return max_email_size_bytes * 4 // 3 + _ENVELOPE_OVERHEAD_BYTES


def _check_content_length(request: Request, max_bytes: int) -> None:
    content_length = request.headers.get("content-length")
    if (
        content_length is not None
        and content_length.isdigit()
        and int(content_length) > max_bytes
    ):
        raise EmailTooLarge(f"Request exceeds {max_bytes} bytes")


async def _read_body(request: Request, max_bytes: int) -> bytes:
    """Read the body without ever buffering more than ``max_bytes``."""
    _check_content_length(request, max_bytes)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > max_bytes:
            raise EmailTooLarge(f"Request exceeds {max_bytes} bytes")
    return bytes(body)


def _json_object(data: str | bytes) -> dict[str, Any]:
    try:
        value = json.loads(data)
    except ValueError as exc:
        raise InvalidEmailPayload("Body is not valid JSON") from exc
    if not isinstance(value, dict):
        raise InvalidEmailPayload("Expected a JSON object")
    return value


async def _deliver(
    emails: list[IncomingEmail], processor: IncomingEmailProcessor
) -> WebhookResponse:
    deliveries = [
        DeliveryResult(recipient=email.recipient, status=await processor.process(email))
        for email in emails
    ]
    return WebhookResponse(
        status="processed",
        accepted=any(
            d.status in (DeliveryStatus.ACCEPTED, DeliveryStatus.DUPLICATE)
            for d in deliveries
        ),
        deliveries=deliveries,
    )


# --- Cloudflare ----------------------------------------------------------------


@router.post("/cloudflare", dependencies=[Depends(require_provider(CLOUDFLARE))])
async def cloudflare_webhook(
    request: Request,
    settings: SettingsDep,
    authenticator: Annotated[
        CloudflareWebhookAuthenticator, Depends(get_cloudflare_authenticator)
    ],
    provider: Annotated[CloudflareEmailProvider, Depends(get_cloudflare_provider)],
    processor: ProcessorDep,
    authorization: Annotated[str | None, Header()] = None,
) -> WebhookResponse:
    # Authenticate before reading or parsing the payload.
    authenticator.verify(authorization)

    body = await _read_body(request, _envelope_limit(settings.max_email_size_bytes))
    payload = CloudflareEmailPayload.from_json(_json_object(body))
    return await _deliver(await provider.receive(payload), processor)


# --- AWS SES (via SNS) ---------------------------------------------------------


@router.post("/aws-ses", dependencies=[Depends(require_provider(AWS_SES))])
async def aws_ses_webhook(
    request: Request,
    settings: SettingsDep,
    verifier: Annotated[SnsMessageVerifier, Depends(get_sns_verifier)],
    provider: Annotated[AwsSesEmailProvider, Depends(get_aws_ses_provider)],
    processor: ProcessorDep,
) -> WebhookResponse:
    # SNS posts JSON with Content-Type: text/plain, so parse the body manually.
    body = await _read_body(request, _envelope_limit(settings.max_email_size_bytes))
    envelope = _json_object(body)
    await verifier.verify(envelope)

    match envelope.get("Type"):
        case "SubscriptionConfirmation":
            if not settings.aws_sns_auto_confirm_subscriptions:
                logger.warning(
                    "SNS subscription needs manual confirmation: %s",
                    envelope.get("SubscribeURL"),
                )
                return WebhookResponse(status="ignored", accepted=False)
            await verifier.confirm_subscription(envelope)
            return WebhookResponse(status="subscription_confirmed", accepted=True)
        case "UnsubscribeConfirmation":
            return WebhookResponse(status="ignored", accepted=False)

    message = _json_object(str(envelope.get("Message", "")))
    if SesNotification.is_setup_notification(message):
        return WebhookResponse(status="ignored", accepted=False)

    notification = SesNotification.from_payload(message)
    return await _deliver(await provider.receive(notification), processor)


# --- Mailgun -------------------------------------------------------------------


@router.post("/mailgun", dependencies=[Depends(require_provider(MAILGUN))])
@router.post("/mailgun/mime", dependencies=[Depends(require_provider(MAILGUN))])
async def mailgun_webhook(
    request: Request,
    settings: SettingsDep,
    verifier: Annotated[MailgunSignatureVerifier, Depends(get_mailgun_verifier)],
    provider: Annotated[MailgunEmailProvider, Depends(get_mailgun_provider)],
    processor: ProcessorDep,
) -> WebhookResponse:
    # Multipart uploads are spooled while parsing, so insist on a bounded, declared size.
    if request.headers.get("content-length") is None:
        raise HTTPException(status.HTTP_411_LENGTH_REQUIRED, "Content-Length required")
    _check_content_length(request, _envelope_limit(settings.max_email_size_bytes))

    async with request.form(max_part_size=settings.max_email_size_bytes) as form:
        # The signature lives in the payload itself; verify it before using any other field.
        verifier.verify(form)
        payload = MailgunInboundPayload.from_form(form)

    return await _deliver(await provider.receive(payload), processor)
