from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.email_message import EmailMessage


class EmailMessageRepository:
    @staticmethod
    async def add(values: dict, db: AsyncSession) -> EmailMessage:
        stmt = insert(EmailMessage).values(**values).returning(EmailMessage)
        result = await db.execute(stmt)
        return result.scalar_one()

    @staticmethod
    async def exists(mailbox_id: UUID, message_id: str, db: AsyncSession) -> bool:
        stmt = select(EmailMessage.id).where(
            EmailMessage.mailbox_id == mailbox_id,
            EmailMessage.message_id == message_id,
        )
        result = await db.execute(stmt)
        return result.first() is not None
