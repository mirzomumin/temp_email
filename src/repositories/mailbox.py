from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.mailbox import Mailbox


class MailboxRepository:
    @staticmethod
    async def get_by_id(id: UUID, db: AsyncSession) -> Mailbox | None:
        stmt = select(Mailbox).where(Mailbox.id == id)
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_address(address: str, db: AsyncSession) -> Mailbox | None:
        stmt = select(Mailbox).where(Mailbox.address == address)
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def add(values: dict, db: AsyncSession) -> Mailbox:
        stmt = insert(Mailbox).values(**values).returning(Mailbox)
        result = await db.execute(stmt)
        return result.scalar_one()

    @staticmethod
    async def delete(id: UUID, db: AsyncSession) -> None:
        stmt = delete(Mailbox).where(Mailbox.id == id)
        await db.execute(stmt)

    @staticmethod
    async def delete_expired(now: datetime, db: AsyncSession) -> int:
        stmt = (
            delete(Mailbox)
            .where(Mailbox.expires_at <= now)
            .execution_options(synchronize_session=False)
        )
        result = await db.execute(stmt)
        return result.rowcount or 0
