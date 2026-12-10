"""Mailgun inbound route -> ``forward("https://<host>/api/v1/webhooks/mailgun")``.

Mailgun posts the parsed message as form fields. If the route URL ends with
``/mime`` (``/api/v1/webhooks/mailgun/mime``) it also includes the raw MIME as
``body-mime``, which is parsed instead of the pre-parsed fields.
"""

import dataclasses
import hashlib
import hmac
import time
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.domain.email.entities import IncomingEmail
from src.domain.email.exceptions import (
    EmailProviderAuthenticationError,
    InvalidEmailPayload,
)
from src.infrastructure.email.parser import EmailParser
from src.infrastructure.email.providers.base import InboundEmailProvider


class MailgunInboundPayload(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    recipient: str = Field(min_length=1)
    sender: str
    subject: str | None = None
    body_plain: str | None = Field(default=None, alias="body-plain")
    body_html: str | None = Field(default=None, alias="body-html")
    body_mime: str | None = Field(default=None, alias="body-mime")
    message_id: str | None = Field(default=None, alias="Message-Id")

    @classmethod
    def from_form(cls, form: Mapping[str, object]) -> MailgunInboundPayload:
        # Attachments arrive as file uploads; only text fields belong in the payload.
        fields = {key: value for key, value in form.items() if isinstance(value, str)}
        try:
            return cls.model_validate(fields)
        except ValidationError as exc:
            raise InvalidEmailPayload("Invalid Mailgun email payload") from exc

    @property
    def recipients(self) -> list[str]:
        return [
            address.strip() for address in self.recipient.split(",") if address.strip()
        ]


# Tokens already accepted, to reject replays within the timestamp window.
# Process-local: use a shared store (e.g. Redis) when running several workers.
_seen_tokens: dict[str, float] = {}


class MailgunSignatureVerifier:
    """Checks HMAC-SHA256(signing_key, timestamp + token) and rejects replays."""

    def __init__(self, signing_key: str, *, tolerance_seconds: int = 300) -> None:
        if not signing_key:
            raise ValueError("Mailgun signing key must not be empty")
        self._signing_key = signing_key.encode()
        self.tolerance_seconds = tolerance_seconds

    def verify(self, form: Mapping[str, object]) -> None:
        timestamp, token, signature = (
            form.get(name) for name in ("timestamp", "token", "signature")
        )
        if not all(
            isinstance(value, str) and value for value in (timestamp, token, signature)
        ):
            raise EmailProviderAuthenticationError("Missing Mailgun signature fields")
        assert (
            isinstance(timestamp, str)
            and isinstance(token, str)
            and isinstance(signature, str)
        )

        try:
            sent_at = int(timestamp)
        except ValueError as exc:
            raise EmailProviderAuthenticationError("Invalid Mailgun timestamp") from exc

        now = time.time()
        if abs(now - sent_at) > self.tolerance_seconds:
            raise EmailProviderAuthenticationError(
                "Mailgun timestamp outside the allowed window"
            )

        expected = hmac.new(
            self._signing_key, f"{timestamp}{token}".encode(), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise EmailProviderAuthenticationError("Invalid Mailgun signature")

        self._prune_tokens(now)
        if token in _seen_tokens:
            raise EmailProviderAuthenticationError("Mailgun token was already used")
        _seen_tokens[token] = now

    def _prune_tokens(self, now: float) -> None:
        cutoff = now - 2 * self.tolerance_seconds
        for seen_token in [
            t for t, seen_at in _seen_tokens.items() if seen_at < cutoff
        ]:
            del _seen_tokens[seen_token]


class MailgunEmailProvider(InboundEmailProvider[MailgunInboundPayload]):
    def __init__(self, parser: EmailParser) -> None:
        self.parser = parser

    async def receive(self, payload: MailgunInboundPayload) -> list[IncomingEmail]:
        recipients = payload.recipients
        if not recipients:
            raise InvalidEmailPayload("Mailgun payload has no recipients")

        if payload.body_mime:
            parsed = self.parser.parse(
                payload.body_mime.encode("utf-8", errors="surrogateescape"),
                sender=payload.sender,
                recipient=recipients[0],
            )
        else:
            parsed = IncomingEmail(
                recipient=recipients[0],
                sender=payload.sender,
                subject=payload.subject,
                text_body=payload.body_plain,
                html_body=payload.body_html,
                raw_email=None,
                message_id=payload.message_id,
            )

        return [
            dataclasses.replace(parsed, recipient=recipient) for recipient in recipients
        ]
