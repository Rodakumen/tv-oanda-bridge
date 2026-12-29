# TradingView → Oanda Bridge

A FastAPI service that receives TradingView webhook alerts and places the orders at
Oanda, safely: no duplicate orders, no silent failures, and every alert logged with
its outcome.

## How it works

1. TradingView sends an alert to `POST /webhook/tradingview`.
2. The request is validated, and the shared passphrase is checked.
3. The alert is logged once (a duplicate `alert_id` is detected and ignored) and
   checked against the risk rules (allowed symbols, maximum size, kill switch).
4. The response goes back immediately, well inside TradingView's timeout.
5. The order is then sent to Oanda in the background, and the log entry ends as
   `executed` or `failed`, with a reason.

## Status

- [x] Webhook endpoint with schema validation and constant-time passphrase check
- [x] Alert log with idempotency (unique `alert_id`)
- [x] Risk rules: symbol allowlist, maximum size, kill switch (the kill switch and size limit never block closes)
- [x] Oanda client (practice account): market orders and position close
- [x] Background execution with final status in the log
- [x] Automated tests (pytest), including the Oanda client against a mocked transport
- [x] Verified end to end against an Oanda practice account
- [ ] Retries for transient errors, failure notifications
- [ ] Sweep for alerts left in `received` after a crash
- [ ] Docker + deployment, live TradingView alert

## Alert format

TradingView sends a POST to `/webhook/tradingview` with a JSON body:

```json
{
  "passphrase": "your-shared-secret",
  "action": "buy",
  "symbol": "EUR_USD",
  "size": 1000,
  "alert_id": "unique-id-per-alert"
}
```

| Field | Rules |
|---|---|
| `passphrase` | Must match `WEBHOOK_PASSPHRASE` in `.env` |
| `action` | Lowercase only: `buy`, `sell` or `close` |
| `symbol` | String, Oanda format (e.g. `EUR_USD`) |
| `size` | Integer, greater than 0 (ignored for close, which closes the whole position) |
| `alert_id` | Required, unique per alert |


## Responses

| Status | Meaning |
|---|---|
| 200 `{"status": "received"}` | New alert, logged |
| 200 `{"status": "duplicate"}` | Same `alert_id` already seen, nothing done |
| 200 `{"status": "rejected"}` | Alert blocked by a risk rule; the reason is stored in the log |
| 401 | Wrong passphrase |
| 422 | Invalid body (bad action, size ≤ 0, missing field) |

## Setup

```powershell
pip install ".[dev]"
copy .env.example .env      # Windows (Mac/Linux: cp .env.example .env)
# then open .env and fill in real values
uvicorn main:app --reload
```

### Settings (`.env`)

| Variable | Meaning |
|---|---|
| `WEBHOOK_PASSPHRASE` | Shared secret that every alert must contain |
| `OANDA_TOKEN` | Oanda API token (practice account) |
| `ACCOUNT_ID` | Oanda account id |
| `DATABASE_URL` | Defaults to a local SQLite file, `sqlite:///./bridge.db` |
| `ALLOWED_SYMBOLS` | JSON list of tradable symbols, e.g. `["EUR_USD"]` |
| `MAX_ORDER_SIZE` | Largest allowed order, in units (default 1000) |
| `TRADING_ENABLED` | `false` blocks all new orders; closes still go through |

Never commit `.env`. The client uses Oanda's **practice** URL by default.

Generate a passphrase with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## How it's tested

```bash
pytest -v
```

68 tests, run with `pytest`:

- **Routes** (`test_webhook.py`): validation, auth, duplicates, and that execution is
  scheduled only for new, accepted alerts. The scheduled function is replaced with a
  recorder, so tests never touch the real database or broker.
- **Service** (`test_service.py`): every outcome of `execute_alert` (buy, sell, close,
  no position, cancelled order, timeout, unexpected error) against a fake Oanda client.
- **Oanda client** (`test_oanda_client.py`): the exact requests sent and how errors
  are handled, using `httpx.MockTransport`, with no network.
- **Pure logic** (`test_rules.py`, `test_helpers.py`) and the repository.

Tests were checked by deliberately breaking the code and confirming that they fail
(for example, sending a sell as a buy, or ignoring an error status).

## Design notes

- **Validation at the boundary.** Pydantic rejects malformed alerts before any
  business logic runs, so a bad alert can never become a bad order.
- **Passphrase auth.** TradingView cannot sign requests, so the shared secret is sent
  in the body and compared with `hmac.compare_digest` (constant time).
  It is never logged or returned.
- **Strict action values.** A typo is rejected loudly (422) instead of being
  silently "fixed".
- **Duplicates return 200.** A duplicate is not a failure: the alert was already
  handled. An error code would make retrying senders resend forever, so the body says
  `{"status": "duplicate"}` and the log shows what happened.
- **Uniqueness is enforced by the database.** `alert_id` has a unique constraint and
  the service inserts first and catches the error, instead of checking first. Two
  identical alerts arriving at the same moment can't both succeed.
- **The passphrase is never stored.** It is checked in the router and not passed to
  the service, repository or log.
- **Respond first, execute after.** The route answers as soon as the alert is
  validated, logged and checked against the rules. The order goes to Oanda in a
  background task, so a slow broker can't make TradingView time out and resend.
- **The background task owns its resources.** It opens its own database session and
  Oanda client and closes them itself, instead of reusing the request's session.
- **A 2xx from Oanda is not a fill.** A cancelled order (for example
  `MARKET_HALTED`) comes back as a normal response, so the service looks for a fill
  transaction and otherwise records `failed` with `not_filled`.
- **Every alert ends in a final status.** `executed`, `failed` or `rejected`, each
  with a reason; `received` only ever means "in progress".
- **Closing with nothing open is not an error.** It is logged as `executed` with the
  reason `no_position`.

  
## Known gaps

- No database migrations yet: changing a model needs a new database or Alembic.
- An alert can stay in `received` if the process dies before its background task
  runs; there is no sweep for these yet.
- Assumes one net position per instrument (no hedging).
- Only market orders, with the practice URL as the default; live trading is untested.
- No retries or failure notifications yet.
- Oanda error bodies are written to the log, so review logs before shipping them
  elsewhere.
