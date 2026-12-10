import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, UTCDateTime, utcnow

if TYPE_CHECKING:
    from app.models.email_message import EmailMessage


class Mailbox(Base):
    __tablename__ = "mailboxes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    address: Mapped[str] = mapped_column(String(320), unique=True)
    # SHA-256 of the access token; the token itself is only shown once.
    token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)

    messages: Mapped[list["EmailMessage"]] = relationship(  # noqa: UP037
        back_populates="mailbox",
        cascade="all, delete-orphan",
        passive_deletes=True,  # let ON DELETE CASCADE do the work
        lazy="raise",  # no implicit IO in async code
    )

    def is_expired(self, now: datetime | None = None) -> bool:
        return self.expires_at <= (now or utcnow())
