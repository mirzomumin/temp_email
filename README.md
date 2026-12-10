# TEMP EMAIL

A FastAPI service that receives email for disposable inboxes. Inbound mail
arrives through provider webhooks: Cloudflare Email Workers, AWS SES (via SNS)
and Mailgun. Each provider translates its own payload into a common
`IncomingEmail`, which a provider-agnostic processor stores in the recipient's
mailbox.

The service only receives mail. Mailboxes are created, and stored messages are
read, by another system working directly with the same database: this service
stores mail only for an address that has a non-expired row in `mailboxes`.

- **Runtime:** Python 3.14, FastAPI, Uvicorn
- **Database:** PostgreSQL 18 via SQLAlchemy 2 (async, `asyncpg`), migrations with Alembic
- **Auth:** each webhook authenticates with its provider's own scheme
- **Tooling:** `uv` for dependency management, `pytest` + `factory_boy` for tests, `ruff` via pre-commit

## Requirements

- [uv](https://docs.astral.sh/uv/) (installs and pins Python 3.14 itself)
- Docker + Docker Compose (for the local PostgreSQL instance), or a PostgreSQL server you already run

## Getting started

### 1. Install dependencies

```bash
uv sync
```

### 2. Create the `.env` file

`.env` is git-ignored, so create it in the project root. These values match the
Docker Compose setup below:

```dotenv
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost/temp_email
DB_USER=postgres
DB_PASS=postgres
DB_NAME=temp_email

ENABLED_EMAIL_PROVIDERS=cloudflare
CLOUDFLARE_WEBHOOK_SECRET=change-me
```

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `DATABASE_URL` | yes | — | Async SQLAlchemy DSN (`postgresql+asyncpg://…`) |
| `DB_USER`, `DB_PASS`, `DB_NAME` | for Compose | — | Credentials the `postgres` container is created with |
| `MAX_EMAIL_SIZE_BYTES` | no | `10485760` | Largest accepted email |
| `ENABLED_EMAIL_PROVIDERS` | no | empty | Comma-separated: `cloudflare`, `aws-ses`, `mailgun`. Disabled providers' webhooks return `404` |
| `CLOUDFLARE_WEBHOOK_SECRET` | with `cloudflare` | — | Bearer secret the Email Worker sends |
| `MAILGUN_SIGNING_KEY` | with `mailgun` | — | Mailgun HTTP webhook signing key |
| `MAILGUN_TIMESTAMP_TOLERANCE_SECONDS` | no | `300` | Accepted clock skew for Mailgun signatures |
| `AWS_SNS_TOPIC_ARNS` | with `aws-ses` | — | Comma-separated SNS topics allowed to post |
| `AWS_SNS_AUTO_CONFIRM_SUBSCRIPTIONS` | no | `true` | Confirm SNS subscriptions automatically |
| `AWS_SES_S3_BUCKET` | for the S3 action | — | Bucket SES stores raw emails in; only this bucket is read |
| `AWS_REGION` | no | — | Region for the S3 client (credentials come from the standard AWS chain) |

Settings are loaded by `src/core/config.py` (pydantic-settings). The app refuses
to start if an enabled provider is missing its credentials.

### 3. Start PostgreSQL

```bash
docker compose up -d      # or: make db
```

### 4. Apply migrations

```bash
uv run alembic upgrade head      # or: make migrate
```

To create a new migration after changing the models:

```bash
uv run alembic revision --autogenerate -m "describe the change"
```

### 5. Run the API

```bash
make web
```

- API root: <http://localhost:8000/api/v1>
- Swagger UI: <http://localhost:8000/docs>

## Endpoints

The service exposes only provider webhooks, mounted under `/api/v1/webhooks`.

### Webhooks

| Method | Path | Authentication |
| --- | --- | --- |
| `POST` | `/api/v1/webhooks/cloudflare` | `Authorization: Bearer <CLOUDFLARE_WEBHOOK_SECRET>` |
| `POST` | `/api/v1/webhooks/aws-ses` | SNS message signature and topic allowlist |
| `POST` | `/api/v1/webhooks/mailgun` | Mailgun HMAC signature, timestamp window and token replay check |
| `POST` | `/api/v1/webhooks/mailgun/mime` | Same, for routes that post the raw MIME (`body-mime`) |

Mail for unknown or expired mailboxes is acknowledged with `200` and
`"accepted": false`, so providers don't retry it. Redelivery of a message
already stored (same `Message-ID` in the same mailbox) reports `duplicate`.
Stored HTML bodies are untrusted: whatever displays them must sanitize them or
render them in a sandboxed iframe.

- **Cloudflare:** the Email Worker script is in the docstring of `src/infrastructure/email/providers/cloudflare.py`.
- **AWS SES:** create a receipt rule with an S3 action (recommended; set `AWS_SES_S3_BUCKET`) or an SNS action with Base64 encoding, publishing to a topic listed in `AWS_SNS_TOPIC_ARNS`, and subscribe the webhook URL to it over HTTPS.
- **Mailgun:** create a route with `forward("https://<host>/api/v1/webhooks/mailgun")`.

## Tests

The test suite needs a reachable PostgreSQL server. `tests/conftest.py` takes
`DATABASE_URL`, swaps the database name for `<db>_test`, creates it if missing and
builds the schema from the models (no migrations). Set `TEST_DATABASE_URL` to
point somewhere else instead. Provider credentials are fixed by `conftest.py`, so
your `.env` provider settings don't affect the tests.

```bash
make test          # uv run pytest
make test-cov      # with a coverage report
```

Each test runs inside an outer transaction that is rolled back afterwards. The
SES tests sign SNS messages with a throwaway certificate instead of AWS's.

## Linting and formatting

```bash
uv run pre-commit install      # once, to enable the git hook
uv run pre-commit run --all-files
```

## CI

`.github/workflows/ci.yml` runs on pull requests targeting `main`:

- **Lint** — `uv sync --locked`, then `pre-commit run --all-files`
- **Test** — spins up a `postgres:18-alpine` service and runs `make test-cov`

## Project structure

```
.
├── alembic/                       # Migration environment (reads DATABASE_URL from src.core.config)
├── alembic.ini
├── docker-compose.yaml            # Local PostgreSQL 18 service
├── Makefile                       # web / test / test-cov / db / migrate
├── pyproject.toml
├── src/
│   ├── main.py                    # FastAPI app, /api router
│   ├── core/
│   │   └── config.py              # Settings (pydantic-settings, .env)
│   ├── dependencies/
│   │   └── email_providers.py     # FastAPI dependencies that build providers and verifiers from settings
│   ├── db/
│   │   ├── base.py                # Declarative Base + BaseModel (uuid7 id, timestamps)
│   │   └── session.py             # Async engine, sessionmaker, SessionDep
│   ├── domain/email/
│   │   ├── entities.py            # IncomingEmail, DeliveryStatus
│   │   └── exceptions.py          # Provider-neutral inbound email errors
│   ├── infrastructure/email/
│   │   ├── parser.py              # MIME → IncomingEmail
│   │   ├── processor.py           # Mailbox lookup, expiry, de-duplication, storage
│   │   └── providers/             # One adapter (plus its verifier) per provider
│   │       ├── base.py            # InboundEmailProvider[PayloadT]
│   │       ├── cloudflare.py
│   │       ├── aws_ses.py
│   │       └── mailgun.py
│   ├── models/                    # Mailbox, EmailMessage
│   ├── repositories/              # Data access (plain SQLAlchemy statements)
│   ├── schemas/                   # Webhook response models
│   ├── services/
│   │   └── inbound_email.py       # Webhook orchestration: authenticate → normalize → deliver
│   └── router/v1/webhooks.py      # /webhooks/cloudflare, /aws-ses, /mailgun
└── tests/
    ├── conftest.py                # Test DB, transactional session, HTTP client fixtures
    ├── factories.py               # factory_boy factories
    ├── api/v1/                    # Webhook tests, one module per provider
    └── unit/                      # Parser tests
```

### Layering

Webhook requests flow through the inbound email pipeline:

```
router (provider enabled?) → InboundEmailService
    → authenticate (provider verifier) → typed payload → provider.receive() → IncomingEmail
    → IncomingEmailProcessor → repositories
```

- **router** — HTTP concerns only (headers, response models)
- **dependencies** — FastAPI dependencies that build providers and verifiers from settings and hide disabled providers
- **service** — orchestration, `HTTPException` mapping, transaction commits
- **infrastructure** — provider adapters, MIME parsing and delivery; no HTTP awareness
- **repository** — SQLAlchemy statements
- **model** — table definitions and relationships (`lazy="raise_on_sql"`)
