"""Inbound email webhooks: one explicit, separately authenticated route per provider.

Providers, verifiers and authenticators are injected, so tests can replace
them with ``app.dependency_overrides``.
"""

from collections.abc import Callable
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from src.core.config import AWS_SES, CLOUDFLARE, MAILGUN, settings
from src.db.session import SessionDep
from src.infrastructure.email.providers import (
    AwsSesEmailProvider,
    CloudflareEmailProvider,
    CloudflareWebhookAuthenticator,
    MailgunEmailProvider,
    MailgunSignatureVerifier,
    SnsMessageVerifier,
    build_aws_ses_provider,
    build_cloudflare_authenticator,
    build_cloudflare_provider,
    build_mailgun_provider,
    build_mailgun_verifier,
    build_sns_verifier,
)
from src.schemas.webhook import WebhookResponse
from src.services.inbound_email import InboundEmailService

router = APIRouter(
    prefix="/webhooks",
    tags=["Webhook"],
)


#################### Dependencies #######################
def require_provider(name: str) -> Callable[[], None]:
    def dependency() -> None:
        if name not in settings.ENABLED_EMAIL_PROVIDERS:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    return dependency


def get_cloudflare_authenticator() -> CloudflareWebhookAuthenticator:
    return build_cloudflare_authenticator(settings)


def get_cloudflare_provider() -> CloudflareEmailProvider:
    return build_cloudflare_provider(settings)


def get_sns_verifier() -> SnsMessageVerifier:
    return build_sns_verifier(settings)


@lru_cache
def get_aws_ses_provider() -> AwsSesEmailProvider:
    # Cached: building the boto3 S3 client is too slow to do per request.
    return build_aws_ses_provider(settings)


def get_mailgun_verifier() -> MailgunSignatureVerifier:
    return build_mailgun_verifier(settings)


def get_mailgun_provider() -> MailgunEmailProvider:
    return build_mailgun_provider(settings)


#################### Cloudflare #######################
@router.post("/cloudflare", dependencies=[Depends(require_provider(CLOUDFLARE))])
async def cloudflare_webhook(
    request: Request,
    db: SessionDep,
    authenticator: Annotated[
        CloudflareWebhookAuthenticator, Depends(get_cloudflare_authenticator)
    ],
    provider: Annotated[CloudflareEmailProvider, Depends(get_cloudflare_provider)],
    authorization: Annotated[str | None, Header()] = None,
) -> WebhookResponse:
    return await InboundEmailService.receive_cloudflare(
        request, authorization, authenticator, provider, db
    )


#################### AWS SES (via SNS) #######################
@router.post("/aws-ses", dependencies=[Depends(require_provider(AWS_SES))])
async def aws_ses_webhook(
    request: Request,
    db: SessionDep,
    verifier: Annotated[SnsMessageVerifier, Depends(get_sns_verifier)],
    provider: Annotated[AwsSesEmailProvider, Depends(get_aws_ses_provider)],
) -> WebhookResponse:
    return await InboundEmailService.receive_aws_ses(request, verifier, provider, db)


#################### Mailgun #######################
@router.post("/mailgun", dependencies=[Depends(require_provider(MAILGUN))])
@router.post("/mailgun/mime", dependencies=[Depends(require_provider(MAILGUN))])
async def mailgun_webhook(
    request: Request,
    db: SessionDep,
    verifier: Annotated[MailgunSignatureVerifier, Depends(get_mailgun_verifier)],
    provider: Annotated[MailgunEmailProvider, Depends(get_mailgun_provider)],
) -> WebhookResponse:
    return await InboundEmailService.receive_mailgun(request, verifier, provider, db)
