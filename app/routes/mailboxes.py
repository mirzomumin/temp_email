import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status
from pydantic import BaseModel, ConfigDict, Field

from app.config import SettingsDep
from app.database import DbSession
from app.models.mailbox import Mailbox
from app.services.mailbox import MailboxService

router = APIRouter(prefix="/mailboxes", tags=["Mailboxes"])


# --- Schemas -----------------------------------------------------------------


class MailboxCreate(BaseModel):
    local_part: str | None = Field(
        default=None,
        max_length=64,
        description="Leave empty for a random address",
        examples=["alice"],
    )
    domain: str | None = Field(
        default=None, description="Defaults to the first configured domain"
    )


class MailboxRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    address: str
    created_at: datetime
    expires_at: datetime


class MailboxCreated(MailboxRead):
    token: str = Field(description="Send as X-Mailbox-Token. Shown only once.")


class MailboxDetail(MailboxRead):
    message_count: int
    unread_count: int


class DomainList(BaseModel):
    domains: list[str]


class MessageSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sender: str
    subject: str | None
    received_at: datetime
    is_read: bool


class MessageDetail(MessageSummary):
    recipient: str
    message_id: str | None
    text_body: str | None
    html_body: str | None = Field(
        description="Untrusted HTML: sanitize or sandbox before rendering"
    )


class MessageList(BaseModel):
    items: list[MessageSummary]
    total: int
    limit: int
    offset: int


# --- Dependencies --------------------------------------------------------------


def get_mailbox_service(db: DbSession, settings: SettingsDep) -> MailboxService:
    return MailboxService(db, settings)


MailboxServiceDep = Annotated[MailboxService, Depends(get_mailbox_service)]


async def get_authorized_mailbox(
    mailbox_id: uuid.UUID,
    service: MailboxServiceDep,
    token: Annotated[str, Header(alias="X-Mailbox-Token")],
) -> Mailbox:
    return await service.get_authorized_mailbox(mailbox_id, token)


AuthorizedMailbox = Annotated[Mailbox, Depends(get_authorized_mailbox)]


# --- Endpoints -----------------------------------------------------------------


@router.get("/domains")
async def list_domains(service: MailboxServiceDep) -> DomainList:
    return DomainList(domains=service.domains)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_mailbox(
    body: MailboxCreate, service: MailboxServiceDep
) -> MailboxCreated:
    mailbox, token = await service.create_mailbox(
        local_part=body.local_part, domain=body.domain
    )
    return MailboxCreated(
        id=mailbox.id,
        address=mailbox.address,
        created_at=mailbox.created_at,
        expires_at=mailbox.expires_at,
        token=token,
    )


@router.get("/{mailbox_id}")
async def get_mailbox(
    mailbox: AuthorizedMailbox, service: MailboxServiceDep
) -> MailboxDetail:
    return MailboxDetail(
        id=mailbox.id,
        address=mailbox.address,
        created_at=mailbox.created_at,
        expires_at=mailbox.expires_at,
        message_count=await service.count_messages(mailbox),
        unread_count=await service.count_messages(mailbox, unread_only=True),
    )


@router.delete("/{mailbox_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mailbox(
    mailbox: AuthorizedMailbox, service: MailboxServiceDep
) -> None:
    await service.delete_mailbox(mailbox)


@router.get("/{mailbox_id}/messages")
async def list_messages(
    mailbox: AuthorizedMailbox,
    service: MailboxServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    unread_only: bool = False,
) -> MessageList:
    messages, total = await service.list_messages(
        mailbox, limit=limit, offset=offset, unread_only=unread_only
    )
    return MessageList(
        items=[MessageSummary.model_validate(message) for message in messages],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{mailbox_id}/messages/{message_id}")
async def get_message(
    message_id: uuid.UUID, mailbox: AuthorizedMailbox, service: MailboxServiceDep
) -> MessageDetail:
    message = await service.get_message(mailbox, message_id)
    return MessageDetail.model_validate(message)


@router.delete(
    "/{mailbox_id}/messages/{message_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_message(
    message_id: uuid.UUID, mailbox: AuthorizedMailbox, service: MailboxServiceDep
) -> None:
    await service.delete_message(mailbox, message_id)
