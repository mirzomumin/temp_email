from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)

from src.db.base import BaseModel

if TYPE_CHECKING:
    from src.models import Mailbox

MAX_HEADER_LENGTH = 998  # RFC 5322 line limit
MAX_ADDRESS_LENGTH = 320


class EmailMessage(BaseModel):
    __tablename__ = "email_messages"
    __table_args__ = (
        # Makes de-duplication of provider retries atomic.
        # NULL message ids never collide.
        UniqueConstraint(
            "mailbox_id",
            "message_id",
            name="uq_email_messages_mailbox_id_message_id",
        ),
    )

    mailbox_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "mailboxes.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    message_id: Mapped[str | None] = mapped_column(String(MAX_HEADER_LENGTH))
    sender: Mapped[str] = mapped_column(String(MAX_HEADER_LENGTH), nullable=False)
    recipient: Mapped[str] = mapped_column(String(MAX_ADDRESS_LENGTH), nullable=False)
    subject: Mapped[str | None] = mapped_column(Text)
    text_body: Mapped[str | None] = mapped_column(Text)
    html_body: Mapped[str | None] = mapped_column(Text)

    is_read: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False,
    )

    mailbox: Mapped[Mailbox] = relationship(
        back_populates="messages",
        lazy="raise_on_sql",
    )
