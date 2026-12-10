"""Provider factories, built from configuration.

Routes resolve these through FastAPI dependencies, so tests can swap any of
them with ``app.dependency_overrides``.
"""

from pydantic import SecretStr

from app.config import Settings
from app.infrastructure.email.parser import EmailParser
from app.infrastructure.email.providers.aws_ses import (
    AwsSesEmailProvider,
    S3ObjectStorage,
    SesNotification,
    SnsMessageVerifier,
)
from app.infrastructure.email.providers.base import InboundEmailProvider
from app.infrastructure.email.providers.cloudflare import (
    CloudflareEmailPayload,
    CloudflareEmailProvider,
    CloudflareWebhookAuthenticator,
)
from app.infrastructure.email.providers.mailgun import (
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


def build_email_parser(settings: Settings) -> EmailParser:
    return EmailParser(max_size_bytes=settings.max_email_size_bytes)


def _secret(value: SecretStr | None) -> str:
    return value.get_secret_value() if value is not None else ""


# Cloudflare


def build_cloudflare_authenticator(
    settings: Settings,
) -> CloudflareWebhookAuthenticator:
    return CloudflareWebhookAuthenticator(_secret(settings.cloudflare_webhook_secret))


def build_cloudflare_provider(settings: Settings) -> CloudflareEmailProvider:
    return CloudflareEmailProvider(parser=build_email_parser(settings))


# AWS SES


def build_sns_verifier(settings: Settings) -> SnsMessageVerifier:
    return SnsMessageVerifier(settings.aws_sns_topic_arns)


def build_aws_ses_provider(settings: Settings) -> AwsSesEmailProvider:
    storage = (
        S3ObjectStorage(region_name=settings.aws_region)
        if settings.aws_ses_s3_bucket
        else None
    )
    return AwsSesEmailProvider(
        parser=build_email_parser(settings),
        max_size_bytes=settings.max_email_size_bytes,
        object_storage=storage,
        bucket_name=settings.aws_ses_s3_bucket,
    )


# Mailgun


def build_mailgun_verifier(settings: Settings) -> MailgunSignatureVerifier:
    return MailgunSignatureVerifier(
        _secret(settings.mailgun_signing_key),
        tolerance_seconds=settings.mailgun_timestamp_tolerance_seconds,
    )


def build_mailgun_provider(settings: Settings) -> MailgunEmailProvider:
    return MailgunEmailProvider(parser=build_email_parser(settings))
