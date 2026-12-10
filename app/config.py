from functools import lru_cache
from typing import Annotated, Self

from fastapi import Depends
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

CLOUDFLARE = "cloudflare"
AWS_SES = "aws-ses"
MAILGUN = "mailgun"
KNOWN_EMAIL_PROVIDERS = frozenset({CLOUDFLARE, AWS_SES, MAILGUN})


def _split_csv(value: object) -> object:
    """Allow list settings to be given as comma-separated env vars."""
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Temp Email"
    debug: bool = False
    database_url: str = "sqlite+aiosqlite:///./temp_email.db"

    # Mailboxes
    mailbox_domains: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["example.com"]
    )
    mailbox_ttl_minutes: int = Field(default=60, ge=1)
    cleanup_interval_seconds: int = Field(default=300, ge=10)
    max_email_size_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)

    # Inbound providers. Only enabled providers expose a webhook.
    enabled_email_providers: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [CLOUDFLARE]
    )

    cloudflare_webhook_secret: SecretStr | None = None

    mailgun_signing_key: SecretStr | None = None
    mailgun_timestamp_tolerance_seconds: int = Field(default=300, ge=1)

    aws_sns_topic_arns: Annotated[list[str], NoDecode] = Field(default_factory=list)
    aws_sns_auto_confirm_subscriptions: bool = True
    aws_ses_s3_bucket: str | None = None
    aws_region: str | None = None

    @field_validator(
        "mailbox_domains",
        "enabled_email_providers",
        "aws_sns_topic_arns",
        mode="before",
    )
    @classmethod
    def _parse_lists(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("mailbox_domains", "enabled_email_providers")
    @classmethod
    def _lowercase(cls, value: list[str]) -> list[str]:
        return [item.lower() for item in value]

    @model_validator(mode="after")
    def _check_providers(self) -> Self:
        if not self.mailbox_domains:
            raise ValueError("MAILBOX_DOMAINS must contain at least one domain")

        unknown = set(self.enabled_email_providers) - KNOWN_EMAIL_PROVIDERS
        if unknown:
            raise ValueError(f"Unknown email providers: {', '.join(sorted(unknown))}")

        # Fail fast: an enabled provider without credentials would be an open webhook.
        required = {
            CLOUDFLARE: ("CLOUDFLARE_WEBHOOK_SECRET", self.cloudflare_webhook_secret),
            MAILGUN: ("MAILGUN_SIGNING_KEY", self.mailgun_signing_key),
            AWS_SES: ("AWS_SNS_TOPIC_ARNS", self.aws_sns_topic_arns),
        }
        for provider in self.enabled_email_providers:
            env_name, value = required[provider]
            if not value or (
                isinstance(value, SecretStr) and not value.get_secret_value()
            ):
                raise ValueError(
                    f"{env_name} is required when the '{provider}' provider is enabled"
                )
        return self

    def is_provider_enabled(self, name: str) -> bool:
        return name in self.enabled_email_providers


@lru_cache
def get_settings() -> Settings:
    return Settings()


SettingsDep = Annotated[Settings, Depends(get_settings)]
