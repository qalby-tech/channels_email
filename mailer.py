from email.message import EmailMessage

import aiosmtplib

from settings import settings


class SMTPNotConfigured(RuntimeError):
    """Raised when /send is called but no SMTP host is configured."""


async def send_email(to: str, subject: str, body: str) -> None:
    """Send a plain-text email from the configured sender to `to`.

    Sending is fully async (aiosmtplib). Raises SMTPNotConfigured if the SMTP
    host hasn't been set; lets aiosmtplib exceptions propagate otherwise.
    """
    if not settings.smtp.host:
        raise SMTPNotConfigured("SMTP host is not configured")

    message = EmailMessage()
    message["From"] = settings.smtp.sender
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    kwargs: dict = {
        "hostname": settings.smtp.host,
        "port": settings.smtp.port,
    }
    if settings.smtp.username:
        kwargs["username"] = settings.smtp.username
        kwargs["password"] = settings.smtp.password
    # Implicit TLS (465) and STARTTLS (587) are mutually exclusive.
    if settings.smtp.use_tls:
        kwargs["use_tls"] = True
    else:
        kwargs["start_tls"] = settings.smtp.starttls

    await aiosmtplib.send(message, **kwargs)
