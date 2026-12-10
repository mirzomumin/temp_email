import hashlib
import hmac
import re
import secrets
import string
import uuid
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database import utcnow
from app.domain.email.exceptions import (
    DomainNotAllowed,
    InvalidMailboxAddress,
    InvalidMailboxToken,
    MailboxAlreadyExists,
    MailboxExpired,
    MailboxNotFound,
    MessageNotFound,
)
from app.models.email_message import EmailMessage
from app.models.mailbox import Mailbox

LOCAL_PART_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")
_RANDOM_ALPHABET = string.ascii_lowercase + string.digits
_RANDOM_LOCAL_PART_LENGTH = 12
_MAX_CREATE_ATTEMPTS = 5


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class MailboxService:
    """Application-level mailbox operations used by the HTTP API."""

    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    @property
    def domains(self) -> list[str]:
        return list(self.settings.mailbox_domains)

    # --- Mailboxes -------------------------------------------------------------

    async def create_mailbox(
        self, *, local_part: str | None = None, domain: str | None = None
    ) -> tuple[Mailbox, str]:
        """Returns the mailbox and its plaintext access token (shown only once)."""
        domain = (domain or self.settings.mailbox_domains[0]).strip().lower()
        if domain not in self.settings.mailbox_domains:
            raise DomainNotAllowed(f"Domain '{domain}' is not available")

        if local_part is not None:
            local_part = local_part.strip().lower()
            if not LOCAL_PART_PATTERN.fullmatch(local_part) or ".." in local_part:
                raise InvalidMailboxAddress(
                    "Local part may contain a-z, 0-9, '.', '_' and '-'"
                )
            return await self._create(f"{local_part}@{domain}")

        for _ in range(_MAX_CREATE_ATTEMPTS):
            random_part = "".join(
                secrets.choice(_RANDOM_ALPHABET)
                for _ in range(_RANDOM_LOCAL_PART_LENGTH)
            )
            try:
                return await self._create(f"{random_part}@{domain}")
            except MailboxAlreadyExists:
                continue
        raise MailboxAlreadyExists("Could not allocate a unique address, try again")

    async def _create(self, address: str) -> tuple[Mailbox, str]:
        now = utcnow()
        existing = await self._get_by_address(address)
        if existing is not None:
            if not existing.is_expired(now):
                raise MailboxAlreadyExists(f"Mailbox '{address}' already exists")
            # Expired but not yet purged: release the address.
            await self.db.execute(delete(Mailbox).where(Mailbox.id == existing.id))
            self.db.expunge(existing)

        token = secrets.token_urlsafe(32)
        mailbox = Mailbox(
            address=address,
            token_hash=hash_token(token),
            created_at=now,
            expires_at=now + timedelta(minutes=self.settings.mailbox_ttl_minutes),
        )
        self.db.add(mailbox)
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise MailboxAlreadyExists(f"Mailbox '{address}' already exists") from exc
        return mailbox, token

    async def get_authorized_mailbox(
        self, mailbox_id: uuid.UUID, token: str
    ) -> Mailbox:
        mailbox = await self.db.get(Mailbox, mailbox_id)
        if mailbox is None:
            raise MailboxNotFound("Mailbox not found")
        # Check the token before revealing anything else about the mailbox.
        if not hmac.compare_digest(mailbox.token_hash, hash_token(token)):
            raise InvalidMailboxToken("Invalid mailbox token")
        if mailbox.is_expired():
            raise MailboxExpired("Mailbox has expired")
        return mailbox

    async def delete_mailbox(self, mailbox: Mailbox) -> None:
        await self.db.execute(delete(Mailbox).where(Mailbox.id == mailbox.id))
        await self.db.commit()

    async def purge_expired(self) -> int:
        result = await self.db.execute(
            delete(Mailbox)
            .where(Mailbox.expires_at <= utcnow())
            .execution_options(synchronize_session=False)
        )
        await self.db.commit()
        return result.rowcount or 0

    async def _get_by_address(self, address: str) -> Mailbox | None:
        result = await self.db.execute(
            select(Mailbox).where(Mailbox.address == address)
        )
        return result.scalar_one_or_none()

    # --- Messages --------------------------------------------------------------

    async def count_messages(
        self, mailbox: Mailbox, *, unread_only: bool = False
    ) -> int:
        query = (
            select(func.count())
            .select_from(EmailMessage)
            .where(EmailMessage.mailbox_id == mailbox.id)
        )
        if unread_only:
            query = query.where(EmailMessage.is_read.is_(False))
        return (await self.db.execute(query)).scalar_one()

    async def list_messages(
        self,
        mailbox: Mailbox,
        *,
        limit: int = 50,
        offset: int = 0,
        unread_only: bool = False,
    ) -> tuple[list[EmailMessage], int]:
        query = select(EmailMessage).where(EmailMessage.mailbox_id == mailbox.id)
        if unread_only:
            query = query.where(EmailMessage.is_read.is_(False))
        query = (
            query.order_by(EmailMessage.received_at.desc(), EmailMessage.id)
            .limit(limit)
            .offset(offset)
        )

        messages = list((await self.db.execute(query)).scalars())
        total = await self.count_messages(mailbox, unread_only=unread_only)
        return messages, total

    async def get_message(
        self, mailbox: Mailbox, message_id: uuid.UUID, *, mark_as_read: bool = True
    ) -> EmailMessage:
        message = await self.db.get(EmailMessage, message_id)
        if message is None or message.mailbox_id != mailbox.id:
            raise MessageNotFound("Message not found")
        if mark_as_read and not message.is_read:
            message.is_read = True
            await self.db.commit()
        return message

    async def delete_message(self, mailbox: Mailbox, message_id: uuid.UUID) -> None:
        message = await self.get_message(mailbox, message_id, mark_as_read=False)
        await self.db.delete(message)
        await self.db.commit()
