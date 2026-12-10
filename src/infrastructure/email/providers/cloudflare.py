"""Cloudflare Email Routing -> Email Worker -> this webhook.

The Worker forwards a small JSON envelope with the base64-encoded original MIME::

    export default {
      async email(message, env, ctx) {
        const bytes = new Uint8Array(await new Response(message.raw).arrayBuffer());
        let binary = "";
        for (let i = 0; i < bytes.length; i += 0x8000) {
          binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
        }
        const res = await fetch(env.WEBHOOK_URL, {   // https://<host>/api/v1/webhooks/cloudflare
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Authorization": `Bearer ${env.WEBHOOK_SECRET}`,
          },
          body: JSON.stringify({
            sender: message.from,
            recipient: message.to,
            raw_email: btoa(binary),
          }),
        });
        if (!res.ok) {
          message.setReject(`Delivery failed (${res.status})`);
          return;
        }
        const result = await res.json();
        if (!result.accepted) message.setReject("Unknown or expired mailbox");
      },
    };
"""

import base64
import binascii
import hmac

from pydantic import BaseModel, ConfigDict, ValidationError

from src.domain.email.entities import IncomingEmail
from src.domain.email.exceptions import (
    EmailProviderAuthenticationError,
    InvalidEmailPayload,
)
from src.infrastructure.email.parser import EmailParser
from src.infrastructure.email.providers.base import InboundEmailProvider


class CloudflareEmailPayload(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    sender: str
    recipient: str
    raw_email: str  # base64-encoded MIME

    @classmethod
    def from_json(cls, data: object) -> CloudflareEmailPayload:
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            raise InvalidEmailPayload("Invalid Cloudflare email payload") from exc


class CloudflareWebhookAuthenticator:
    """Shared-secret check for the ``Authorization: Bearer <secret>`` header."""

    def __init__(self, secret: str) -> None:
        if not secret:
            raise ValueError("Cloudflare webhook secret must not be empty")
        self._secret = secret.encode()

    def verify(self, authorization: str | None) -> None:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            token.strip().encode(), self._secret
        ):
            raise EmailProviderAuthenticationError(
                "Invalid Cloudflare webhook credentials"
            )


class CloudflareEmailProvider(InboundEmailProvider[CloudflareEmailPayload]):
    def __init__(self, parser: EmailParser) -> None:
        self.parser = parser

    async def receive(self, payload: CloudflareEmailPayload) -> list[IncomingEmail]:
        try:
            raw_email = base64.b64decode(payload.raw_email, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise InvalidEmailPayload("Invalid Cloudflare email payload") from exc

        return [
            self.parser.parse(
                raw_email, sender=payload.sender, recipient=payload.recipient
            )
        ]
