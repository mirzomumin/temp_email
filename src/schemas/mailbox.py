from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class MailboxResponse(BaseModel):
    id: UUID
    address: str
    created_at: datetime
    expires_at: datetime


class MailboxDetailResponse(MailboxResponse):
    message_count: int
    unread_count: int


class DomainListResponse(BaseModel):
    domains: list[str]


#################### Create Mailbox #######################
class CreateMailboxRequest(BaseModel):
    local_part: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$",
        description="Leave empty for a random address",
        examples=["alice"],
    )
    domain: str | None = Field(
        default=None,
        max_length=253,
        description="Defaults to the first configured domain",
    )


class CreateMailboxResponse(MailboxResponse):
    token: str = Field(description="Send as X-Mailbox-Token. Returned only once.")
