from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import verify_mailbox_token
from src.models import EmailMessage, Mailbox
from src.services.mailbox import MailboxService
from tests.factories import DEFAULT_MAILBOX_TOKEN, EmailMessageFactory, MailboxFactory

URL = "/api/v1/mailboxes"
HEADERS = {"X-Mailbox-Token": DEFAULT_MAILBOX_TOKEN}


################### Domains ###################
async def test_domain_list_returns_configured_domains(client: AsyncClient) -> None:
    response = await client.get(f"{URL}/domains")

    assert response.status_code == 200
    assert response.json() == {"domains": ["example.com", "test.dev"]}


################### Create ###################
async def test_create_with_random_address(
    client: AsyncClient, db: AsyncSession
) -> None:
    response = await client.post(URL, json={})

    assert response.status_code == 201
    body = response.json()
    local_part, domain = body["address"].split("@")
    assert domain == "example.com"
    assert len(local_part) == 12
    mailbox = await db.get(Mailbox, body["id"])
    assert mailbox is not None
    assert mailbox.token_hash != body["token"]
    assert verify_mailbox_token(body["token"], mailbox.token_hash)


async def test_create_with_chosen_address_is_lowercased(client: AsyncClient) -> None:
    response = await client.post(
        URL, json={"local_part": "Alice", "domain": "Test.Dev"}
    )

    assert response.status_code == 201
    assert response.json()["address"] == "alice@test.dev"


async def test_create_sets_expiry_from_ttl(client: AsyncClient) -> None:
    response = await client.post(URL, json={})

    body = response.json()
    created_at = datetime.fromisoformat(body["created_at"])
    expires_at = datetime.fromisoformat(body["expires_at"])
    assert timedelta(minutes=59) < expires_at - created_at < timedelta(minutes=61)


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"local_part": ""}, id="blank"),
        pytest.param({"local_part": "a" * 65}, id="too-long"),
        pytest.param({"local_part": "a+b"}, id="plus"),
        pytest.param({"local_part": ".alice"}, id="leading-dot"),
        pytest.param({"local_part": "alice@x"}, id="at-sign"),
        pytest.param({"local_part": "a..b"}, id="consecutive-dots"),
        pytest.param({"domain": "evil.com"}, id="unknown-domain"),
    ],
)
async def test_create_rejects_invalid_payload(
    client: AsyncClient, payload: dict
) -> None:
    response = await client.post(URL, json=payload)

    assert response.status_code == 422


async def test_create_duplicate_address_returns_conflict(
    client: AsyncClient, mailbox_factory: type[MailboxFactory]
) -> None:
    await mailbox_factory.create(address="alice@example.com")

    response = await client.post(URL, json={"local_part": "ALICE"})

    assert response.status_code == 409
    assert response.json()["detail"] == "Mailbox already exists"


async def test_create_reuses_the_address_of_an_expired_mailbox(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
) -> None:
    expired = await mailbox_factory.create(
        address="alice@example.com",
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )

    response = await client.post(URL, json={"local_part": "alice"})

    assert response.status_code == 201
    assert response.json()["id"] != str(expired.id)
    db.expunge_all()
    assert await db.get(Mailbox, expired.id) is None


################### Detail ###################
async def test_detail_returns_message_counts(
    client: AsyncClient,
    mailbox_factory: type[MailboxFactory],
    email_message_factory: type[EmailMessageFactory],
) -> None:
    mailbox = await mailbox_factory.create()
    await email_message_factory.create(mailbox=mailbox, is_read=True)
    await email_message_factory.create(mailbox=mailbox)
    await email_message_factory.create()  # another mailbox

    response = await client.get(f"{URL}/{mailbox.id}", headers=HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["address"] == mailbox.address
    assert body["message_count"] == 2
    assert body["unread_count"] == 1
    assert "token" not in body


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({"X-Mailbox-Token": "wrong"}, id="wrong-token"),
        pytest.param({"X-Mailbox-Token": ""}, id="empty-token"),
    ],
)
async def test_detail_rejects_invalid_token(
    client: AsyncClient, mailbox_factory: type[MailboxFactory], headers: dict
) -> None:
    mailbox = await mailbox_factory.create()

    response = await client.get(f"{URL}/{mailbox.id}", headers=headers)

    assert response.status_code == 401


async def test_detail_requires_token_header(
    client: AsyncClient, mailbox_factory: type[MailboxFactory]
) -> None:
    mailbox = await mailbox_factory.create()

    response = await client.get(f"{URL}/{mailbox.id}")

    assert response.status_code == 422


async def test_detail_returns_404_for_unknown_id(client: AsyncClient) -> None:
    response = await client.get(f"{URL}/{uuid4()}", headers=HEADERS)

    assert response.status_code == 404


async def test_detail_returns_410_for_expired_mailbox(
    client: AsyncClient, mailbox_factory: type[MailboxFactory]
) -> None:
    mailbox = await mailbox_factory.create(
        expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )

    response = await client.get(f"{URL}/{mailbox.id}", headers=HEADERS)

    assert response.status_code == 410


async def test_expired_mailbox_with_wrong_token_returns_401(
    client: AsyncClient, mailbox_factory: type[MailboxFactory]
) -> None:
    mailbox = await mailbox_factory.create(
        expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )

    response = await client.get(
        f"{URL}/{mailbox.id}", headers={"X-Mailbox-Token": "wrong"}
    )

    assert response.status_code == 401


################### Delete ###################
async def test_delete_removes_mailbox_with_its_messages(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
    email_message_factory: type[EmailMessageFactory],
) -> None:
    mailbox = await mailbox_factory.create()
    await email_message_factory.create(mailbox=mailbox)

    response = await client.delete(f"{URL}/{mailbox.id}", headers=HEADERS)

    assert response.status_code == 204
    db.expunge_all()
    assert await db.get(Mailbox, mailbox.id) is None
    count = await db.scalar(
        select(func.count())
        .select_from(EmailMessage)
        .where(EmailMessage.mailbox_id == mailbox.id)
    )
    assert count == 0


async def test_delete_with_wrong_token_keeps_mailbox(
    client: AsyncClient,
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
) -> None:
    mailbox = await mailbox_factory.create()

    response = await client.delete(
        f"{URL}/{mailbox.id}", headers={"X-Mailbox-Token": "wrong"}
    )

    assert response.status_code == 401
    db.expunge_all()
    assert await db.get(Mailbox, mailbox.id) is not None


async def test_delete_returns_404_for_unknown_id(client: AsyncClient) -> None:
    response = await client.delete(f"{URL}/{uuid4()}", headers=HEADERS)

    assert response.status_code == 404


################### Cleanup ###################
async def test_purge_expired_removes_only_expired_mailboxes(
    db: AsyncSession,
    mailbox_factory: type[MailboxFactory],
    email_message_factory: type[EmailMessageFactory],
) -> None:
    expired = await mailbox_factory.create(
        expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )
    await email_message_factory.create(mailbox=expired)
    active = await mailbox_factory.create()

    purged = await MailboxService.purge_expired(db)

    assert purged == 1
    db.expunge_all()
    assert await db.get(Mailbox, expired.id) is None
    assert await db.get(Mailbox, active.id) is not None
    assert await db.scalar(select(func.count()).select_from(EmailMessage)) == 0
