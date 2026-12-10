"""Provider factories, built from configuration.

The webhook router resolves these through FastAPI dependencies, so tests can
swap any of them with ``app.dependency_overrides``.
"""

from pydantic import SecretStr

from src.core.config import Settings
from src.infrastructure.email.parser import EmailParser
from src.infrastructure.email.providers.aws_ses import (
    AwsSesEmailProvider,
    S3ObjectStorage,
    SesNotification,
    SnsMessageVerifier,
)
from src.infrastructure.email.providers.base import InboundEmailProvider
from src.infrastructure.email.providers.cloudflare import (
    CloudflareEmailPayload,
    CloudflareEmailProvider,
    CloudflareWebhookAuthenticator,
)
from src.infrastructure.email.providers.mailgun import (
    MailgunEmailProvider,
    MailgunInboundPayload,
    MailgunSignatureVerifier,
)

__all__ = [
    "AwsSesEmailProvider",
    "CloudflareEmailPayload",
    "CloudflareEmailProvider",
    "CloudflareWebhookAuthenticator",
    "InboundEmailProvider",
    "MailgunEmailProvider",
    "MailgunInboundPayload",
    "MailgunSignatureVerifier",
    "SesNotification",
    "SnsMessageVerifier",
    "build_aws_ses_provider",
    "build_cloudflare_authenticator",
    "build_cloudflare_provider",
    "build_email_parser",
    "build_mailgun_provider",
    "build_mailgun_verifier",
    "build_sns_verifier",
]


def _secret(value: SecretStr | None) -> str:
    return value.get_secret_value() if value is not None else ""


def build_email_parser(settings: Settings) -> EmailParser:
    return EmailParser(max_size_bytes=settings.MAX_EMAIL_SIZE_BYTES)


#################### Cloudflare #######################
def build_cloudflare_authenticator(
    settings: Settings,
) -> CloudflareWebhookAuthenticator:
    return CloudflareWebhookAuthenticator(_secret(settings.CLOUDFLARE_WEBHOOK_SECRET))


def build_cloudflare_provider(settings: Settings) -> CloudflareEmailProvider:
    return CloudflareEmailProvider(parser=build_email_parser(settings))


#################### AWS SES #######################
def build_sns_verifier(settings: Settings) -> SnsMessageVerifier:
    return SnsMessageVerifier(settings.AWS_SNS_TOPIC_ARNS)


def build_aws_ses_provider(settings: Settings) -> AwsSesEmailProvider:
    storage = (
        S3ObjectStorage(region_name=settings.AWS_REGION)
        if settings.AWS_SES_S3_BUCKET
        else None
    )
    return AwsSesEmailProvider(
        parser=build_email_parser(settings),
        max_size_bytes=settings.MAX_EMAIL_SIZE_BYTES,
        object_storage=storage,
        bucket_name=settings.AWS_SES_S3_BUCKET,
    )


#################### Mailgun #######################
def build_mailgun_verifier(settings: Settings) -> MailgunSignatureVerifier:
    return MailgunSignatureVerifier(
        _secret(settings.MAILGUN_SIGNING_KEY),
        tolerance_seconds=settings.MAILGUN_TIMESTAMP_TOLERANCE_SECONDS,
    )


def build_mailgun_provider(settings: Settings) -> MailgunEmailProvider:
    return MailgunEmailProvider(parser=build_email_parser(settings))
