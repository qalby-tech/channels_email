import asyncio
import os
import socket
import ssl
import subprocess
import sys
import time

import aiosmtplib
import pytest
from conftest import GOOD, ROOT

MSG = {"to": "user@example.com", "subject": "Hi", "text": "Hello"}
CANARY = "s3cret-banner-canary"


def capture(monkeypatch, mods):
    calls = []

    async def fake_send(message, **kwargs):
        calls.append((message, kwargs))

    monkeypatch.setattr(mods["mailer"].aiosmtplib, "send", fake_send)
    return calls


# ---- lazy parse: nothing fails at import -------------------------------------


@pytest.mark.parametrize(
    "env",
    [
        {"SMTP__SENDER": ""},
        {"SMTP__SENDER": "foo@bar.local"},
        {"SMTP__PORT": "x"},
        {"SMTP__SECURITY": "bogus"},
        {"SMTP__STARTTLS": "maybe"},
        {},
    ],
)
def test_import_never_fails(env):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("SMTP__")}
    clean.update({"SMTP__HOST": "smtp.example.com"} if env else {})
    clean.update(env)
    out = subprocess.run(
        [sys.executable, "-c", "import main; print('ok')"],
        cwd=ROOT,
        env=clean,
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "ok"


# ---- 503 smtp_invalid with health ok -----------------------------------------


@pytest.mark.parametrize(
    "override,field",
    [
        ({"SMTP__SENDER": ""}, "sender"),
        ({"SMTP__SENDER": "   "}, "sender"),
        ({"SMTP__SENDER": "foo@bar.local"}, "sender"),
        ({"SMTP__SENDER": "not-an-address"}, "sender"),
        ({"SMTP__PORT": "x"}, "port"),
        ({"SMTP__PORT": ""}, "port"),
        ({"SMTP__PORT": "0"}, "port"),
        ({"SMTP__PORT": "70000"}, "port"),
        ({"SMTP__PORT": "-1"}, "port"),
        ({"SMTP__PORT": "\u00b2"}, "port"),
        ({"SMTP__SECURITY": "ssl"}, "security"),
        ({"SMTP__SECURITY": ""}, "security"),
        ({"SMTP__STARTTLS": ""}, "security"),
        ({"SMTP__USE_TLS": "perhaps"}, "security"),
        ({"SMTP__STARTTLS": "true", "SMTP__USE_TLS": "true"}, "security"),
    ],
)
def test_invalid_block_is_503(load, monkeypatch, override, field):
    env = dict(GOOD)
    env.update(override)
    client, mods = load(env)
    calls = capture(monkeypatch, mods)
    r = client.post("/send", json=MSG)
    assert r.status_code == 503
    assert r.json() == {"error": "smtp_invalid", "field": field}
    assert calls == []
    for path in ("/healthz", "/health", "/"):
        assert client.get(path).status_code == 200


def test_startup_runs_with_empty_block(load, monkeypatch):
    client, mods = load({"SMTP__SENDER": ""})
    capture(monkeypatch, mods)
    with client:  # runs the lifespan, as the pod's start does
        assert client.get("/healthz").status_code == 200
        r = client.post("/send", json=MSG)
        assert r.status_code == 503


def test_missing_sender_is_503(load, monkeypatch):
    client, mods = load({"SMTP__HOST": "smtp.example.com"})
    capture(monkeypatch, mods)
    r = client.post("/send", json=MSG)
    assert r.status_code == 503
    assert r.json() == {"error": "smtp_invalid", "field": "sender"}
    assert client.get("/healthz").status_code == 200


def test_port_checked_before_sender(load, monkeypatch):
    client, mods = load({"SMTP__HOST": "h", "SMTP__PORT": "x", "SMTP__SENDER": ""})
    capture(monkeypatch, mods)
    assert client.post("/send", json=MSG).json()["field"] == "port"


@pytest.mark.parametrize("host", [None, "", "  "])
def test_no_host_keeps_not_configured(load, monkeypatch, host):
    env = {"SMTP__SENDER": ""}
    if host is not None:
        env["SMTP__HOST"] = host
    client, mods = load(env)
    capture(monkeypatch, mods)
    r = client.post("/send", json=MSG)
    assert r.status_code == 503
    assert r.json() == {"detail": "SMTP is not configured"}
    assert client.get("/healthz").status_code == 200


# ---- each mode's aiosmtplib kwargs -------------------------------------------


@pytest.mark.parametrize(
    "override,use_tls,start_tls",
    [
        ({}, False, True),  # unset: STARTTLS, as before
        ({"SMTP__SECURITY": "starttls"}, False, True),
        ({"SMTP__SECURITY": "TLS"}, True, False),
        ({"SMTP__SECURITY": "none"}, False, False),
        ({"SMTP__STARTTLS": "true", "SMTP__USE_TLS": "false"}, False, True),
        ({"SMTP__STARTTLS": "false", "SMTP__USE_TLS": "true"}, True, False),
        ({"SMTP__STARTTLS": "false", "SMTP__USE_TLS": "false"}, False, False),
        ({"SMTP__USE_TLS": "true"}, True, False),
        # The word wins over the booleans.
        ({"SMTP__SECURITY": "none", "SMTP__STARTTLS": "true"}, False, False),
    ],
)
def test_mode_kwargs(load, monkeypatch, override, use_tls, start_tls):
    env = dict(GOOD)
    env.update(override)
    client, mods = load(env)
    calls = capture(monkeypatch, mods)
    r = client.post("/send", json=MSG)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "to": "user@example.com"}
    ((message, kwargs),) = calls
    assert kwargs["use_tls"] is use_tls
    assert kwargs["start_tls"] is start_tls
    assert kwargs["hostname"] == "smtp.example.com"
    assert kwargs["port"] == 587
    assert kwargs["timeout"] == 10.0
    assert "username" not in kwargs
    assert message["From"] == "admin@live-llm.com"
    assert message["To"] == "user@example.com"


def test_port_unset_defaults_587_and_credentials(load, monkeypatch):
    client, mods = load(
        {
            "SMTP__HOST": "smtp.example.com",
            "SMTP__SENDER": "admin@live-llm.com",
            "SMTP__USERNAME": "apikey",
            "SMTP__PASSWORD": "pw",
            "SMTP__SECURITY": "tls",
            "SMTP__PORT": " 465 ",
        }
    )
    calls = capture(monkeypatch, mods)
    assert client.post("/send", json=MSG).status_code == 200
    ((_, kwargs),) = calls
    assert kwargs["port"] == 465
    assert kwargs["username"] == "apikey"
    assert kwargs["password"] == "pw"


def test_value_change_applies_without_restart(load, monkeypatch):
    client, mods = load(dict(GOOD, SMTP__SENDER=""))
    capture(monkeypatch, mods)
    assert client.post("/send", json=MSG).status_code == 503
    mods["settings"].settings.smtp.sender = "admin@live-llm.com"
    assert client.post("/send", json=MSG).status_code == 200


# ---- failure mapping: fixed words only ---------------------------------------


def _wrapped_ssl():
    try:
        try:
            raise ssl.SSLError(1, f"bad handshake {CANARY}")
        except ssl.SSLError as inner:
            raise aiosmtplib.SMTPConnectError(f"Error connecting {CANARY}") from inner
    except aiosmtplib.SMTPConnectError as exc:
        return exc


@pytest.mark.parametrize(
    "exc,detail",
    [
        (aiosmtplib.SMTPConnectError(f"refused {CANARY}"), "Connection refused."),
        (
            aiosmtplib.SMTPConnectTimeoutError(f"timeout {CANARY}"),
            "Connection refused.",
        ),
        (ConnectionRefusedError(f"{CANARY}"), "Connection refused."),
        (
            aiosmtplib.SMTPAuthenticationError(535, f"bad creds {CANARY}"),
            "Sign-in refused.",
        ),
        (
            aiosmtplib.SMTPException(
                f"The SMTP AUTH extension is not supported by this server. Try "
                f"connecting via TLS (or STARTTLS). {CANARY}"
            ),
            "Sign-in refused.",
        ),
        (_wrapped_ssl(), "TLS failed."),
        (ssl.SSLCertVerificationError(f"cert {CANARY}"), "TLS failed."),
        (
            aiosmtplib.SMTPException(
                f"SMTP STARTTLS extension not supported by server. {CANARY}"
            ),
            "TLS failed.",
        ),
        (
            aiosmtplib.SMTPException(
                f"No suitable authentication method found. {CANARY}"
            ),
            "Sign-in refused.",
        ),
        (
            aiosmtplib.SMTPTimeoutError(
                f"Timed out while upgrading transport {CANARY}"
            ),
            "TLS failed.",
        ),
        (
            aiosmtplib.SMTPServerDisconnected(
                f"Connection reset while upgrading transport {CANARY}"
            ),
            "TLS failed.",
        ),
        (
            aiosmtplib.SMTPRecipientRefused(
                550, f"no such user {CANARY}", "user@example.com"
            ),
            "Recipient refused.",
        ),
        (
            aiosmtplib.SMTPRecipientsRefused(
                [aiosmtplib.SMTPRecipientRefused(550, CANARY, "user@example.com")]
            ),
            "Recipient refused.",
        ),
        (
            aiosmtplib.SMTPSenderRefused(553, f"{CANARY}", "admin@live-llm.com"),
            "Send failed.",
        ),
        (aiosmtplib.SMTPDataError(554, f"{CANARY}"), "Send failed."),
        (aiosmtplib.SMTPServerDisconnected(f"{CANARY}"), "Send failed."),
        (RuntimeError(f"{CANARY}"), "Send failed."),
    ],
)
def test_failure_mapping(load, monkeypatch, caplog, exc, detail):
    client, mods = load(dict(GOOD))

    async def boom(message, **kwargs):
        raise exc

    monkeypatch.setattr(mods["mailer"].aiosmtplib, "send", boom)
    r = client.post("/send", json=MSG)
    assert r.status_code == 502
    assert r.json() == {"detail": detail}
    assert CANARY not in r.text
    # The raw text stays in the server's log.
    assert CANARY in caplog.text
    assert client.get("/healthz").status_code == 200


# ---- failure mapping against a real aiosmtplib session ----------------------


def _serve(replies):
    """An SMTP server on 127.0.0.1 answering each command from replies.

    replies maps a command word to a reply line, or None to close the
    connection after the previous reply.
    """

    async def handle(reader, writer):
        writer.write(b"220 test ready\r\n")
        await writer.drain()
        while line := await reader.readline():
            word = line.split()[0].upper().decode() if line.split() else ""
            reply = replies.get(word, "502 nope")
            if word == "EHLO" and word not in replies:
                reply = "250-test\r\n250 STARTTLS"
            if reply is None:
                break
            writer.write(reply.encode() + b"\r\n")
            await writer.drain()
            if replies.get(word + "+close"):
                break
        writer.close()

    return asyncio.start_server(handle, "127.0.0.1", 0)


def _real_send(load, replies, security):
    async def run():
        server = await _serve(replies)
        port = server.sockets[0].getsockname()[1]
        _, mods = load(
            dict(
                GOOD,
                SMTP__HOST="127.0.0.1",
                SMTP__PORT=str(port),
                SMTP__SECURITY=security,
            )
        )
        try:
            await mods["mailer"].send_email("user@example.com", "Hi", "Hello")
        except Exception as exc:  # noqa: BLE001
            return mods["mailer"].failure_detail(exc)
        finally:
            server.close()
        return "sent"

    return asyncio.run(run())


def test_starttls_refused_is_tls_failed(load):
    assert _real_send(load, {"STARTTLS": "454 TLS not available"}, "starttls") == (
        "TLS failed."
    )


def test_starttls_dropped_is_tls_failed(load):
    replies = {"STARTTLS": "220 go ahead", "STARTTLS+close": True}
    assert _real_send(load, replies, "starttls") == "TLS failed."


def test_plain_sender_refused_stays_send_failed(load):
    replies = {"EHLO": "250 test", "MAIL": "553 no"}
    assert _real_send(load, replies, "none") == "Send failed."


def test_silent_server_is_connection_refused_within_timeout(load, monkeypatch):
    # Connects (the kernel accepts) but never greets: a STARTTLS client on
    # an implicit-TLS port sees the same.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    try:
        port = listener.getsockname()[1]
        client, mods = load(dict(GOOD, SMTP__HOST="127.0.0.1", SMTP__PORT=str(port)))
        monkeypatch.setattr(mods["mailer"], "SMTP_TIMEOUT", 0.5)
        started = time.monotonic()
        r = client.post("/send", json=MSG)
        assert time.monotonic() - started < 5
        assert r.status_code == 502
        assert r.json() == {"detail": "Connection refused."}
    finally:
        listener.close()


# ---- token guard unchanged ---------------------------------------------------


def test_token_still_guards(load, monkeypatch):
    client, mods = load(dict(GOOD, SMTP__SENDER="", SEND_TOKEN="t0k"))
    capture(monkeypatch, mods)
    assert client.post("/send", json=MSG).status_code == 401
    r = client.post("/send", json=MSG, headers={"X-Channel-Token": "t0k"})
    assert r.status_code == 503
