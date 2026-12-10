import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import utcnow
from app.domain.email.entities import DeliveryStatus, IncomingEmail, normalize_address
from app.models.email_message import MAX_HEADER_LENGTH, EmailMessage
from app.models.mailbox import Mailbox

logger = logging.getLogger(__name__)


def _clean(value: str | None, max_length: int | None = None) -> str | None:
    """Strip NUL bytes (rejected by PostgreSQL) and enforce column limits."""
    if value is None:
        return None
    value = value.replace("\x00", "")
    return value[:max_length] if max_length else value


class IncomingEmailProcessor:
    """Delivers a normalized email into a mailbox. Provider-agnostic."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def process(self, email: IncomingEmail) -> DeliveryStatus:
        recipient = normalize_address(email.recipient)

        mailbox = (
            await self.db.execute(select(Mailbox).where(Mailbox.address == recipient))
        ).scalar_one_or_none()
        if mailbox is None:
            return self._log(recipient, DeliveryStatus.MAILBOX_NOT_FOUND)

        # Enforce expiration before accepting the message.
        if mailbox.is_expired(utcnow()):
            return self._log(recipient, DeliveryStatus.MAILBOX_EXPIRED)

        message_id = _clean(email.message_id, MAX_HEADER_LENGTH)
        if message_id and await self._is_duplicate(mailbox, message_id):
            return self._log(recipient, DeliveryStatus.DUPLICATE)

        self.db.add(
            EmailMessage(
                mailbox_id=mailbox.id,
                message_id=message_id,
                sender=_clean(email.sender, MAX_HEADER_LENGTH) or "",
                recipient=recipient,
                subject=_clean(email.subject),
                text_body=_clean(email.text_body),
                html_body=_clean(email.html_body),
            )
        )
        try:
            await self.db.commit()
        except IntegrityError:
            # A concurrent retry of the same message won the race on the unique constraint.
            await self.db.rollback()
            if message_id:
                return self._log(recipient, DeliveryStatus.DUPLICATE)
            raise

        return self._log(recipient, DeliveryStatus.ACCEPTED)

    async def _is_duplicate(self, mailbox: Mailbox, message_id: str) -> bool:
        result = await self.db.execute(
            select(EmailMessage.id).where(
                EmailMessage.mailbox_id == mailbox.id,
                EmailMessage.message_id == message_id,
            )
        )
        return result.first() is not None

    @staticmethod
    def _log(recipient: str, status: DeliveryStatus) -> DeliveryStatus:
        logger.info("Inbound email for %s: %s", recipient, status.value)
        return status
