"""Provider-neutral inbound email errors.

They carry no HTTP semantics: ``src.services.inbound_email`` maps them to
HTTP responses.
"""


class EmailProviderError(Exception):
    """Base exception for inbound email provider failures."""


class InvalidEmailPayload(EmailProviderError):
    """The provider payload is invalid or cannot be parsed."""


class EmailTooLarge(InvalidEmailPayload):
    """The email exceeds the configured size limit."""


class EmailProviderAuthenticationError(EmailProviderError):
    """The provider request failed authentication."""
