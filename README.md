# temp-email

Disposable email inboxes built with FastAPI. Inbound mail arrives through provider
webhooks (Cloudflare Email Workers, AWS SES via SNS, Mailgun). Each provider turns its
own payload into a common `IncomingEmail`. A provider-agnostic processor then delivers it
to a mailbox.

## Run

```bash
cp .env.example .env   # set MAILBOX_DOMAINS and the secret for each enabled provider
uv sync
uv run uvicorn app.main:app --reload
```

The API docs are at http://localhost:8000/docs.

## Architecture

```
provider webhook ──► route (auth + typed payload) ──► provider.receive() ──► IncomingEmail
                                                                              │
                                    IncomingEmailProcessor (mailbox, expiry, dedupe) ◄┘
```

| Layer | Path | Responsibility |
|---|---|---|
| Entity | `app/domain/email/entities.py` | `IncomingEmail`, `DeliveryStatus` |
| Errors | `app/domain/email/exceptions.py` | Provider and mailbox errors (mapped to HTTP in `main.py`) |
| Providers | `app/infrastructure/email/providers/` | Normalize one provider's payload; verifiers for its auth |
| Parser | `app/infrastructure/email/parser.py` | MIME → subject/bodies/message id |
| Processor | `app/infrastructure/email/processor.py` | Find mailbox, enforce expiry, de-duplicate, store |
| Service | `app/services/mailbox.py` | Mailbox and message operations for the API |
| Routes | `app/routes/` | HTTP, authentication, dependency injection |

## API

| Method | Path | Notes |
|---|---|---|
| GET | `/mailboxes/domains` | Available domains |
| POST | `/mailboxes` | `{"local_part"?, "domain"?}` → address + one-time `token` |
| GET / DELETE | `/mailboxes/{id}` | Header `X-Mailbox-Token` |
| GET | `/mailboxes/{id}/messages` | `limit`, `offset`, `unread_only` |
| GET / DELETE | `/mailboxes/{id}/messages/{message_id}` | GET marks the message as read |
| POST | `/webhooks/cloudflare` | `Authorization: Bearer <CLOUDFLARE_WEBHOOK_SECRET>` |
| POST | `/webhooks/aws-ses` | SNS signature and topic allowlist; auto-confirms subscriptions |
| POST | `/webhooks/mailgun`, `/webhooks/mailgun/mime` | Mailgun HMAC signature, timestamp window, token replay check |

The Cloudflare Worker script is in the docstring of
`app/infrastructure/email/providers/cloudflare.py`.

HTML bodies are untrusted. Sanitize them or render them in a sandboxed iframe.
