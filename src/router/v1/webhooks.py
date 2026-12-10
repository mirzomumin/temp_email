"""Inbound email webhooks: one explicit, separately authenticated route per provider.

Provider dependencies live in ``src.dependencies.email_providers``.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from src.core.config import AWS_SES, CLOUDFLARE, MAILGUN
from src.db.session import SessionDep
from src.dependencies.email_providers import (
    AwsSesProviderDep,
    CloudflareAuthenticatorDep,
    CloudflareProviderDep,
    MailgunProviderDep,
    MailgunVerifierDep,
    SnsVerifierDep,
    require_provider,
)
from src.schemas.webhook import WebhookResponse
from src.services.inbound_email import InboundEmailService

router = APIRouter(
    prefix="/webhooks",
    tags=["Webhook"],
)


#################### Cloudflare #######################
@router.post("/cloudflare", dependencies=[Depends(require_provider(CLOUDFLARE))])
async def cloudflare_webhook(
    request: Request,
    db: SessionDep,
    authenticator: CloudflareAuthenticatorDep,
    provider: CloudflareProviderDep,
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
    verifier: SnsVerifierDep,
    provider: AwsSesProviderDep,
) -> WebhookResponse:
    return await InboundEmailService.receive_aws_ses(request, verifier, provider, db)


#################### Mailgun #######################
@router.post("/mailgun", dependencies=[Depends(require_provider(MAILGUN))])
@router.post("/mailgun/mime", dependencies=[Depends(require_provider(MAILGUN))])
async def mailgun_webhook(
    request: Request,
    db: SessionDep,
    verifier: MailgunVerifierDep,
    provider: MailgunProviderDep,
) -> WebhookResponse:
    return await InboundEmailService.receive_mailgun(request, verifier, provider, db)
