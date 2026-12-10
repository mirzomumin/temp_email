import logging
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.email.entities import DeliveryStatus, IncomingEmail, normalize_address
from src.models.email_message import MAX_ADDRESS_LENGTH, MAX_HEADER_LENGTH
from src.repositories.email_message import EmailMessageRepository
from src.repositories.mailbox import MailboxRepository

logger = logging.getLogger(__name__)


def _clean(value: str | None, max_length: int | None = None) -> str | None:
    """Strip NUL characters (rejected by PostgreSQL) and enforce column limits."""
    if value is None:
        return None
    value = value.replace("\x00", "")
    return value[:max_length] if max_length else value


class IncomingEmailProcessor:
    """Delivers a normalized email into a mailbox. Knows nothing about providers."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def process(self, email: IncomingEmail) -> DeliveryStatus:
        recipient = normalize_address(email.recipient)

        mailbox = await MailboxRepository.get_by_address(recipient, self.db)
        if mailbox is None:
            return self._log(recipient, DeliveryStatus.MAILBOX_NOT_FOUND)

        # Enforce expiration before accepting the message.
        if mailbox.is_expired(datetime.now(UTC)):
            return self._log(recipient, DeliveryStatus.MAILBOX_EXPIRED)

        message_id = _clean(email.message_id, MAX_HEADER_LENGTH)
        if message_id and await EmailMessageRepository.exists(
            mailbox.id, message_id, self.db
        ):
            return self._log(recipient, DeliveryStatus.DUPLICATE)

        values = {
            "mailbox_id": mailbox.id,
            "message_id": message_id,
            "sender": _clean(email.sender, MAX_HEADER_LENGTH) or "",
            "recipient": recipient[:MAX_ADDRESS_LENGTH],
            "subject": _clean(email.subject),
            "text_body": _clean(email.text_body),
            "html_body": _clean(email.html_body),
        }
        try:
            await EmailMessageRepository.add(values, self.db)
            await self.db.commit()
        except IntegrityError:
            # A concurrent retry of the same message won the race on the
            # (mailbox_id, message_id) unique constraint.
            await self.db.rollback()
            if message_id:
                return self._log(recipient, DeliveryStatus.DUPLICATE)
            raise

        return self._log(recipient, DeliveryStatus.ACCEPTED)

    @staticmethod
    def _log(recipient: str, status: DeliveryStatus) -> DeliveryStatus:
        logger.info("Inbound email for %s: %s", recipient, status.value)
        return status
