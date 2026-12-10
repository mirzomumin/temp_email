# TEMP EMAIL

A FastAPI service for disposable email inboxes. Clients create a short-lived
mailbox, receive mail in it, and read it through the API. Inbound mail arrives
through provider webhooks: Cloudflare Email Workers, AWS SES (via SNS) and
Mailgun. Each provider translates its own payload into a common `IncomingEmail`,
which a provider-agnostic processor delivers to the mailbox.

- **Runtime:** Python 3.14, FastAPI, Uvicorn
- **Database:** PostgreSQL 18 via SQLAlchemy 2 (async, `asyncpg`), migrations with Alembic
- **Auth:** per-mailbox opaque tokens stored as SHA-256 hashes; each webhook authenticates with its provider's own scheme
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

MAILBOX_DOMAINS=example.com
MAILBOX_TTL_MINUTES=60

ENABLED_EMAIL_PROVIDERS=cloudflare
CLOUDFLARE_WEBHOOK_SECRET=change-me
```

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `DATABASE_URL` | yes | — | Async SQLAlchemy DSN (`postgresql+asyncpg://…`) |
| `DB_USER`, `DB_PASS`, `DB_NAME` | for Compose | — | Credentials the `postgres` container is created with |
| `MAILBOX_DOMAINS` | no | `example.com` | Comma-separated domains mailboxes can be created on; the first is the default |
| `MAILBOX_TTL_MINUTES` | no | `60` | Mailbox lifetime |
| `MAILBOX_CLEANUP_INTERVAL_SECONDS` | no | `300` | How often expired mailboxes (and their messages) are deleted |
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

All routes are mounted under `/api/v1`.

### Mailboxes

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/mailboxes/domains` | Domains mailboxes can be created on |
| `POST` | `/api/v1/mailboxes` | Create a mailbox (`{"local_part"?, "domain"?}`); the access token is returned once |
| `GET` | `/api/v1/mailboxes/{id}` | Mailbox detail with message and unread counts |
| `DELETE` | `/api/v1/mailboxes/{id}` | Delete a mailbox and its messages |

Every route except `POST` and `/domains` needs the `X-Mailbox-Token` header. A
wrong token returns `401`, and an expired mailbox returns `410`. Creating an
address that an expired (but not yet purged) mailbox holds replaces it.

### Email messages

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/mailboxes/{id}/messages` | List messages, newest first; `?limit=`, `?offset=`, `?unread_only=` |
| `GET` | `/api/v1/mailboxes/{id}/messages/{message_id}` | Message detail with text and HTML bodies; marks it read |
| `DELETE` | `/api/v1/mailboxes/{id}/messages/{message_id}` | Delete a message |

HTML bodies are untrusted: sanitize them or render them in a sandboxed iframe.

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
│   ├── main.py                    # FastAPI app, /api router, expired-mailbox cleanup task
│   ├── core/
│   │   ├── config.py              # Settings (pydantic-settings, .env)
│   │   └── security.py            # Mailbox token hashing, random local parts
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
│   ├── schemas/                   # Pydantic request/response models
│   ├── services/                  # Business logic, HTTP error mapping, commits
│   │   ├── mailbox.py
│   │   ├── email_message.py
│   │   └── inbound_email.py       # Webhook orchestration: authenticate → normalize → deliver
│   └── router/v1/                 # /mailboxes, /mailboxes/{id}/messages, /webhooks
└── tests/
    ├── conftest.py                # Test DB, transactional session, HTTP client fixtures
    ├── factories.py               # factory_boy factories
    ├── api/v1/                    # Endpoint tests (mailboxes, messages, each webhook)
    └── unit/                      # Parser and security helpers
```

### Layering

Mailbox requests flow `router → service → repository → model`. Webhooks add the
inbound email pipeline:

```
router (provider enabled?) → InboundEmailService
    → authenticate (provider verifier) → typed payload → provider.receive() → IncomingEmail
    → IncomingEmailProcessor → repositories
```

- **router** — HTTP concerns only (path/header parsing, response models)
- **dependencies** — FastAPI dependencies that build providers and verifiers from settings and hide disabled providers
- **service** — orchestration, `HTTPException` mapping, transaction commits
- **infrastructure** — provider adapters, MIME parsing and delivery; no HTTP awareness
- **repository** — SQLAlchemy statements
- **model** — table definitions and relationships (`lazy="raise_on_sql"`)
