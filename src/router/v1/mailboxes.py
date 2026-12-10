from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, status

from src.db.session import SessionDep
from src.schemas.mailbox import (
    CreateMailboxRequest,
    CreateMailboxResponse,
    DomainListResponse,
    MailboxDetailResponse,
)
from src.services.mailbox import MailboxService

router = APIRouter(
    prefix="/mailboxes",
    tags=["Mailbox"],
)

MailboxToken = Annotated[str, Header(alias="X-Mailbox-Token")]


@router.get("/domains")
async def get_domain_list() -> DomainListResponse:
    return MailboxService.domains()


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_mailbox(
    data: CreateMailboxRequest,
    db: SessionDep,
) -> CreateMailboxResponse:
    return await MailboxService.add(data, db)


@router.get("/{id}")
async def get_mailbox_detail(
    id: UUID,
    token: MailboxToken,
    db: SessionDep,
) -> MailboxDetailResponse:
    return await MailboxService.get(id, token, db)


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mailbox(
    id: UUID,
    token: MailboxToken,
    db: SessionDep,
) -> None:
    await MailboxService.delete(id, token, db)
