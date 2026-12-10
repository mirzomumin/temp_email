from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class EmailMessageResponse(BaseModel):
    id: UUID
    sender: str
    subject: str | None
    is_read: bool
    received_at: datetime = Field(validation_alias="created_at")


class EmailMessageDetailResponse(EmailMessageResponse):
    recipient: str
    message_id: str | None
    text_body: str | None
    html_body: str | None = Field(
        description="Untrusted HTML: sanitize or sandbox it before rendering",
    )


class EmailMessageListResponse(BaseModel):
    items: list[EmailMessageResponse]
    total: int
    limit: int
    offset: int
