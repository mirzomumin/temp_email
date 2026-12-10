"""Domain errors. HTTP status codes are assigned in ``app.main``, not here."""


# --- Inbound providers -------------------------------------------------------


class EmailProviderError(Exception):
    """Base exception for inbound email provider failures."""


class InvalidEmailPayload(EmailProviderError):
    """The provider payload is invalid or cannot be parsed."""


class EmailTooLarge(InvalidEmailPayload):
    """The email exceeds the configured size limit."""


class EmailProviderAuthenticationError(EmailProviderError):
    """The provider request failed authentication."""


class EmailProviderNotEnabled(EmailProviderError):
    """The provider's webhook is disabled in configuration."""


# --- Mailboxes ---------------------------------------------------------------


class MailboxError(Exception):
    """Base exception for mailbox operations."""


class MailboxNotFound(MailboxError):
    pass


class MailboxExpired(MailboxError):
    pass


class MailboxAlreadyExists(MailboxError):
    pass


class InvalidMailboxToken(MailboxError):
    pass


class InvalidMailboxAddress(MailboxError):
    pass


class DomainNotAllowed(MailboxError):
    pass


class MessageNotFound(MailboxError):
    pass
