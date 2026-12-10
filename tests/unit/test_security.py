import pytest

from src.core.security import (
    LOCAL_PART_ALPHABET,
    generate_local_part,
    generate_mailbox_token,
    hash_mailbox_token,
    verify_mailbox_token,
)


def test_mailbox_token_is_random() -> None:
    assert generate_mailbox_token() != generate_mailbox_token()


def test_mailbox_token_hash_is_deterministic_sha256() -> None:
    token = generate_mailbox_token()

    assert hash_mailbox_token(token) == hash_mailbox_token(token)
    assert len(hash_mailbox_token(token)) == 64
    assert hash_mailbox_token(token) != token


def test_verify_mailbox_token() -> None:
    token = generate_mailbox_token()
    token_hash = hash_mailbox_token(token)

    assert verify_mailbox_token(token, token_hash)
    assert not verify_mailbox_token("other-token", token_hash)


def test_generate_local_part() -> None:
    local_part = generate_local_part()

    assert len(local_part) == 12
    assert set(local_part) <= set(LOCAL_PART_ALPHABET)
    assert len(generate_local_part(20)) == 20


def test_generate_local_part_rejects_short_length() -> None:
    with pytest.raises(ValueError, match="at least 6"):
        generate_local_part(5)
