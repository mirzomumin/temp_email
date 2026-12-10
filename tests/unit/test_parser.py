import pytest

from src.domain.email.exceptions import EmailTooLarge, InvalidEmailPayload
from src.infrastructure.email.parser import EmailParser
from tests.emails import build_raw_email


def test_parses_headers_and_bodies_and_skips_attachments() -> None:
    raw = build_raw_email()

    email = EmailParser().parse(raw, sender="bob@sender.org", recipient="a@example.com")

    assert email.sender == "bob@sender.org"
    assert email.recipient == "a@example.com"
    assert email.subject == "Café"
    assert email.message_id == "<m1@sender.org>"
    assert email.text_body.strip() == "Hello plain"
    assert email.html_body.strip() == "<p>Hello html</p>"
    assert email.raw_email == raw


def test_falls_back_to_the_from_header_without_an_envelope_sender() -> None:
    email = EmailParser().parse(build_raw_email(), sender="", recipient="a@b")

    assert email.sender == "Bob <bob@sender.org>"


def test_single_part_message() -> None:
    raw = b"Subject: hi\r\nContent-Type: text/plain\r\n\r\nbody"

    email = EmailParser().parse(raw, sender="a@b", recipient="c@d")

    assert email.text_body == "body"
    assert email.html_body is None
    assert email.message_id is None


def test_decodes_unknown_charsets_best_effort() -> None:
    raw = build_raw_email(html_charset="x-unknown")

    email = EmailParser().parse(raw, sender="a@b", recipient="c@d")

    assert email.html_body.strip() == "<p>Hello html</p>"


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"  \r\n", id="whitespace"),
        pytest.param(b"\r\nno headers at all", id="no-headers"),
    ],
)
def test_rejects_invalid_emails(raw: bytes) -> None:
    with pytest.raises(InvalidEmailPayload):
        EmailParser().parse(raw, sender="a@b", recipient="c@d")


def test_enforces_the_size_limit() -> None:
    with pytest.raises(EmailTooLarge):
        EmailParser(max_size_bytes=100).parse(
            build_raw_email(), sender="a@b", recipient="c@d"
        )
