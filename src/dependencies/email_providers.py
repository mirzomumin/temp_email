"""FastAPI dependencies for the inbound email providers.

Providers, verifiers and authenticators are built from settings here and
injected into the webhook routes, so tests can replace any of them with
``app.dependency_overrides``.
"""

from collections.abc import Callable
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status

from src.core.config import settings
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


def require_provider(name: str) -> Callable[[], None]:
    """Hide the webhook of a provider that is not enabled."""

    def dependency() -> None:
        if name not in settings.ENABLED_EMAIL_PROVIDERS:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    return dependency


#################### Cloudflare #######################
def get_cloudflare_authenticator() -> CloudflareWebhookAuthenticator:
    return build_cloudflare_authenticator(settings)


def get_cloudflare_provider() -> CloudflareEmailProvider:
    return build_cloudflare_provider(settings)


CloudflareAuthenticatorDep = Annotated[
    CloudflareWebhookAuthenticator, Depends(get_cloudflare_authenticator)
]
CloudflareProviderDep = Annotated[
    CloudflareEmailProvider, Depends(get_cloudflare_provider)
]


#################### AWS SES #######################
def get_sns_verifier() -> SnsMessageVerifier:
    return build_sns_verifier(settings)


@lru_cache
def get_aws_ses_provider() -> AwsSesEmailProvider:
    # Cached: building the boto3 S3 client is too slow to do per request.
    return build_aws_ses_provider(settings)


SnsVerifierDep = Annotated[SnsMessageVerifier, Depends(get_sns_verifier)]
AwsSesProviderDep = Annotated[AwsSesEmailProvider, Depends(get_aws_ses_provider)]


#################### Mailgun #######################
def get_mailgun_verifier() -> MailgunSignatureVerifier:
    return build_mailgun_verifier(settings)


def get_mailgun_provider() -> MailgunEmailProvider:
    return build_mailgun_provider(settings)


MailgunVerifierDep = Annotated[MailgunSignatureVerifier, Depends(get_mailgun_verifier)]
MailgunProviderDep = Annotated[MailgunEmailProvider, Depends(get_mailgun_provider)]
