from uuid import UUID

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql._typing import _ColumnExpressionArgument

from src.models.email_message import EmailMessage


class EmailMessageRepository:
    @staticmethod
    async def get_by_id(id: UUID, db: AsyncSession) -> EmailMessage | None:
        stmt = select(EmailMessage).where(EmailMessage.id == id)
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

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

    @staticmethod
    async def list(
        db: AsyncSession,
        filters: list[_ColumnExpressionArgument[bool]] | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[EmailMessage]:
        query = (
            select(EmailMessage)
            .where(*(filters or []))
            .order_by(EmailMessage.created_at.desc(), EmailMessage.id.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await db.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def count(
        db: AsyncSession,
        filters: list[_ColumnExpressionArgument[bool]] | None = None,
    ) -> int:
        query = select(func.count()).select_from(EmailMessage).where(*(filters or []))
        result = await db.execute(query)
        return result.scalar_one()

    @staticmethod
    async def update(id: UUID, values: dict, db: AsyncSession) -> EmailMessage:
        stmt = (
            update(EmailMessage)
            .where(EmailMessage.id == id)
            .values(**values)
            .returning(EmailMessage)
        )
        result = await db.execute(stmt)
        return result.scalar_one()

    @staticmethod
    async def delete(id: UUID, db: AsyncSession) -> None:
        stmt = delete(EmailMessage).where(EmailMessage.id == id)
        await db.execute(stmt)
