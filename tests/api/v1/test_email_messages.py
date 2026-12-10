from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import EmailMessage
from tests.factories import DEFAULT_MAILBOX_TOKEN, EmailMessageFactory, MailboxFactory

HEADERS = {"X-Mailbox-Token": DEFAULT_MAILBOX_TOKEN}


def url(mailbox_id: object, message_id: object | None = None) -> str:
    base = f"/api/v1/mailboxes/{mailbox_id}/messages"
    return base if message_id is None else f"{base}/{message_id}"


################### List ###################
async def test_list_returns_only_this_mailboxs_messages_newest_first(
    client: AsyncClient,
    mailbox_factory: type[MailboxFactory],
    email_message_factory: type[EmailMessageFactory],
) -> None:
    mailbox = await mailbox_factory.create()
    first = await email_message_factory.create(mailbox=mailbox, subject="first")
    second = await email_message_factory.create(mailbox=mailbox, subject="second")
    await email_message_factory.create(subject="someone else's")

    response = await client.get(url(mailbox.id), headers=HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [str(second.id), str(first.id)]
    assert set(body["items"][0]) == {
        "id",
        "sender",
        "subject",
        "is_read",
        "received_at",
    }


async def test_list_paginates(
    client: AsyncClient,
    mailbox_factory: type[MailboxFactory],
    email_message_factory: type[EmailMessageFactory],
) -> None:
    mailbox = await mailbox_factory.create()
    for _ in range(3):
        await email_message_factory.create(mailbox=mailbox)

    response = await client.get(
        url(mailbox.id), headers=HEADERS, params={"limit": 2, "offset": 2}
    )

    body = response.json()
    assert body["total"] == 3
    assert len(body["items"]) == 1
    assert (body["limit"], body["offset"]) == (2, 2)


async def test_list_filters_unread(
    client: AsyncClient,
    mailbox_factory: type[MailboxFactory],
    email_message_factory: type[EmailMessageFactory],
) -> None:
    mailbox = await mailbox_factory.create()
    await email_message_factory.create(mailbox=mailbox, is_read=True)
    unread = await email_message_factory.create(mailbox=mailbox)

    response = await client.get(
        url(mailbox.id), headers=HEADERS, params={"unread_only": True}
    )

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == str(unread.id)


async def test_list_rejects_out_of_range_limit(
    client: AsyncClient, mailbox_factory: type[MailboxFactory]
) -> None:
    mailbox = await mailbox_factory.create()

    response = await client.get(url(mailbox.id), headers=HEADERS, params={"limit": 101})

    assert response.status_code == 422


async def test_list_rejects_wrong_token(
    client: AsyncClient, mailbox_factory: type[MailboxFactory]
) -> None:
    mailbox = await mailbox_factory.create()

    response = await client.get(url(mailbox.id), headers={"X-Mailbox-Token": "wrong"})

    assert response.status_code == 401


################### Detail ###################
async def test_detail_returns_bodies_and_marks_as_read(
    client: AsyncClient,
    db: AsyncSession,
    email_message_factory: type[EmailMessageFactory],
) -> None:
    message = await email_message_factory.create()

    response = await client.get(url(message.mailbox_id, message.id), headers=HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["text_body"] == "Hello"
    assert body["html_body"] == "<p>Hello</p>"
    assert body["message_id"] == message.message_id
    assert body["is_read"] is True
    db.expunge_all()
    assert (await db.get(EmailMessage, message.id)).is_read is True


async def test_detail_of_another_mailboxs_message_returns_404(
    client: AsyncClient,
    mailbox_factory: type[MailboxFactory],
    email_message_factory: type[EmailMessageFactory],
) -> None:
    mailbox = await mailbox_factory.create()
    foreign_message = await email_message_factory.create()

    response = await client.get(url(mailbox.id, foreign_message.id), headers=HEADERS)

    assert response.status_code == 404


async def test_detail_returns_404_for_unknown_id(
    client: AsyncClient, mailbox_factory: type[MailboxFactory]
) -> None:
    mailbox = await mailbox_factory.create()

    response = await client.get(url(mailbox.id, uuid4()), headers=HEADERS)

    assert response.status_code == 404


################### Delete ###################
async def test_delete_removes_the_message(
    client: AsyncClient,
    db: AsyncSession,
    email_message_factory: type[EmailMessageFactory],
) -> None:
    message = await email_message_factory.create()

    response = await client.delete(url(message.mailbox_id, message.id), headers=HEADERS)

    assert response.status_code == 204
    db.expunge_all()
    assert await db.get(EmailMessage, message.id) is None


async def test_delete_of_another_mailboxs_message_keeps_it(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
    email_message_factory: type[EmailMessageFactory],
) -> None:
    mailbox = await mailbox_factory.create()
    foreign_message = await email_message_factory.create()

    response = await client.delete(url(mailbox.id, foreign_message.id), headers=HEADERS)

    assert response.status_code == 404
    db.expunge_all()
    assert await db.get(EmailMessage, foreign_message.id) is not None
