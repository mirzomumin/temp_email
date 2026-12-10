"""AWS SES receipt rule -> SNS topic -> HTTPS subscription -> this webhook.

Two receipt-rule setups are supported:

* **S3 action** (recommended, no size limit): SES stores the MIME in S3 and
  publishes a notification pointing at the object. Set ``AWS_SES_S3_BUCKET``.
* **SNS action** (simplest, messages up to 150 KB): the MIME is embedded in the
  notification's ``content`` field. Use ``Base64`` encoding.

SNS messages are authenticated with ``SnsMessageVerifier`` in the route before
the notification reaches ``AwsSesEmailProvider``.
"""

import asyncio
import base64
import binascii
import dataclasses
import logging
import re
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.domain.email.entities import IncomingEmail
from src.domain.email.exceptions import (
    EmailProviderAuthenticationError,
    EmailTooLarge,
    InvalidEmailPayload,
)
from src.infrastructure.email.parser import EmailParser
from src.infrastructure.email.providers.base import InboundEmailProvider

logger = logging.getLogger(__name__)

SES_SETUP_NOTIFICATION = "AMAZON_SES_SETUP_NOTIFICATION"

# --- Typed SES notification ---------------------------------------------------


class _SesModel(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class SesAction(_SesModel):
    type: str
    encoding: str | None = None
    bucket_name: str | None = Field(default=None, alias="bucketName")
    object_key: str | None = Field(default=None, alias="objectKey")


class SesVerdict(_SesModel):
    status: str


class SesReceipt(_SesModel):
    recipients: list[str] = Field(min_length=1)
    action: SesAction
    virus_verdict: SesVerdict | None = Field(default=None, alias="virusVerdict")


class SesMail(_SesModel):
    source: str
    message_id: str | None = Field(default=None, alias="messageId")


class SesNotification(_SesModel):
    notification_type: str | None = Field(default=None, alias="notificationType")
    mail: SesMail
    receipt: SesReceipt
    content: str | None = None  # present only for the SNS action

    @staticmethod
    def is_setup_notification(payload: Mapping[str, Any]) -> bool:
        return payload.get("notificationType") == SES_SETUP_NOTIFICATION

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> SesNotification:
        """Accepts the SNS notification body or the Lambda ``Records`` event shape."""
        try:
            if "Records" in payload:
                payload = payload["Records"][0]["ses"]
            return cls.model_validate(payload)
        except (KeyError, IndexError, TypeError, ValidationError) as exc:
            raise InvalidEmailPayload("Invalid SES notification payload") from exc


# --- Object storage -----------------------------------------------------------


class ObjectStorage(Protocol):
    async def get_object(self, bucket: str, key: str, *, max_bytes: int) -> bytes: ...


class S3ObjectStorage:
    """Async facade over boto3 (which is sync) using a worker thread."""

    def __init__(self, region_name: str | None = None) -> None:
        import boto3

        self._client = boto3.client("s3", region_name=region_name)

    async def get_object(self, bucket: str, key: str, *, max_bytes: int) -> bytes:
        return await asyncio.to_thread(self._get_object, bucket, key, max_bytes)

    def _get_object(self, bucket: str, key: str, max_bytes: int) -> bytes:
        response = self._client.get_object(Bucket=bucket, Key=key)
        body = response["Body"]
        try:
            if response.get("ContentLength", 0) > max_bytes:
                raise EmailTooLarge(f"Email exceeds {max_bytes} bytes")
            return body.read(max_bytes + 1)
        finally:
            body.close()


# --- SNS authentication ------------------------------------------------------

_SNS_HOST = re.compile(r"^sns\.[a-z0-9-]+\.amazonaws\.com(\.cn)?$")
_NOTIFICATION_FIELDS = (
    "Message",
    "MessageId",
    "Subject",
    "Timestamp",
    "TopicArn",
    "Type",
)
_SUBSCRIPTION_FIELDS = (
    "Message",
    "MessageId",
    "SubscribeURL",
    "Timestamp",
    "Token",
    "TopicArn",
    "Type",
)
_SIGNATURE_HASHES: dict[str, type[hashes.HashAlgorithm]] = {
    "1": hashes.SHA1,
    "2": hashes.SHA256,
}

_certificate_cache: dict[str, rsa.RSAPublicKey] = {}
_CERTIFICATE_CACHE_SIZE = 32


def _is_sns_url(url: str | None, *, pem: bool = False) -> bool:
    if not url:
        return False
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not _SNS_HOST.match(parts.hostname or "")
        or parts.port
    ):
        return False
    return parts.path.endswith(".pem") if pem else True


class SnsMessageVerifier:
    """Verifies SNS message signatures and restricts messages to known topics."""

    def __init__(
        self, allowed_topic_arns: Collection[str], *, timeout: float = 10.0
    ) -> None:
        if not allowed_topic_arns:
            raise ValueError("At least one SNS topic ARN must be allowed")
        self.allowed_topic_arns = frozenset(allowed_topic_arns)
        self.timeout = timeout

    async def verify(self, envelope: Mapping[str, Any]) -> None:
        if envelope.get("TopicArn") not in self.allowed_topic_arns:
            raise EmailProviderAuthenticationError("SNS topic is not allowed")

        message_type = envelope.get("Type")
        if message_type == "Notification":
            fields = _NOTIFICATION_FIELDS
        elif message_type in ("SubscriptionConfirmation", "UnsubscribeConfirmation"):
            fields = _SUBSCRIPTION_FIELDS
        else:
            raise InvalidEmailPayload("Unsupported SNS message type")

        hash_type = _SIGNATURE_HASHES.get(str(envelope.get("SignatureVersion")))
        if hash_type is None:
            raise EmailProviderAuthenticationError("Unsupported SNS signature version")

        string_to_sign = self._string_to_sign(envelope, fields)
        try:
            signature = base64.b64decode(
                str(envelope.get("Signature", "")), validate=True
            )
        except (ValueError, binascii.Error) as exc:
            raise EmailProviderAuthenticationError("Malformed SNS signature") from exc

        public_key = await self._public_key(envelope.get("SigningCertURL"))
        try:
            public_key.verify(
                signature, string_to_sign, padding.PKCS1v15(), hash_type()
            )
        except InvalidSignature as exc:
            raise EmailProviderAuthenticationError("Invalid SNS signature") from exc

    async def confirm_subscription(self, envelope: Mapping[str, Any]) -> None:
        """Call only after ``verify`` succeeded."""
        url = envelope.get("SubscribeURL")
        if not _is_sns_url(url):
            raise InvalidEmailPayload("Invalid SNS SubscribeURL")
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(url)
            response.raise_for_status()
        logger.info("Confirmed SNS subscription for %s", envelope.get("TopicArn"))

    @staticmethod
    def _string_to_sign(envelope: Mapping[str, Any], fields: tuple[str, ...]) -> bytes:
        lines: list[str] = []
        for field in fields:
            value = envelope.get(field)
            if value is None:
                if field == "Subject":  # optional in notifications
                    continue
                raise InvalidEmailPayload(f"SNS message is missing {field}")
            lines.append(f"{field}\n{value}\n")
        return "".join(lines).encode()

    async def _public_key(self, url: str | None) -> rsa.RSAPublicKey:
        if not _is_sns_url(url, pem=True):
            raise EmailProviderAuthenticationError(
                "Untrusted SNS signing certificate URL"
            )
        assert url is not None

        cached = _certificate_cache.get(url)
        if cached is not None:
            return cached

        pem = await self._fetch_certificate(url)
        try:
            certificate = x509.load_pem_x509_certificate(pem)
        except ValueError as exc:
            raise EmailProviderAuthenticationError(
                "Invalid SNS signing certificate"
            ) from exc

        now = datetime.now(UTC)
        if (
            not certificate.not_valid_before_utc
            <= now
            <= certificate.not_valid_after_utc
        ):
            raise EmailProviderAuthenticationError(
                "SNS signing certificate is not valid"
            )

        public_key = certificate.public_key()
        if not isinstance(public_key, rsa.RSAPublicKey):
            raise EmailProviderAuthenticationError("Unexpected SNS signing key type")

        if len(_certificate_cache) >= _CERTIFICATE_CACHE_SIZE:
            _certificate_cache.clear()
        _certificate_cache[url] = public_key
        return public_key

    async def _fetch_certificate(self, url: str) -> bytes:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.content


# --- Provider -----------------------------------------------------------------


class AwsSesEmailProvider(InboundEmailProvider[SesNotification]):
    def __init__(
        self,
        parser: EmailParser,
        *,
        max_size_bytes: int,
        object_storage: ObjectStorage | None = None,
        bucket_name: str | None = None,
    ) -> None:
        self.parser = parser
        self.max_size_bytes = max_size_bytes
        self.object_storage = object_storage
        self.bucket_name = bucket_name

    async def receive(self, payload: SesNotification) -> list[IncomingEmail]:
        if (
            payload.receipt.virus_verdict
            and payload.receipt.virus_verdict.status == "FAIL"
        ):
            logger.warning(
                "Dropping SES message %s: virus verdict FAIL", payload.mail.message_id
            )
            return []

        raw_email = await self._load_raw_email(payload)
        recipients = payload.receipt.recipients
        parsed = self.parser.parse(
            raw_email, sender=payload.mail.source, recipient=recipients[0]
        )
        return [
            dataclasses.replace(parsed, recipient=recipient) for recipient in recipients
        ]

    async def _load_raw_email(self, payload: SesNotification) -> bytes:
        action = payload.receipt.action

        if action.type == "S3":
            if self.object_storage is None or not self.bucket_name:
                raise InvalidEmailPayload(
                    "SES S3 action received but AWS_SES_S3_BUCKET is not configured"
                )
            if action.bucket_name != self.bucket_name or not action.object_key:
                raise InvalidEmailPayload(
                    "SES notification references an unexpected S3 object"
                )
            return await self.object_storage.get_object(
                self.bucket_name, action.object_key, max_bytes=self.max_size_bytes
            )

        if payload.content is None:
            raise InvalidEmailPayload(
                f"SES '{action.type}' notification carries no email content; "
                "use the SNS or S3 action"
            )
        if (action.encoding or "").upper() == "BASE64":
            try:
                return base64.b64decode(payload.content, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise InvalidEmailPayload("Invalid base64 SES content") from exc
        return payload.content.encode("utf-8")
