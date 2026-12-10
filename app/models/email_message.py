import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, UTCDateTime, utcnow

if TYPE_CHECKING:
    from app.models.mailbox import Mailbox

MAX_HEADER_LENGTH = 998  # RFC 5322 line limit


class EmailMessage(Base):
    __tablename__ = "email_messages"
    __table_args__ = (
        # Atomic de-duplication of provider retries. NULL message ids never collide.
        UniqueConstraint(
            "mailbox_id", "message_id", name="uq_email_messages_mailbox_message_id"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    mailbox_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[str | None] = mapped_column(String(MAX_HEADER_LENGTH))
    sender: Mapped[str] = mapped_column(String(MAX_HEADER_LENGTH))
    recipient: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str | None] = mapped_column(Text)
    text_body: Mapped[str | None] = mapped_column(Text)
    html_body: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, index=True
    )
    is_read: Mapped[bool] = mapped_column(default=False)

    mailbox: Mapped["Mailbox"] = relationship(back_populates="messages", lazy="raise")  # noqa: UP037
