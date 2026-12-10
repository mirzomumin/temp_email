from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.email_message import EmailMessage
from src.repositories.email_message import EmailMessageRepository
from src.schemas.email_message import EmailMessageListResponse, EmailMessageResponse
from src.services.mailbox import MailboxService


class EmailMessageService:
    @staticmethod
    async def list(
        mailbox_id: UUID,
        token: str,
        db: AsyncSession,
        limit: int,
        offset: int,
        unread_only: bool = False,
    ) -> EmailMessageListResponse:
        mailbox = await MailboxService.get_authorized(mailbox_id, token, db)

        filters = [EmailMessage.mailbox_id == mailbox.id]
        if unread_only:
            filters.append(EmailMessage.is_read.is_(False))

        messages = await EmailMessageRepository.list(
            db, filters=filters, limit=limit, offset=offset
        )
        return EmailMessageListResponse(
            items=[
                EmailMessageResponse.model_validate(m, from_attributes=True)
                for m in messages
            ],
            total=await EmailMessageRepository.count(db, filters=filters),
            limit=limit,
            offset=offset,
        )

    @staticmethod
    async def get(
        mailbox_id: UUID,
        id: UUID,
        token: str,
        db: AsyncSession,
        mark_as_read: bool = True,
    ) -> EmailMessage:
        mailbox = await MailboxService.get_authorized(mailbox_id, token, db)

        message = await EmailMessageRepository.get_by_id(id, db)
        if message is None or message.mailbox_id != mailbox.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Message not found",
            )

        if mark_as_read and not message.is_read:
            message = await EmailMessageRepository.update(id, {"is_read": True}, db)
            await db.commit()

        return message

    @staticmethod
    async def delete(
        mailbox_id: UUID,
        id: UUID,
        token: str,
        db: AsyncSession,
    ) -> None:
        await EmailMessageService.get(mailbox_id, id, token, db, mark_as_read=False)
        await EmailMessageRepository.delete(id, db)
        await db.commit()
