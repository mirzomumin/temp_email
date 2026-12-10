import codecs
from email import policy
from email.message import EmailMessage as MimeMessage
from email.parser import BytesParser

from src.domain.email.entities import IncomingEmail
from src.domain.email.exceptions import EmailTooLarge, InvalidEmailPayload


class EmailParser:
    """Decodes raw MIME into an ``IncomingEmail``. Knows nothing about providers."""

    def __init__(self, max_size_bytes: int | None = None) -> None:
        self.max_size_bytes = max_size_bytes

    def parse(self, raw_email: bytes, *, sender: str, recipient: str) -> IncomingEmail:
        if self.max_size_bytes is not None and len(raw_email) > self.max_size_bytes:
            raise EmailTooLarge(f"Email exceeds {self.max_size_bytes} bytes")
        if not raw_email.strip():
            raise InvalidEmailPayload("Email is empty")

        try:
            message = BytesParser(policy=policy.default).parsebytes(raw_email)
        except Exception as exc:
            raise InvalidEmailPayload("Unable to parse MIME email") from exc

        if not message.keys():
            raise InvalidEmailPayload("Email has no headers")

        text_body, html_body = self._extract_bodies(message)

        return IncomingEmail(
            recipient=recipient,
            sender=sender or self._header(message, "From") or "",
            subject=self._header(message, "Subject"),
            text_body=text_body,
            html_body=html_body,
            raw_email=raw_email,
            message_id=self._header(message, "Message-ID"),
        )

    @staticmethod
    def _header(message: MimeMessage, name: str) -> str | None:
        try:
            value = message.get(name)
        except Exception:  # noqa: BLE001 - malformed header: keep going without it
            return None
        if value is None:
            return None
        return str(value).strip() or None

    def _extract_bodies(self, message: MimeMessage) -> tuple[str | None, str | None]:
        text_body: str | None = None
        html_body: str | None = None

        parts = message.walk() if message.is_multipart() else [message]
        for part in parts:
            if part.is_multipart():
                continue
            if part.get_content_disposition() == "attachment":
                continue

            content_type = part.get_content_type()
            if content_type == "text/plain" and text_body is None:
                text_body = self._decode_text(part)
            elif content_type == "text/html" and html_body is None:
                html_body = self._decode_text(part)

            if text_body is not None and html_body is not None:
                break

        return text_body, html_body

    @staticmethod
    def _decode_text(part: MimeMessage) -> str | None:
        try:
            content = part.get_content()
        except Exception:  # noqa: BLE001 - never let a broken part fail delivery
            # Unknown/bogus charset or broken transfer encoding: decode best-effort.
            payload = part.get_payload(decode=True)
            if not isinstance(payload, bytes):
                return None
            charset = part.get_content_charset() or "utf-8"
            try:
                codecs.lookup(charset)
            except LookupError:
                charset = "utf-8"
            return payload.decode(charset, errors="replace")
        return content if isinstance(content, str) else None
