import logging
import ssl
from email.message import EmailMessage

import aiosmtplib

from settings import SMTPSettings, parse, settings

logger = logging.getLogger(__name__)


class SMTPNotConfigured(RuntimeError):
    """Raised when /send is called but no SMTP host is configured."""


# The fixed words a failed send answers with. Never the exception's own text:
# that may carry the server's banner, an address or a credential hint.
CONNECTION_REFUSED = "Connection refused."
SIGNIN_REFUSED = "Sign-in refused."
TLS_FAILED = "TLS failed."
RECIPIENT_REFUSED = "Recipient refused."
SEND_FAILED = "Send failed."

# Seconds aiosmtplib waits to connect and for each reply. Below tenant-api's
# 15 s on the channel call, so a black-holed host or a STARTTLS client on an
# implicit-TLS port ends here with a fixed word, not in the caller's timeout.
SMTP_TIMEOUT = 10.0


def _chain(exc: BaseException):
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def _in_starttls(exc: BaseException) -> bool:
    """Whether aiosmtplib raised exc while running the STARTTLS command."""
    tb = exc.__traceback__
    while tb is not None:
        code = tb.tb_frame.f_code
        if code.co_name in ("starttls", "start_tls") and "aiosmtplib" in (
            code.co_filename
        ):
            return True
        tb = tb.tb_next
    return False


def failure_detail(exc: BaseException) -> str:
    """Map a send failure to one of the fixed words."""
    chain = list(_chain(exc))
    # A handshake failure on implicit TLS arrives wrapped in SMTPConnectError,
    # so look down the whole chain for it first.
    if any(isinstance(e, (ssl.SSLError, ssl.CertificateError)) for e in chain):
        return TLS_FAILED
    # The server refused the STARTTLS command, timed out on it, or dropped
    # the connection right after its reply.
    if any(isinstance(e, aiosmtplib.SMTPException) and _in_starttls(e) for e in chain):
        return TLS_FAILED
    if isinstance(exc, aiosmtplib.SMTPAuthenticationError):
        return SIGNIN_REFUSED
    if isinstance(
        exc, (aiosmtplib.SMTPRecipientRefused, aiosmtplib.SMTPRecipientsRefused)
    ):
        return RECIPIENT_REFUSED
    if isinstance(exc, aiosmtplib.SMTPConnectError):
        return CONNECTION_REFUSED
    if isinstance(exc, aiosmtplib.SMTPException) and "upgrading transport" in str(exc):
        # A timeout or reset during the STARTTLS upgrade.
        return TLS_FAILED
    if type(exc) is aiosmtplib.SMTPException:
        # aiosmtplib raises the bare class with a message only. Sign-in first:
        # its "AUTH extension not supported" message also mentions TLS.
        text = str(exc).lower()
        if "auth" in text:
            return SIGNIN_REFUSED
        if "tls" in text:
            return TLS_FAILED
    if isinstance(exc, ConnectionRefusedError):
        return CONNECTION_REFUSED
    return SEND_FAILED


def smtp_kwargs(smtp: SMTPSettings) -> dict:
    """The aiosmtplib.send keywords for a validated smtp block."""
    kwargs: dict = {
        "hostname": smtp.host,
        "port": smtp.port,
        "timeout": SMTP_TIMEOUT,
    }
    if smtp.username:
        kwargs["username"] = smtp.username
        kwargs["password"] = smtp.password or ""
    # Implicit TLS and STARTTLS exclude each other; none turns both off
    # explicitly (aiosmtplib would otherwise upgrade when offered).
    kwargs["use_tls"] = smtp.security == "tls"
    kwargs["start_tls"] = smtp.security == "starttls"
    return kwargs


def current() -> SMTPSettings:
    """Validate the configured smtp block.

    Raises SMTPNotConfigured with no host, SMTPInvalid(field) for a bad
    port, sender or security.
    """
    if not (settings.smtp.host or "").strip():
        raise SMTPNotConfigured("SMTP host is not configured")
    return parse(settings.smtp)


async def send_email(to: str, subject: str, body: str) -> None:
    """Send a plain-text email from the configured sender to `to`.

    Sending is fully async (aiosmtplib). Raises SMTPNotConfigured or
    SMTPInvalid before connecting; lets aiosmtplib exceptions propagate
    otherwise (the caller maps them with failure_detail).
    """
    smtp = current()

    message = EmailMessage()
    message["From"] = smtp.sender
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    await aiosmtplib.send(message, **smtp_kwargs(smtp))
