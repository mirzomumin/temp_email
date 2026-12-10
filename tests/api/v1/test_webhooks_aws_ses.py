import base64
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import NameOID
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dependencies.email_providers import get_aws_ses_provider
from src.infrastructure.email.parser import EmailParser
from src.infrastructure.email.providers import aws_ses
from src.infrastructure.email.providers.aws_ses import (
    AwsSesEmailProvider,
    SnsMessageVerifier,
)
from src.main import app
from src.models import EmailMessage
from tests.emails import build_raw_email
from tests.factories import MailboxFactory

URL = "/api/v1/webhooks/aws-ses"
TOPIC_ARN = "arn:aws:sns:us-east-1:123456789012:inbound-email"
CERT_URL = "https://sns.us-east-1.amazonaws.com/SimpleNotificationService-test.pem"
NOTIFICATION_FIELDS = (
    "Message",
    "MessageId",
    "Subject",
    "Timestamp",
    "TopicArn",
    "Type",
)
SUBSCRIPTION_FIELDS = (
    "Message",
    "MessageId",
    "SubscribeURL",
    "Timestamp",
    "Token",
    "TopicArn",
    "Type",
)

SnsSigner = Callable[..., dict]


@pytest.fixture
def sns(monkeypatch: pytest.MonkeyPatch) -> SnsSigner:
    """Signs SNS envelopes with a throwaway certificate served in place of AWS's."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sns.amazonaws.com")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem = certificate.public_bytes(Encoding.PEM)

    async def fetch_certificate(self: SnsMessageVerifier, url: str) -> bytes:
        return pem

    monkeypatch.setattr(SnsMessageVerifier, "_fetch_certificate", fetch_certificate)
    aws_ses._certificate_cache.clear()

    def sign(envelope_type: str = "Notification", **fields: str) -> dict:
        envelope = {
            "Type": envelope_type,
            "MessageId": "sns-message-1",
            "TopicArn": TOPIC_ARN,
            "Message": "",
            "Timestamp": "2026-12-10T00:00:00.000Z",
            "SignatureVersion": "2",
            "SigningCertURL": CERT_URL,
            **fields,
        }
        keys = (
            NOTIFICATION_FIELDS
            if envelope_type == "Notification"
            else SUBSCRIPTION_FIELDS
        )
        string_to_sign = "".join(
            f"{k}\n{envelope[k]}\n" for k in keys if envelope.get(k) is not None
        )
        envelope["Signature"] = base64.b64encode(
            key.sign(string_to_sign.encode(), padding.PKCS1v15(), hashes.SHA256())
        ).decode()
        return envelope

    return sign


def ses_notification(
    action: dict | None = None,
    content: bytes | None = None,
    virus: str = "PASS",
    recipients: list[str] | None = None,
) -> str:
    message: dict = {
        "notificationType": "Received",
        "mail": {"source": "erin@sender.org", "messageId": "ses-1"},
        "receipt": {
            "recipients": recipients or ["alice@example.com"],
            "action": action or {"type": "SNS", "encoding": "BASE64"},
            "virusVerdict": {"status": virus},
        },
    }
    if content is not None:
        message["content"] = base64.b64encode(content).decode()
    return json.dumps(message)


async def post(client: AsyncClient, envelope: dict):
    # SNS sends JSON as text/plain.
    return await client.post(
        URL, content=json.dumps(envelope), headers={"Content-Type": "text/plain"}
    )


async def all_messages(db: AsyncSession) -> list[EmailMessage]:
    return list((await db.execute(select(EmailMessage))).scalars())


################### Authentication ###################
async def test_rejects_a_tampered_message(
    client: AsyncClient, db: AsyncSession, sns: SnsSigner
) -> None:
    envelope = sns(Message=ses_notification(content=build_raw_email()))
    envelope["Message"] = envelope["Message"].replace("erin", "mallory")

    response = await post(client, envelope)

    assert response.status_code == 401
    assert await all_messages(db) == []


async def test_rejects_a_topic_that_is_not_allowed(
    client: AsyncClient, sns: SnsSigner
) -> None:
    envelope = sns(TopicArn="arn:aws:sns:us-east-1:999999999999:other")

    response = await post(client, envelope)

    assert response.status_code == 401


@pytest.mark.parametrize(
    "cert_url",
    [
        "http://sns.us-east-1.amazonaws.com/cert.pem",
        "https://sns.us-east-1.amazonaws.com.evil.com/cert.pem",
        "https://evil.com/sns.us-east-1.amazonaws.com/cert.pem",
        "https://sns.us-east-1.amazonaws.com/cert.txt",
    ],
)
async def test_rejects_untrusted_certificate_urls(
    client: AsyncClient, sns: SnsSigner, cert_url: str
) -> None:
    envelope = sns(SigningCertURL=cert_url)

    response = await post(client, envelope)

    assert response.status_code == 401


################### SNS lifecycle ###################
async def test_confirms_subscriptions(
    client: AsyncClient, sns: SnsSigner, monkeypatch: pytest.MonkeyPatch
) -> None:
    confirmed: list[str] = []

    async def confirm(self: SnsMessageVerifier, envelope: dict) -> None:
        confirmed.append(envelope["SubscribeURL"])

    monkeypatch.setattr(SnsMessageVerifier, "confirm_subscription", confirm)
    subscribe_url = "https://sns.us-east-1.amazonaws.com/?Action=ConfirmSubscription"
    envelope = sns(
        "SubscriptionConfirmation", SubscribeURL=subscribe_url, Token="token"
    )

    response = await post(client, envelope)

    assert response.status_code == 200
    assert response.json()["status"] == "subscription_confirmed"
    assert confirmed == [subscribe_url]


async def test_ignores_the_ses_setup_notification(
    client: AsyncClient, sns: SnsSigner
) -> None:
    envelope = sns(
        Message=json.dumps({"notificationType": "AMAZON_SES_SETUP_NOTIFICATION"})
    )

    response = await post(client, envelope)

    assert response.status_code == 200
    assert response.json()["status"] == "ignored"


################### Delivery ###################
async def test_delivers_content_embedded_by_the_sns_action(
    client: AsyncClient,
    db: AsyncSession,
    sns: SnsSigner,
    mailbox_factory: type[MailboxFactory],
) -> None:
    alice = await mailbox_factory.create(address="alice@example.com")
    bob = await mailbox_factory.create(address="bob@test.dev")
    envelope = sns(
        Message=ses_notification(
            content=build_raw_email(),
            recipients=["alice@example.com", "bob@test.dev"],
        )
    )

    response = await post(client, envelope)

    assert response.status_code == 200
    assert [d["status"] for d in response.json()["deliveries"]] == [
        "accepted",
        "accepted",
    ]
    messages = await all_messages(db)
    assert {m.mailbox_id for m in messages} == {alice.id, bob.id}
    assert {m.sender for m in messages} == {"erin@sender.org"}
    assert {m.subject for m in messages} == {"Café"}


async def test_drops_messages_that_failed_the_virus_scan(
    client: AsyncClient,
    db: AsyncSession,
    sns: SnsSigner,
    mailbox_factory: type[MailboxFactory],
) -> None:
    await mailbox_factory.create(address="alice@example.com")
    envelope = sns(Message=ses_notification(content=build_raw_email(), virus="FAIL"))

    response = await post(client, envelope)

    assert response.status_code == 200
    assert response.json()["deliveries"] == []
    assert await all_messages(db) == []


class FakeStorage:
    def __init__(self, objects: dict[tuple[str, str], bytes]) -> None:
        self.objects = objects

    async def get_object(self, bucket: str, key: str, *, max_bytes: int) -> bytes:
        return self.objects[(bucket, key)]


@pytest.fixture
def s3_provider() -> AwsSesEmailProvider:
    provider = AwsSesEmailProvider(
        EmailParser(),
        max_size_bytes=1024 * 1024,
        object_storage=FakeStorage({("inbound", "emails/1"): build_raw_email()}),
        bucket_name="inbound",
    )
    app.dependency_overrides[get_aws_ses_provider] = lambda: provider
    return provider


async def test_delivers_content_stored_by_the_s3_action(
    client: AsyncClient,
    db: AsyncSession,
    sns: SnsSigner,
    mailbox_factory: type[MailboxFactory],
    s3_provider: AwsSesEmailProvider,
) -> None:
    await mailbox_factory.create(address="alice@example.com")
    action = {"type": "S3", "bucketName": "inbound", "objectKey": "emails/1"}
    envelope = sns(Message=ses_notification(action=action))

    response = await post(client, envelope)

    assert response.status_code == 200
    [message] = await all_messages(db)
    assert message.subject == "Café"


async def test_refuses_objects_outside_the_configured_bucket(
    client: AsyncClient, sns: SnsSigner, s3_provider: AwsSesEmailProvider
) -> None:
    action = {"type": "S3", "bucketName": "someone-elses", "objectKey": "emails/1"}
    envelope = sns(Message=ses_notification(action=action))

    response = await post(client, envelope)

    assert response.status_code == 400


async def test_s3_action_without_a_configured_bucket_is_rejected(
    client: AsyncClient, sns: SnsSigner
) -> None:
    action = {"type": "S3", "bucketName": "inbound", "objectKey": "emails/1"}
    envelope = sns(Message=ses_notification(action=action))

    response = await post(client, envelope)

    assert response.status_code == 400
    assert "AWS_SES_S3_BUCKET" in response.json()["detail"]
