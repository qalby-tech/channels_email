import logging
from contextlib import asynccontextmanager

import secrets

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, EmailStr

from mailer import SMTPNotConfigured, send_email
from settings import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class EndpointFilter(logging.Filter):
    """Filter out access logs for the root and health endpoints."""

    def __init__(self, excluded_paths: list[str] | None = None):
        super().__init__()
        self.excluded_paths = excluded_paths or ["/", "/health"]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(
            f" {path} " in message or message.endswith(f" {path}")
            for path in self.excluded_paths
        )


logging.getLogger("uvicorn.access").addFilter(EndpointFilter())


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "Email channel starting; sender=%s smtp_host=%s",
        settings.smtp.sender,
        settings.smtp.host or "<unset>",
    )
    yield


app = FastAPI(title="Qalby Email Channel", lifespan=lifespan)


class SendRequest(BaseModel):
    # Target recipient address, supplied per request.
    to: EmailStr
    text: str
    subject: str = "Message from Qalby"


class SendResponse(BaseModel):
    ok: bool
    to: EmailStr


@app.get("/health")
@app.get("/")
async def root():
    return {"message": "📧 Qalby Email Channel is running"}


def require_token(x_channel_token: str | None = Header(default=None)) -> None:
    """Reject /send calls that lack the shared token, when one is configured.

    Compared in constant time. A no-op when send_token is unset, so an
    un-provisioned cluster keeps the endpoint open (ClusterIP-only anyway).
    """
    expected = settings.send_token
    if not expected:
        return
    if not x_channel_token or not secrets.compare_digest(x_channel_token, expected):
        raise HTTPException(status_code=401, detail="invalid or missing channel token")


@app.post("/send", response_model=SendResponse)
async def send(req: SendRequest, _: None = Depends(require_token)) -> SendResponse:
    """Relay a plain-text email to `to` from the configured admin sender."""
    try:
        await send_email(to=req.to, subject=req.subject, body=req.text)
    except SMTPNotConfigured:
        raise HTTPException(status_code=503, detail="SMTP is not configured")
    except Exception as exc:  # surface delivery failures as 502
        logger.exception("failed to send email to %s", req.to)
        raise HTTPException(status_code=502, detail=f"send failed: {exc}")
    return SendResponse(ok=True, to=req.to)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.app_host, port=settings.app_port)
