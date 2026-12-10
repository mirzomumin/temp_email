from functools import lru_cache
from typing import Annotated, Self

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

CLOUDFLARE = "cloudflare"
AWS_SES = "aws-ses"
MAILGUN = "mailgun"
EMAIL_PROVIDERS = frozenset({CLOUDFLARE, AWS_SES, MAILGUN})


class Settings(BaseSettings):
    DATABASE_URL: str

    # Mailboxes
    MAILBOX_DOMAINS: Annotated[list[str], NoDecode] = ["example.com"]
    MAILBOX_TTL_MINUTES: int = 60
    MAILBOX_CLEANUP_INTERVAL_SECONDS: int = 300
    MAX_EMAIL_SIZE_BYTES: int = 10 * 1024 * 1024  # 10 MiB

    # Inbound email providers: only enabled providers accept webhooks.
    ENABLED_EMAIL_PROVIDERS: Annotated[list[str], NoDecode] = []

    CLOUDFLARE_WEBHOOK_SECRET: SecretStr | None = None

    MAILGUN_SIGNING_KEY: SecretStr | None = None
    MAILGUN_TIMESTAMP_TOLERANCE_SECONDS: int = 300

    AWS_SNS_TOPIC_ARNS: Annotated[list[str], NoDecode] = []
    AWS_SNS_AUTO_CONFIRM_SUBSCRIPTIONS: bool = True
    AWS_SES_S3_BUCKET: str | None = None
    AWS_REGION: str | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )

    @field_validator(
        "MAILBOX_DOMAINS",
        "ENABLED_EMAIL_PROVIDERS",
        "AWS_SNS_TOPIC_ARNS",
        mode="before",
    )
    @classmethod
    def split_comma_separated(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("MAILBOX_DOMAINS", "ENABLED_EMAIL_PROVIDERS")
    @classmethod
    def lowercase(cls, value: list[str]) -> list[str]:
        return [item.lower() for item in value]

    @model_validator(mode="after")
    def check_email_providers(self) -> Self:
        if not self.MAILBOX_DOMAINS:
            raise ValueError("MAILBOX_DOMAINS must contain at least one domain")

        unknown = set(self.ENABLED_EMAIL_PROVIDERS) - EMAIL_PROVIDERS
        if unknown:
            raise ValueError(f"Unknown email providers: {', '.join(sorted(unknown))}")

        # An enabled provider without credentials would be an open webhook.
        credentials = {
            CLOUDFLARE: ("CLOUDFLARE_WEBHOOK_SECRET", self.CLOUDFLARE_WEBHOOK_SECRET),
            MAILGUN: ("MAILGUN_SIGNING_KEY", self.MAILGUN_SIGNING_KEY),
            AWS_SES: ("AWS_SNS_TOPIC_ARNS", self.AWS_SNS_TOPIC_ARNS),
        }
        for provider in self.ENABLED_EMAIL_PROVIDERS:
            name, value = credentials[provider]
            if isinstance(value, SecretStr):
                value = value.get_secret_value()
            if not value:
                raise ValueError(f"{name} is required to enable '{provider}'")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
