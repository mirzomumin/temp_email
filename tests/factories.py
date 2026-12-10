from datetime import UTC, datetime, timedelta

import factory
from async_factory_boy.factory.sqlalchemy import AsyncSQLAlchemyFactory

from src.models import Mailbox


class BaseFactory(AsyncSQLAlchemyFactory):
    class Meta:
        abstract = True
        sqlalchemy_session_persistence = "commit"


class MailboxFactory(BaseFactory):
    """Mailboxes are created by another system; tests only need them to exist."""

    class Meta:
        model = Mailbox

    address = factory.Sequence(lambda n: f"inbox{n}@example.com")
    token_hash = "0" * 64
    expires_at = factory.LazyFunction(lambda: datetime.now(UTC) + timedelta(hours=1))
