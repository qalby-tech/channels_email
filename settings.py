from pydantic import BaseModel, EmailStr, Field, TypeAdapter, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

# Security modes the channel speaks. starttls upgrades a cleartext port (587),
# tls is implicit TLS from the first byte (465), none sends in the clear.
SECURITY_MODES = ("starttls", "tls", "none")

_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off"}

_email = TypeAdapter(EmailStr)


class SMTPInvalid(ValueError):
    """The smtp block holds a value /send can't use. ``field`` names it."""

    def __init__(self, field: str):
        super().__init__(field)
        self.field = field


class RawSMTP(BaseModel):
    """The smtp block exactly as the environment gave it.

    Every field is a plain string (or None when the variable is absent), so
    no value can fail at import and crash-loop the pod: /send builds and
    validates SMTPSettings from it on each call (``parse``). An empty string
    is kept as given and judged as a value, never treated as unset.
    """

    host: str | None = None
    port: str | None = None
    username: str | None = None
    password: str | None = None
    sender: str | None = None
    # One word: starttls | tls | none. When absent, the two booleans below
    # decide (the ExternalSecret template renders those).
    security: str | None = None
    starttls: str | None = None
    use_tls: str | None = None


class SMTPSettings(BaseModel):
    """A validated smtp block, built per /send from RawSMTP."""

    host: str
    port: int
    username: str | None = None
    password: str | None = None
    sender: str
    security: str  # one of SECURITY_MODES


def _flag(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    word = value.strip().lower()
    if word in _TRUE:
        return True
    if word in _FALSE:
        return False
    raise SMTPInvalid("security")


def _security(raw: RawSMTP) -> str:
    if raw.security is not None:
        word = raw.security.strip().lower()
        if word not in SECURITY_MODES:
            raise SMTPInvalid("security")
        return word
    # Unset everywhere keeps the old default: STARTTLS.
    starttls = _flag(raw.starttls, default=True)
    use_tls = _flag(raw.use_tls, default=False)
    if use_tls and starttls and raw.starttls is not None:
        # Both written out as true: implicit TLS and STARTTLS exclude each other.
        raise SMTPInvalid("security")
    if use_tls:
        return "tls"
    return "starttls" if starttls else "none"


def parse(raw: RawSMTP) -> SMTPSettings:
    """Build SMTPSettings from the raw block, or raise SMTPInvalid(field).

    The host is checked by the caller (unset or empty host means mail is not
    configured, a 503 of its own). Fields are judged in a fixed order:
    port, sender, security; the first bad one is reported.
    """
    host = (raw.host or "").strip()

    if raw.port is None:
        port = 587
    else:
        text = raw.port.strip()
        if not (text.isascii() and text.isdigit()):
            raise SMTPInvalid("port")
        port = int(text)
        if not 1 <= port <= 65535:
            raise SMTPInvalid("port")

    sender = (raw.sender or "").strip()
    if not sender:
        raise SMTPInvalid("sender")
    try:
        sender = str(_email.validate_python(sender))
    except ValidationError:
        raise SMTPInvalid("sender") from None

    security = _security(raw)

    return SMTPSettings(
        host=host,
        port=port,
        username=raw.username or None,
        password=raw.password,
        sender=sender,
        security=security,
    )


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

    smtp: RawSMTP = Field(default_factory=RawSMTP)

    # Shared secret guarding POST /send. When set, callers must present it in
    # the X-Channel-Token header; when empty (the default) /send is open to
    # any in-cluster caller — the service is ClusterIP-only either way.
    send_token: str | None = None

    app_host: str = "0.0.0.0"
    app_port: int = 8080


settings = Settings()
