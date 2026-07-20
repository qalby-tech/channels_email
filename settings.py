from pydantic import BaseModel, EmailStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class SMTPSettings(BaseModel):
    """Outbound SMTP configuration."""

    # SMTP server hostname. Left unset, /send returns 503 until configured
    # (so the pod doesn't crash-loop on an un-provisioned cluster).
    host: str | None = None
    port: int = 587
    # Auth is optional — some relays accept unauthenticated in-network mail.
    username: str | None = None
    password: str | None = None
    # STARTTLS on a cleartext port (587). Set use_tls instead for implicit
    # TLS (465). The two are mutually exclusive.
    starttls: bool = True
    use_tls: bool = False
    # The From address. Defaults to the platform admin; overridden via env.
    sender: EmailStr


class Settings(BaseSettings):
    """Application settings, sourced from environment variables.

    Nested fields use a double-underscore delimiter, e.g. the SMTP host is
    read from ``SMTP__HOST`` and the sender from ``SMTP__SENDER``.
    """

    model_config = SettingsConfigDict(
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    smtp: SMTPSettings

    # Shared secret guarding POST /send. When set, callers must present it in
    # the X-Channel-Token header; when empty (the default) /send is open to
    # any in-cluster caller — the service is ClusterIP-only either way.
    send_token: str | None = None

    app_host: str = "0.0.0.0"
    app_port: int = 8080


settings = Settings()
