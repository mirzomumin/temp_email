import hashlib
import hmac
import secrets
import string

LOCAL_PART_ALPHABET = string.ascii_lowercase + string.digits


def generate_mailbox_token() -> str:
    return secrets.token_urlsafe(32)


def hash_mailbox_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_mailbox_token(token: str, token_hash: str) -> bool:
    return hmac.compare_digest(hash_mailbox_token(token), token_hash)


def generate_local_part(length: int = 12) -> str:
    if length < 6:
        raise ValueError("Local part length must be at least 6")

    return "".join(secrets.choice(LOCAL_PART_ALPHABET) for _ in range(length))
