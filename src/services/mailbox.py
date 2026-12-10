from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.security import (
    generate_local_part,
    generate_mailbox_token,
    hash_mailbox_token,
    verify_mailbox_token,
)
from src.models.email_message import EmailMessage
from src.models.mailbox import Mailbox
from src.repositories.email_message import EmailMessageRepository
from src.repositories.mailbox import MailboxRepository
from src.schemas.mailbox import (
    CreateMailboxRequest,
    CreateMailboxResponse,
    DomainListResponse,
    MailboxDetailResponse,
)

RANDOM_ADDRESS_ATTEMPTS = 5


class MailboxService:
    @staticmethod
    def domains() -> DomainListResponse:
        return DomainListResponse(domains=settings.MAILBOX_DOMAINS)

    @staticmethod
    async def add(
        data: CreateMailboxRequest,
        db: AsyncSession,
    ) -> CreateMailboxResponse:
        domain = (data.domain or settings.MAILBOX_DOMAINS[0]).strip().lower()
        if domain not in settings.MAILBOX_DOMAINS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Domain is not available",
            )

        if data.local_part is not None:
            local_part = data.local_part.lower()
            if ".." in local_part:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Local part must not contain consecutive dots",
                )
            return await MailboxService._create(f"{local_part}@{domain}", db)

        for _ in range(RANDOM_ADDRESS_ATTEMPTS):
            try:
                return await MailboxService._create(
                    f"{generate_local_part()}@{domain}", db
                )
            except HTTPException as exc:
                if exc.status_code != status.HTTP_409_CONFLICT:
                    raise
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not allocate a unique address, try again",
        )

    @staticmethod
    async def _create(address: str, db: AsyncSession) -> CreateMailboxResponse:
        now = datetime.now(UTC)
        existing = await MailboxRepository.get_by_address(address, db)
        if existing is not None:
            if not existing.is_expired(now):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Mailbox already exists",
                )
            # Expired but not purged yet: release the address.
            await MailboxRepository.delete(existing.id, db)

        token = generate_mailbox_token()
        mailbox_data = {
            "address": address,
            "token_hash": hash_mailbox_token(token),
            "expires_at": now + timedelta(minutes=settings.MAILBOX_TTL_MINUTES),
        }
        try:
            mailbox = await MailboxRepository.add(mailbox_data, db)
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Mailbox already exists",
            ) from exc

        return CreateMailboxResponse(
            id=mailbox.id,
            address=mailbox.address,
            created_at=mailbox.created_at,
            expires_at=mailbox.expires_at,
            token=token,
        )

    @staticmethod
    async def get_authorized(id: UUID, token: str, db: AsyncSession) -> Mailbox:
        mailbox = await MailboxRepository.get_by_id(id, db)
        if mailbox is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Mailbox not found",
            )

        # Check the token before revealing anything else about the mailbox.
        if not verify_mailbox_token(token, mailbox.token_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid mailbox token",
            )

        if mailbox.is_expired():
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="Mailbox has expired",
            )

        return mailbox

    @staticmethod
    async def get(id: UUID, token: str, db: AsyncSession) -> MailboxDetailResponse:
        mailbox = await MailboxService.get_authorized(id, token, db)
        in_mailbox = EmailMessage.mailbox_id == mailbox.id

        return MailboxDetailResponse(
            id=mailbox.id,
            address=mailbox.address,
            created_at=mailbox.created_at,
            expires_at=mailbox.expires_at,
            message_count=await EmailMessageRepository.count(db, [in_mailbox]),
            unread_count=await EmailMessageRepository.count(
                db, [in_mailbox, EmailMessage.is_read.is_(False)]
            ),
        )

    @staticmethod
    async def delete(id: UUID, token: str, db: AsyncSession) -> None:
        mailbox = await MailboxService.get_authorized(id, token, db)
        await MailboxRepository.delete(mailbox.id, db)
        await db.commit()

    @staticmethod
    async def purge_expired(db: AsyncSession) -> int:
        purged = await MailboxRepository.delete_expired(datetime.now(UTC), db)
        await db.commit()
        return purged
