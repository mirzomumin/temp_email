import hashlib
import hmac
import time
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import EmailMessage
from tests.emails import build_raw_email
from tests.factories import MailboxFactory

URL = "/api/v1/webhooks/mailgun"
SIGNING_KEY = b"mailgun-test-key"


def signature(timestamp: int | None = None, token: str | None = None) -> dict:
    timestamp_value = str(int(time.time()) if timestamp is None else timestamp)
    token_value = token or uuid4().hex  # unique: the verifier rejects replays
    digest = hmac.new(
        SIGNING_KEY, f"{timestamp_value}{token_value}".encode(), hashlib.sha256
    ).hexdigest()
    return {"timestamp": timestamp_value, "token": token_value, "signature": digest}


def parsed_form(recipient: str = "alice@example.com") -> dict:
    return {
        "recipient": recipient,
        "sender": "carol@sender.org",
        "subject": "From Mailgun",
        "body-plain": "plain body",
        "body-html": "<b>html body</b>",
        "Message-Id": "<mg-1@sender.org>",
    }


async def all_messages(db: AsyncSession) -> list[EmailMessage]:
    return list((await db.execute(select(EmailMessage))).scalars())


################### Authentication ###################
async def test_rejects_an_invalid_signature(
    client: AsyncClient, db: AsyncSession, mailbox_factory: type[MailboxFactory]
) -> None:
    await mailbox_factory.create(address="alice@example.com")
    form = {**parsed_form(), **signature(), "signature": "0" * 64}

    response = await client.post(URL, data=form)

    assert response.status_code == 401
    assert await all_messages(db) == []


async def test_rejects_a_stale_timestamp(client: AsyncClient) -> None:
    form = {**parsed_form(), **signature(timestamp=int(time.time()) - 3600)}

    response = await client.post(URL, data=form)

    assert response.status_code == 401


async def test_rejects_a_replayed_token(
    client: AsyncClient, mailbox_factory: type[MailboxFactory]
) -> None:
    await mailbox_factory.create(address="alice@example.com")
    form = {**parsed_form(), **signature()}
    assert (await client.post(URL, data=form)).status_code == 200

    response = await client.post(URL, data=form)

    assert response.status_code == 401


async def test_rejects_missing_signature_fields(client: AsyncClient) -> None:
    response = await client.post(URL, data=parsed_form())

    assert response.status_code == 401


################### Delivery ###################
async def test_delivers_parsed_fields_to_every_recipient(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
) -> None:
    alice = await mailbox_factory.create(address="alice@example.com")
    bob = await mailbox_factory.create(address="bob@test.dev")
    form = {
        **parsed_form("alice@example.com, bob@test.dev, nobody@example.com"),
        **signature(),
    }

    response = await client.post(URL, data=form)

    assert response.status_code == 200
    assert [d["status"] for d in response.json()["deliveries"]] == [
        "accepted",
        "accepted",
        "mailbox_not_found",
    ]
    messages = {m.mailbox_id: m for m in await all_messages(db)}
    assert set(messages) == {alice.id, bob.id}
    message = messages[alice.id]
    assert message.subject == "From Mailgun"
    assert message.text_body == "plain body"
    assert message.html_body == "<b>html body</b>"
    assert message.message_id == "<mg-1@sender.org>"


async def test_mime_route_parses_the_raw_message(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
) -> None:
    await mailbox_factory.create(address="alice@example.com")
    form = {
        "recipient": "alice@example.com",
        "sender": "bob@sender.org",
        "body-mime": build_raw_email(message_id="<mime-1@sender.org>").decode(),
        **signature(),
    }

    response = await client.post(
        f"{URL}/mime",
        data=form,
        files={"attachment-1": ("notes.txt", b"attachment", "text/plain")},
    )

    assert response.status_code == 200
    [message] = await all_messages(db)
    assert message.subject == "Café"
    assert message.text_body.strip() == "Hello plain"
    assert message.message_id == "<mime-1@sender.org>"


@pytest.mark.parametrize("missing", ["recipient", "sender"])
async def test_rejects_payload_without_required_fields(
    client: AsyncClient, missing: str
) -> None:
    form = {**parsed_form(), **signature()}
    del form[missing]

    response = await client.post(URL, data=form)

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid Mailgun email payload"
