import base64
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.models import EmailMessage, Mailbox
from tests.emails import build_raw_email
from tests.factories import MailboxFactory

URL = "/api/v1/webhooks/cloudflare"
AUTH = {"Authorization": "Bearer cloudflare-test-secret"}


def payload(recipient: str = "alice@example.com", **kwargs: object) -> dict:
    raw = build_raw_email(to=recipient, **kwargs)  # type: ignore[arg-type]
    return {
        "sender": "bob@sender.org",
        "recipient": recipient,
        "raw_email": base64.b64encode(raw).decode(),
    }


async def messages_of(db: AsyncSession, mailbox: Mailbox) -> list[EmailMessage]:
    result = await db.execute(
        select(EmailMessage).where(EmailMessage.mailbox_id == mailbox.id)
    )
    return list(result.scalars())


################### Authentication ###################
@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="missing"),
        pytest.param({"Authorization": "Bearer wrong"}, id="wrong-secret"),
        pytest.param(
            {"Authorization": "Basic cloudflare-test-secret"}, id="wrong-scheme"
        ),
    ],
)
async def test_rejects_unauthenticated_requests(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
    headers: dict,
) -> None:
    mailbox = await mailbox_factory.create(address="alice@example.com")

    response = await client.post(URL, json=payload(), headers=headers)

    assert response.status_code == 401
    assert response.json() == {"detail": "Webhook authentication failed"}
    assert await messages_of(db, mailbox) == []


async def test_authenticates_before_validating_the_payload(client: AsyncClient) -> None:
    response = await client.post(URL, content=b"not json")

    assert response.status_code == 401


async def test_returns_404_when_provider_is_disabled(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ENABLED_EMAIL_PROVIDERS", ["mailgun"])

    response = await client.post(URL, json=payload(), headers=AUTH)

    assert response.status_code == 404


################### Delivery ###################
async def test_delivers_the_parsed_email(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
) -> None:
    mailbox = await mailbox_factory.create(address="alice@example.com")

    response = await client.post(
        URL, json=payload(recipient="Alice <ALICE@Example.com>"), headers=AUTH
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "processed",
        "accepted": True,
        "deliveries": [
            {"recipient": "Alice <ALICE@Example.com>", "status": "accepted"}
        ],
    }
    [message] = await messages_of(db, mailbox)
    assert message.sender == "bob@sender.org"
    assert message.recipient == "alice@example.com"
    assert message.subject == "Café"
    assert message.message_id == "<m1@sender.org>"
    assert message.text_body.strip() == "Hello plain"
    assert message.html_body.strip() == "<p>Hello html</p>"


async def test_decodes_html_with_an_unknown_charset(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
) -> None:
    mailbox = await mailbox_factory.create(address="alice@example.com")

    response = await client.post(
        URL, json=payload(html_charset="bogus-charset"), headers=AUTH
    )

    assert response.status_code == 200
    [message] = await messages_of(db, mailbox)
    assert message.html_body.strip() == "<p>Hello html</p>"


async def test_redelivery_of_the_same_message_is_a_duplicate(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
) -> None:
    mailbox = await mailbox_factory.create(address="alice@example.com")
    await client.post(URL, json=payload(), headers=AUTH)

    response = await client.post(URL, json=payload(), headers=AUTH)

    assert response.status_code == 200
    assert response.json()["deliveries"][0]["status"] == "duplicate"
    assert len(await messages_of(db, mailbox)) == 1


async def test_unknown_recipient_is_acknowledged_but_not_accepted(
    client: AsyncClient,
) -> None:
    response = await client.post(
        URL, json=payload(recipient="nobody@example.com"), headers=AUTH
    )

    assert response.status_code == 200
    assert response.json()["accepted"] is False
    assert response.json()["deliveries"][0]["status"] == "mailbox_not_found"


async def test_expired_mailbox_does_not_receive_mail(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
) -> None:
    mailbox = await mailbox_factory.create(
        address="alice@example.com",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )

    response = await client.post(URL, json=payload(), headers=AUTH)

    assert response.json()["deliveries"][0]["status"] == "mailbox_expired"
    assert await messages_of(db, mailbox) == []


################### Invalid payloads ###################
@pytest.mark.parametrize(
    ("body", "detail"),
    [
        pytest.param(b"not json", "Body is not valid JSON", id="not-json"),
        pytest.param(b"[]", "Expected a JSON object", id="not-an-object"),
        pytest.param(
            b'{"sender": "a@b"}',
            "Invalid Cloudflare email payload",
            id="missing-fields",
        ),
        pytest.param(
            b'{"sender": "a@b", "recipient": "c@d", "raw_email": "!!"}',
            "Invalid Cloudflare email payload",
            id="bad-base64",
        ),
        pytest.param(
            b'{"sender": "a@b", "recipient": "c@d", "raw_email": ""}',
            "Email is empty",
            id="empty-email",
        ),
    ],
)
async def test_rejects_invalid_payload(
    client: AsyncClient, body: bytes, detail: str
) -> None:
    response = await client.post(URL, content=body, headers=AUTH)

    assert response.status_code == 400
    assert response.json()["detail"] == detail


async def test_rejects_emails_over_the_size_limit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MAX_EMAIL_SIZE_BYTES", 256)

    response = await client.post(URL, json=payload(), headers=AUTH)

    assert response.status_code == 413
