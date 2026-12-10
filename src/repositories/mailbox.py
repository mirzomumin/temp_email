from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.mailbox import Mailbox


class MailboxRepository:
    @staticmethod
    async def get_by_address(address: str, db: AsyncSession) -> Mailbox | None:
        stmt = select(Mailbox).where(Mailbox.address == address)
        result = await db.execute(stmt)
        return result.scalar_one_or_none()
