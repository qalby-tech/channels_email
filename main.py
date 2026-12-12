import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr

from mailer import SMTPNotConfigured, failure_detail, send_email
from settings import SMTPInvalid, settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class EndpointFilter(logging.Filter):
    """Filter out access logs for the root and health endpoints."""

    def __init__(self, excluded_paths: list[str] | None = None):
        super().__init__()
        self.excluded_paths = excluded_paths or ["/", "/health", "/healthz"]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(
            f" {path} " in message or message.endswith(f" {path}")
            for path in self.excluded_paths
        )


logging.getLogger("uvicorn.access").addFilter(EndpointFilter())


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Raw values only: nothing is parsed at start, so no value can stop the pod.
    logger.info(
        "Email channel starting; sender=%s smtp_host=%s",
        settings.smtp.sender or "<unset>",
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


@app.get("/healthz")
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


@app.post(
    "/send",
    response_model=SendResponse,
    responses={
        502: {"description": "Delivery failed; detail is one fixed phrase."},
        503: {"description": "SMTP not configured, or the smtp block is invalid."},
    },
)
async def send(req: SendRequest, _: None = Depends(require_token)):
    """Relay a plain-text email to `to` from the configured admin sender."""
    try:
        await send_email(to=req.to, subject=req.subject, body=req.text)
    except SMTPNotConfigured:
        raise HTTPException(status_code=503, detail="SMTP is not configured")
    except SMTPInvalid as exc:
        logger.warning("smtp block invalid: field=%s", exc.field)
        return JSONResponse(
            status_code=503, content={"error": "smtp_invalid", "field": exc.field}
        )
    except Exception as exc:  # surface delivery failures as 502, fixed words only
        logger.exception("failed to send email to %s", req.to)
        raise HTTPException(status_code=502, detail=failure_detail(exc))
    return SendResponse(ok=True, to=req.to)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.app_host, port=settings.app_port)
