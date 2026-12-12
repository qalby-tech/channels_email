# cloud-email

A small email channel service: a FastAPI app with an async SMTP `/send`
endpoint that relays a plain-text email to any recipient from the configured
admin sender. (Inbound email reading will be added later.)

## Endpoints

| Method | Path           | Purpose                                                  |
| ------ | -------------- | -------------------------------------------------------- |
| GET    | `/healthz`, `/health`, `/` | Liveness/readiness probe (never reads the smtp block). |
| POST   | `/send`        | Send an email (`{to, text, subject?}`).                  |

### Sending a message

```bash
curl -X POST http://localhost:8080/send \
  -H 'Content-Type: application/json' \
  -d '{"to": "user@example.com", "subject": "Hi", "text": "Hello from cloud-email"}'
```

`subject` is optional. The `From` address is the configured `SMTP__SENDER`.

The smtp block is parsed on each `/send`, never at start, so no value can stop
the pod. Responses:

- `503 {"detail": "SMTP is not configured"}`: `SMTP__HOST` unset or empty.
- `503 {"error": "smtp_invalid", "field": "port" | "sender" | "security"}`: a
  value is missing or invalid (port not 1-65535, sender not a deliverable
  address, security not starttls/tls/none or both TLS flags true). Judged in
  that order; the first bad field is named.
- `502 {"detail": "<phrase>"}`: delivery failed. The phrase is one of
  `Connection refused.`, `Sign-in refused.`, `TLS failed.`,
  `Recipient refused.`, `Send failed.`; the server's own error is logged only.
  The SMTP session waits at most 10 s to connect and for each reply (a host
  that never answers is `Connection refused.`), and a refused or dropped
  STARTTLS is `TLS failed.`.

## Configuration

Settings are read from environment variables via `pydantic-settings`. Nested
fields use a `__` delimiter. See [`.env.example`](.env.example).

| Variable          | Required | Description                                            |
| ----------------- | -------- | ------------------------------------------------------ |
| `SMTP__HOST`      | no\*     | SMTP server host (\*`/send` is 503 until set).         |
| `SMTP__PORT`      | no       | SMTP port (default 587).                               |
| `SMTP__USERNAME`  | no       | SMTP auth username (omit for unauthenticated relays).  |
| `SMTP__PASSWORD`  | no       | SMTP auth password.                                    |
| `SMTP__SECURITY`  | no       | `starttls`, `tls` or `none`; wins over the two below.  |
| `SMTP__STARTTLS`  | no       | STARTTLS on a cleartext port (default true).           |
| `SMTP__USE_TLS`   | no       | Implicit TLS for port 465 (default false).             |
| `SMTP__SENDER`    | yes\*    | From address — the admin's email (\*`/send` is 503 without it). |
| `APP_HOST/PORT`   | no       | Bind address (default `0.0.0.0:8080`).                 |

## Run locally

```bash
uv sync
cp .env.example .env   # then edit
uv run main.py
```

## Tests

```bash
uv sync
uv run pytest
```

## Docker

```bash
docker build -t cloud-email .
docker run --env-file .env -p 8080:8080 cloud-email
```

## Helm

The chart lives in `qalby/livellm_cloud_charts/charts/channels/email`.
