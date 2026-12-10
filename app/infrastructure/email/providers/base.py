from abc import ABC, abstractmethod

from app.domain.email.entities import IncomingEmail


class InboundEmailProvider[PayloadT](ABC):
    """Translates one provider's webhook payload into ``IncomingEmail`` objects.

    Providers are *not* an authentication boundary: the webhook route must
    authenticate the request before handing the payload to ``receive``.

    ``receive`` returns one ``IncomingEmail`` per envelope recipient, because
    SES and Mailgun can deliver a single message to several addresses.
    """

    @abstractmethod
    async def receive(self, payload: PayloadT) -> list[IncomingEmail]:
        """Normalize a provider-specific payload into IncomingEmail objects."""
        raise NotImplementedError
