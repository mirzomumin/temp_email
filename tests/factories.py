from datetime import UTC, datetime, timedelta

import factory
from async_factory_boy.factory.sqlalchemy import AsyncSQLAlchemyFactory

from src.core.security import hash_mailbox_token
from src.models import EmailMessage, Mailbox

DEFAULT_MAILBOX_TOKEN = "mailbox-test-token"


class BaseFactory(AsyncSQLAlchemyFactory):
    class Meta:
        abstract = True
        sqlalchemy_session_persistence = "commit"


class MailboxFactory(BaseFactory):
    class Meta:
        model = Mailbox

    class Params:
        # Transient: never reaches the model, only feeds `token_hash`.
        token = DEFAULT_MAILBOX_TOKEN

    address = factory.Sequence(lambda n: f"inbox{n}@example.com")
    token_hash = factory.LazyAttribute(lambda obj: hash_mailbox_token(obj.token))
    expires_at = factory.LazyFunction(lambda: datetime.now(UTC) + timedelta(hours=1))


class EmailMessageFactory(BaseFactory):
    class Meta:
        model = EmailMessage

    mailbox = factory.SubFactory(MailboxFactory)
    message_id = factory.Sequence(lambda n: f"<message-{n}@sender.org>")
    sender = "Bob <bob@sender.org>"
    recipient = "inbox@example.com"
    subject = factory.Sequence(lambda n: f"Subject {n}")
    text_body = "Hello"
    html_body = "<p>Hello</p>"
    is_read = False
