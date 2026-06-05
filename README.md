# cloud-email

A small email channel service: a FastAPI app with an async SMTP `/send`
endpoint that relays a plain-text email to any recipient from the configured
admin sender. (Inbound email reading will be added later.)

## Endpoints

| Method | Path           | Purpose                                                  |
| ------ | -------------- | -------------------------------------------------------- |
| GET    | `/health`, `/` | Liveness/readiness probe.                                |
| POST   | `/send`        | Send an email (`{to, text, subject?}`).                  |

### Sending a message

```bash
curl -X POST http://localhost:8080/send \
  -H 'Content-Type: application/json' \
  -d '{"to": "user@example.com", "subject": "Hi", "text": "Hello from cloud-email"}'
```

`subject` is optional. The `From` address is the configured `SMTP__SENDER`.
Returns `503` if SMTP isn't configured, `502` on a delivery failure.

## Configuration

Settings are read from environment variables via `pydantic-settings`. Nested
fields use a `__` delimiter. See [`.env.example`](.env.example).

| Variable          | Required | Description                                            |
| ----------------- | -------- | ------------------------------------------------------ |
| `SMTP__HOST`      | no\*     | SMTP server host (\*`/send` is 503 until set).         |
| `SMTP__PORT`      | no       | SMTP port (default 587).                               |
| `SMTP__USERNAME`  | no       | SMTP auth username (omit for unauthenticated relays).  |
| `SMTP__PASSWORD`  | no       | SMTP auth password.                                    |
| `SMTP__STARTTLS`  | no       | STARTTLS on a cleartext port (default true).           |
| `SMTP__USE_TLS`   | no       | Implicit TLS for port 465 (default false).             |
| `SMTP__SENDER`    | yes      | From address — the admin's email.                      |
| `APP_HOST/PORT`   | no       | Bind address (default `0.0.0.0:8080`).                 |

## Run locally

```bash
uv sync
cp .env.example .env   # then edit
uv run main.py
```

## Docker

```bash
docker build -t cloud-email .
docker run --env-file .env -p 8080:8080 cloud-email
```

## Helm

The chart lives in `qalby/livellm_cloud_charts/charts/channels/email`.
