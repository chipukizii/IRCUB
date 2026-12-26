# IRCUB Revenue Collection Backend

Django REST-style JSON APIs for a modular-monolith revenue collection POC. The
backend owns authentication, payer registry, assessments, water billing,
payment capture, reconciliation, audit history, and reporting. React clients
use these APIs; they never connect directly to the database.

## Architecture

```text
React browser
    │ HTTPS / session + CSRF, or signed provider callback
    ▼
backendcore: shared settings, URLs, request parsing, pagination, permissions, CORS, throttling
    │
    ├── accounts         users, sessions, database-backed roles
    ├── payers           payer records, linked customer access, duplicate review
    ├── revenue          revenue codes, rates, GL mappings
    ├── billing          assessments, water accounts, readings, billing cycles
    ├── payments         collections, FX snapshots, reversals, channel statements
    ├── reconciliation   FMIS journals, retries, transaction drill-down
    ├── dashboard        targets, summaries, forecasts, anomaly alerts
    └── audit            append-only actor/action/before/after history
    │
    ▼
PostgreSQL (default for local and deployment) / SQLite (explicit dev fallback)
```

This is a modular monolith, not a group of isolated services. Apps share one
Django process and database; the boundaries reduce coupling but do not provide
process-level fault isolation. `billing` is the single water-billing domain.
It retains the existing assessment and water-account table history. The
ownership migration registers payers, revenue, payments, and FMIS models in
their domain apps without recreating their existing `billing_*` tables.
Legacy `billing` import modules remain as thin compatibility re-exports; active
implementations live in their owning domain apps.

## Local development

The React development server proxies `/api/*` to the Django server on
`http://localhost:8000`. Browser requests therefore stay same-origin at
`http://localhost:5173/api/*`, avoiding direct frontend/backend CORS and
third-party-cookie session handling during normal local development.

## Render production deployment

Deploy the backend as a Docker Web Service with **Root Directory `backend`**
and Dockerfile `Dockerfile`. Configure a PostgreSQL database and at least these
environment variables:

```text
DJANGO_DEBUG=false
DJANGO_SECRET_KEY=<strong-random-secret>
DATABASE_URL=<Render PostgreSQL connection URL>
DJANGO_ALLOWED_HOSTS=<backend hostname>
CORS_ALLOWED_ORIGINS=<frontend Render origin>
CSRF_TRUSTED_ORIGINS=<frontend Render origin>
SESSION_COOKIE_SECURE=true
CSRF_COOKIE_SECURE=true
SESSION_COOKIE_SAMESITE=Lax
CSRF_COOKIE_SAMESITE=Lax
PAYMENT_WEBHOOK_SECRET=<strong-random-secret>
DEMO_USER_PASSWORD=<strong-demo-only-password>
```

The Docker startup command migrates, collects static files, seeds roles, and
runs Gunicorn. Deploy the frontend separately as a Docker Web Service with
Root Directory `frontend`. Its Nginx configuration should proxy `/api/*` to
the backend URL; the browser should call the frontend origin, not the backend
directly. In this same-origin proxy layout, frontend/backend CORS is not needed
for normal browser API calls, although Django's trusted origins should still
include the frontend Render origin for CSRF/proxy requests.

### PostgreSQL with Docker Compose (recommended)

From the project root (the directory containing `docker-compose.yml`):

```powershell
docker compose --env-file .env.example up --build
```

The Compose stack starts PostgreSQL, Redis, and the Django development server,
waits for the database and cache health checks, runs migrations, and seeds the
six default roles. Django uses Redis for shared reporting caches in this stack.
The example credentials are for local demonstration only. Do not use them
outside local development. Create an admin login in another terminal:

```powershell
docker compose exec backend python manage.py createsuperuser
```

The API is at `http://localhost:8000/api/` and Django admin is at
`http://localhost:8000/admin/`.

### PostgreSQL installed on the host

From `backend/`, create a virtual environment and install dependencies:

Before migrating, configure a `DATABASE_URL` in `backend/.env`, for example
`postgresql://ircub:your-local-password@127.0.0.1:5432/ircub`, or set the
existing `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT`
variables in the shell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py seed_roles
python manage.py createsuperuser
python manage.py runserver
```

For host-based development, `backend/.env` is loaded automatically.
`DATABASE_URL` takes precedence unless `DB_ENGINE` explicitly selects SQLite.
URL-encode special characters in database usernames and passwords. Never commit
the real `.env` file. For host-based development, set `DJANGO_CACHE_BACKEND`
and `DJANGO_CACHE_LOCATION` in `backend/.env` (the root `.env.example` shows
the local values), then start Redis from the project root with
`docker compose up -d redis`. When Redis is unavailable, reporting falls back
to PostgreSQL and logs the cache failure.

### SQLite fallback

SQLite is supported for a lightweight local-only run. Select it explicitly
before running Django; PostgreSQL remains the default:

```powershell
$env:DB_ENGINE = "django.db.backends.sqlite3"
$env:DB_NAME = ".\db.sqlite3"
python manage.py migrate
python manage.py seed_roles
python manage.py runserver
```

Never commit real secrets. The root `.env.example` contains placeholders for
Compose interpolation; keep actual credentials in a local environment or an
untracked environment file. `backend/.dockerignore` excludes environment files,
virtual environments, and local database files from the build context.

### Synthetic demo data

For a development walkthrough, set `DEMO_USER_PASSWORD` to a strong temporary
password and run `python manage.py seed_demo_data`. The command creates six
role-specific `ircub_demo_*` accounts, a synthetic payer and water account,
meter readings, and a released demo bill. All demo accounts share the supplied
password. The command is restricted to `DEBUG` environments, does not delete
records, and refuses remote databases unless `--allow-remote` is explicitly
provided for a confirmed development database. Do not use demo credentials in
production.

Sign in at `http://localhost:5173` with one of these usernames:

| Username | Role |
| --- | --- |
| `ircub_demo_admin` | System Administrator |
| `ircub_demo_revenue` | Revenue Officer |
| `ircub_demo_supervisor` | Revenue Supervisor |
| `ircub_demo_water` | Water Billing Officer |
| `ircub_demo_auditor` | Auditor |
| `ircub_demo_customer` | Taxpayer/Customer, linked to the synthetic payer |

The shared password is supplied through `DEMO_USER_PASSWORD`, not stored in
this README because it may be committed. Keep it in a password manager or an
untracked local environment file. Re-running the seeder resets the reserved
demo accounts to the supplied password.

## App ownership and data model

| App | Owns |
| --- | --- |
| `backendcore/` | Settings, root/API routes, shared request parsing, permissions, pagination, CORS, request throttling |
| `accounts/` | Django sessions, user/role administration, role seed command |
| `payers/` | Individual/business payer profiles, customer links, duplicate-review workflow |
| `revenue/` | Revenue codes, categories, GL codes, rates, effective dates |
| `billing/` | Water accounts, assessments/control numbers, meter readings, monthly cycles and statements |
| `payments/` | Payment records, idempotency, FX snapshots, provider checks, reversals, channel statements |
| `reconciliation/` | FMIS journal batches, balanced lines, status, posting retries, drill-down |
| `dashboard/` | Revenue targets, currency-separated summaries, forecasts and alerts |
| `audit/` | Append-only audit events and read-only review endpoint |

Core relationships:

```text
User ──< PayerUser >── Payer ──< WaterAccount ──< MeterReading
                         │              └──< Assessment >── RevenueType
                         ├──< Assessment
                         └──< Payment ──< PaymentStatusAttempt
                                  └──< PaymentReversalRequest
ChannelStatement ──< ChannelStatementEntry >── Payment
FmisJournalBatch ──< linked payment IDs; reversal batches link to original batches
RevenueType ──< RevenueTarget
AuditEvent ── actor + target label/ID + before/after/metadata snapshots
```

Audit records deliberately store safe business fields, not passwords or raw
national-ID values. Duplicate matching uses national ID, phone, and email but
does not automatically merge records. Confirming a duplicate is a review
decision only; the user must resolve/merge records through an approved process.

## Authentication and role-based access

Browser clients call `GET /api/auth/csrf/` before login or other session-backed
write requests. Send the returned token in `X-CSRFToken`; retain the session
cookie. `GET /api/auth/me/` returns the signed-in user and role names.
`POST /api/auth/logout/` ends the session. Passwords must contain at least
eight characters, including an uppercase letter, a lowercase letter, and a
number; common-password and user-similarity checks also apply.
Production settings require a non-default secret and database password and
enable secure cookies, HTTPS redirect, and HSTS.

Run `python manage.py seed_roles` after migrations to provision:

| Role | Main capabilities |
| --- | --- |
| System Administrator | User/role administration, configuration, and full operational access |
| Revenue Supervisor | Review duplicate flags, approve/release water cycles, approve reversals, post FMIS batches |
| Revenue Officer | Payer lookup/creation, assessments, and payment capture |
| Water Billing Officer | Water accounts/readings, cycle creation, assessment register read access, and bill review queue |
| Auditor | Read-only access to payments, assessments, water, FMIS, audit, alerts, and reversal history |
| Taxpayer/Customer | View and pay only explicitly linked payer profiles |

The backend checks permissions on every protected endpoint; frontend menu
visibility is not authorization. Auditor-group accounts are blocked from
non-read HTTP methods by the API permission wrappers. Customer self-service
uses `PayerUser` links and does not accept a payer ID as proof of ownership.
Payment reversals and anomaly-cycle approvals enforce separation of duties:
the payment recorder/requester cannot approve their own reversal, and a water
cycle creator cannot approve or release that cycle.

`GET /api/audit/` is read-only and requires `audit.view_auditevent`. Auditors
cannot add, edit, or delete audit entries in Django admin. Business workflows
write audit events in the same transaction as the state change.

## Payer registry and assessments

- Payers support `INDIVIDUAL` and `BUSINESS`, a unique TIN, national ID,
  phone, and email.
- Payer entry requires a 5–20 character name, a 1–10 character TIN, an
  optional 8–10 digit national ID, and an optional 10–13 digit phone number.
  Email, payment references, and water account identifiers retain their
  format-specific limits.
- Role and revenue names, required review notes, and reversal reasons/decision
  notes use the 5–20 character rule. Optional meter-reading notes may be blank
  or contain 5–20 characters.
- Likely duplicates are flagged into an `OPEN` queue for human confirmation or
  dismissal; there is no automatic merge.
- Search accepts TIN, phone, email, national ID, account number, or payer name.
  Search values are validated and passed through Django ORM parameterized
  queries, not interpolated into SQL.
- Assessments have unique control numbers, due dates, currencies, penalties,
  and `OPEN`/`PART_PAID`/`PAID`/`ROLLED_OVER` states.
- The CSV assessment importer accepts up to 500 records and reports row-level
  accepted/rejected results. Invalid rows are not silently treated as success.

## Water billing

1. Create a water account linked to a payer and tariff class.
2. Record `ACTUAL`, `ROLLOVER`, `REPLACEMENT`, or `ESTIMATED` readings
   individually or using CSV. Actual decreases are rejected unless explicitly
   marked as rollover/replacement. Readings are entered chronologically.
3. Run one cycle per month. Billing uses configured progressive tariffs,
   carries outstanding balances into the next released assessment, and flags
   consumption above the configured 200% of three-month average threshold.
4. A cycle with anomalies or skipped accounts enters `REVIEW`. A different
   supervisor records a note and approves it; a different user from the cycle
   creator releases it. Assessment-linked payments are accepted only after
   release.
5. Retrieve a payer water statement with accounts, bills, linked payments, and
   outstanding balances.

Tariff tiers, service charges, meter rollover boundaries, and the anomaly
multiplier are currently configured in `backendcore/settings.py`. Move tariffs
to database-managed effective-dated records before multi-tenant production.
PDF bill generation and SMS/email delivery are not included in this POC.

## Payments, currency, and reconciliation

- Channels: `BANK`, `MOBILE_MONEY` (including the M-Pesa demo flow), and `CASH`.
- Currencies: `KES`, `USD`, and `SOS`. A capture request cannot mix currencies.
- `/api/payments/exchange-rates/` exposes clearly labelled mock rates to KES.
  Each new payment stores the rate, timestamp, source, and KES-equivalent
  amount used at capture; later rate changes do not rewrite that snapshot.
- Amounts remain separated by currency in collection reports and FMIS journal
  lines. FMIS batch headline totals are explicitly KES-equivalent totals.
- Provider callbacks require a five-minute timestamp-bound HMAC-SHA256
  signature and an idempotency key. A key replay with a different body returns
  HTTP 409. Bulk callback requests are capped at 500 records.
- Unresolved provider-status checks retain each attempt and stop after three.
  Permanent check errors remain visible for supervisor review.
- Payment reversal is a two-person workflow: request, separate approval or
  rejection, immutable payment history, assessment balance restoration, and a
  balanced reversal FMIS journal.
- Channel statement CSVs match external references, amounts, currencies, and
  channels. Daily reconciliation reports missing/mismatched references and
  totals per currency rather than adding unlike currencies.

Mock exchange rates and the mock FMIS/provider clients are demonstrations, not
live integrations. Configure authenticated provider adapters and operational
secrets before accepting real payments.

## FMIS and dashboard

Daily posting groups confirmed, non-reversed collections by revenue GL and
currency, checks debit/credit equality within each currency, and retries the
mock FMIS client up to three times with exponential backoff. Each batch stores
payment IDs for transaction drill-down, FMIS reference, attempts, and permanent
failure status. Reversal journals swap the original debit/credit direction.

Dashboard APIs provide revenue trends by revenue type/channel/currency,
monthly collection against configured targets, water billed/collected/arrears,
a labelled linear-regression next-quarter demonstration forecast, and alerts
for week-over-week collection drops or reversal spikes. Forecasts are
illustrative, not audited budgets or accounting projections. Targets are
configurable through permission-checked API endpoints or Django admin, with
before/after audit records.

## API route index

All list endpoints accept `page` (default `1`) and `page_size` (default `25`,
maximum `100`) and return bounded pagination metadata.

| Area | Main routes |
| --- | --- |
| Authentication | `GET /api/auth/csrf/`, `POST /api/auth/login/`, `GET /api/auth/me/`, `POST /api/auth/logout/` |
| Users and roles | `/api/admin/users/`, `/api/admin/roles/` |
| Payers | `GET /api/payers/search/`, `POST /api/payers/`, `PATCH /api/payers/{id}/`, `/api/payers/duplicates/`, `GET /api/payers/me/` |
| Assessments | `GET /api/assessments/`, `POST /api/assessments/create/`, `POST /api/assessments/bulk/` |
| Revenue configuration | `GET/POST /api/revenue-types/`, `PATCH /api/revenue-types/{revenue_code}/` |
| Water | `/api/water/accounts/`, `/api/water/readings/`, `/api/water/cycles/`, `/api/water/statements/{payer_id}/` |
| Payments | `/api/payments/capture/`, `/api/payments/`, `/api/payments/callback/`, `/api/payments/bulk/`, `/api/payments/exchange-rates/` |
| Payment review | `/api/payments/{id}/check-status/`, `/api/payments/{id}/reversal-requests/`, `/api/payments/reversals/` |
| Channel reconciliation | `/api/payments/statements/`, `/api/payments/statements/upload/`, `/api/payments/reconciliation/daily/` |
| FMIS | `/api/fmis/post-daily/`, `/api/fmis/batches/`, `/api/fmis/batches/{id}/` |
| Reporting and targets | `/api/reports/revenue-summary/`, `/api/dashboard/summary/`, `/api/dashboard/forecast/`, `/api/dashboard/alerts/`, `/api/dashboard/targets/` |
| Audit | `GET /api/audit/` |

The complete OpenAPI 3 contract is in `openapi.yaml`. Additional submission artifacts at the repository root include `ERD.md` (Mermaid entity-relationship diagram) and `ircub_postman_collection.json` (Postman v2.1 collection).

## Validation and tests

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

Run these with the selected local database available. For SQLite testing,
explicitly set `DB_ENGINE=django.db.backends.sqlite3`; for the recommended
PostgreSQL path, start the Compose stack and run the commands inside `backend`.
The test command runs **71 automated Django tests** across all 9 domain apps
(alongside **5 frontend unit tests** via `npm test` in `frontend/`):

| App / Suite | Coverage Summary |
| --- | --- |
| `accounts.tests` | Login by username/email, password policy, role name validation, role permission seeding, cached role choices, idempotent `seed_demo_data` |
| `audit.tests` | Tamper-evident audit logging, actor snapshots, read-only audit API access |
| `backendcore.tests` | Request JSON parsing, bounded pagination, rate limiting, security headers |
| `billing.tests` | Tiered water bill & 5-digit rollover/estimated reading calculations, billing cycle anomaly review & segregation of duties, parallel payment batching, HMAC & Idempotency-Key conflict handling, duplicate payer flagging, channel statement replay protection, cache invalidation |
| `dashboard.tests` | Month windowing, collections vs. targets, linear regression forecast, anomaly alerts |
| `payers.tests` | Payer creation, TIN uniqueness, duplicate detection & review workflow, customer self-service isolation |
| `payments.tests` | Multi-currency FX snapshots, mock exchange rate validation, 3x retry status checks, two-person payment reversals |
| `reconciliation.tests` | Balanced multi-currency FMIS journals, 3x backoff retries, double-post prevention, reversal journals |
| `revenue.tests` | Revenue type & GL mapping validation, effective date configuration |

## Operational limits and next work

- This POC uses a mock FMIS, mock provider-status client, and demonstration FX
  rates; no real bank, telecom, FMIS, SMS, or email credentials are included.
- Dashboard aggregates are cached for 30 seconds and revenue summaries for
  five minutes. Payment, reversal, revenue-type, target, and water-bill writes
  invalidate the affected reports. Payer-specific and user-specific responses
  are not shared through the cache. Compose uses Redis; bare local runs default
  to LocMemCache unless Redis is configured.
- The administrator role/permission choices are cached for five minutes and
  invalidated when roles are edited or the default roles are seeded.
- Local Compose runs Django's development server. Use a production WSGI server,
  managed PostgreSQL, HTTPS termination, secret management, and durable task
  processing before deployment.
- PDFs, SMS/email notifications, USSD simulation, and WebSockets are stretch
  items and are not represented as completed features.
- Start the React frontend only after backend migrations, permission gates,
  CSV errors, bill release, payment receipt, reversal, and reconciliation
  workflows pass on PostgreSQL.
