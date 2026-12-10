from uuid import UUID

from fastapi import APIRouter, Query, status

from src.db.session import SessionDep
from src.router.v1.mailboxes import MailboxToken
from src.schemas.email_message import (
    EmailMessageDetailResponse,
    EmailMessageListResponse,
)
from src.services.email_message import EmailMessageService

router = APIRouter(
    prefix="/mailboxes/{mailbox_id}/messages",
    tags=["Email message"],
)


@router.get("")
async def get_email_message_list(
    mailbox_id: UUID,
    token: MailboxToken,
    db: SessionDep,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    unread_only: bool = False,
) -> EmailMessageListResponse:
    return await EmailMessageService.list(
        mailbox_id, token, db, limit=limit, offset=offset, unread_only=unread_only
    )


@router.get("/{id}")
async def get_email_message_detail(
    mailbox_id: UUID,
    id: UUID,
    token: MailboxToken,
    db: SessionDep,
) -> EmailMessageDetailResponse:
    return await EmailMessageService.get(mailbox_id, id, token, db)


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_email_message(
    mailbox_id: UUID,
    id: UUID,
    token: MailboxToken,
    db: SessionDep,
) -> None:
    await EmailMessageService.delete(mailbox_id, id, token, db)
