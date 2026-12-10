from dataclasses import dataclass
from email.utils import parseaddr
from enum import StrEnum


@dataclass(slots=True)
class IncomingEmail:
    """Provider-neutral representation of one email delivered to one recipient."""

    recipient: str
    sender: str
    subject: str | None = None
    text_body: str | None = None
    html_body: str | None = None
    raw_email: bytes | None = None
    message_id: str | None = None


class DeliveryStatus(StrEnum):
    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"
    MAILBOX_NOT_FOUND = "mailbox_not_found"
    MAILBOX_EXPIRED = "mailbox_expired"


def normalize_address(value: str) -> str:
    """``"Jane <Jane@Example.com> "`` -> ``"jane@example.com"``."""
    _, address = parseaddr(value)
    return (address or value).strip().lower()
