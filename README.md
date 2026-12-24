# IRCUB — Integrated Revenue Collection & Utility Billing Platform (POC)

A full-stack Proof of Concept (POC) automating tax revenue collection, state water utility billing, multi-channel payment intake, and double-entry General Ledger (GL) posting to the government **Financial Management Information System (FMIS)**.

---

## 1. Technology Stack

| Layer | Technology |
| :--- | :--- |
| **Backend** | Python 3, Django (modular monolith), Gunicorn, WhiteNoise |
| **Frontend** | React 19, TypeScript, Vite |
| **Database** | PostgreSQL 16 (production / Docker), SQLite 3 (lightweight local fallback) |
| **Caching & Sessions** | Redis (`RedisCache` + `cached_db` sessions), `LocMemCache` local fallback |
| **API & Docs** | OpenAPI 3 (`backend/openapi.yaml`), Postman v2.1 (`ircub_postman_collection.json`), Mermaid + Visual ERD (`ERD.md`, `erd_diagram.jpg`) |
| **Deployment** | Docker Compose (`docker-compose.yml`), Render (`gunicorn backendcore.wsgi:application`) |

---

## 2. Implemented Modules (POC Coverage)

1. **User & Role Management (`accounts`)**
   - 6 database-backed roles: `System Administrator`, `Revenue Supervisor`, `Revenue Officer`, `Water Billing Officer`, `Auditor`, and `Taxpayer/Customer`.
   - Custom role creation (5–20 character name validation) with dynamic permission assignment.
   - Session + CSRF authentication (`GET /api/auth/csrf/`, `POST /api/auth/login/`, `GET /api/auth/me/`, `POST /api/auth/logout/`), password complexity policy, and strict **segregation of duties** (reversal requester ≠ approver; billing cycle creator ≠ approver/releaser).
2. **Taxpayer & Customer Registry (`payers`)**
   - Individual & Business payers with unique TIN, optional National ID, phone, and email.
   - 360-degree payer profile (assessments, water accounts, payments, balance).
   - **Duplicate Detection & Flagging:** Matching phone, email, or National ID automatically creates an `OPEN` record in `PayerDuplicateReview` (`/api/payers/duplicates/`) for human review without auto-merging.
   - Strict customer self-service isolation (`GET /api/payers/me/`) via `PayerUser` links.
3. **Tax Revenue Assessment & Collection (`revenue`, `billing`, `audit`)**
   - Configurable revenue types mapped to GL codes (`/api/revenue-types/`).
   - Assessments with unique control numbers, due dates, and statuses (`OPEN`, `PART_PAID`, `PAID`, `ROLLED_OVER`).
   - Bulk CSV uploader (`/api/assessments/bulk/`, up to 500 rows) with row-level accepted/rejected summary and reasons.
   - Tamper-evident append-only `AuditEvent` log (`GET /api/audit/`) storing actor, action, timestamp, and before/after snapshots.
4. **Water Utility Billing (`billing`)**
   - Water accounts linked to payers and tariff classes (`DOMESTIC`, `COMMERCIAL`, `INSTITUTIONAL`).
   - Individual & CSV meter reading capture (`ACTUAL`, `ROLLOVER`, `REPLACEMENT`, `ESTIMATED`), rejecting decreases unless flagged as rollover/replacement, and handling 5-digit meter rollovers (`99,990 → 00,015`).
   - Monthly billing cycles applying configurable progressive tariffs, carrying forward arrears, and flagging **abnormal consumption (>200% of 3-month average)** into `REVIEW` before release.
5. **Payment Channel Integration (`payments`)**
   - Supports `BANK`, `MOBILE_MONEY`, and `CASH` across `KES`, `USD`, and `SOS`.
   - Dynamic mock exchange rates (`/api/payments/exchange-rates/`) with immutable rate/timestamp/KES-equivalent snapshots stored on each payment.
   - Time-bounded **HMAC-SHA256** webhook verification + **Idempotency-Key** enforcement (`idempotent_replay: true` on exact replay, `409 Conflict` on body mismatch) + unique `external_ref` constraint.
   - Unresolved status checks (`/api/payments/{id}/check-status/`) retry up to **3 times** before escalating for supervisor review.
   - Daily channel statement CSV upload & reconciliation (`/api/payments/reconciliation/daily/`).
6. **FMIS Posting & Reconciliation (`reconciliation`)**
   - Daily journal batching (`POST /api/fmis/post-daily/`) grouped by GL code and currency, verifying `total_debits == total_credits` per currency.
   - Retries mock FMIS up to **3 times** with exponential backoff, stores `fmis_reference`, prevents double-posting already-posted payments, supports reversal journals, and provides transaction-level drill-down (`/api/fmis/batches/{id}/`).
7. **Executive Dashboard & Predictive Analytics (`dashboard`)**
   - Revenue trends by revenue type, channel, and currency (`/api/dashboard/summary/`).
   - Collections vs. configurable targets (`/api/dashboard/targets/`) and water collection efficiency.
   - Next-quarter **linear regression** demonstration forecast (`/api/dashboard/forecast/`).
   - Real-time anomaly alerts (`/api/dashboard/alerts/`) for collection drops and reversal spikes, refreshed via 60-second polling and backed by Redis caching + explicit write invalidation.

---

## 3. Stated Assumptions & Engineering Tradeoffs

| Area | Assumption / Tradeoff |
| :--- | :--- |
| **Architecture** | **Modular Monolith over Microservices:** Keeps financial state updates, assessment balances, and audit logs inside a single ACID database transaction without distributed-transaction overhead. |
| **External Integrations** | **Mocked Providers:** Exchange rates, bank/mobile-money status checks, and FMIS REST endpoints are simulated with deterministic mock services; no real funds or external credentials are used. |
| **Duplicate Payers** | **Flag-for-Review over Auto-Merge:** Suspected duplicates (same phone/email/national ID) are queued in `OPEN` status for supervisor decision rather than auto-merged, preventing accidental corruption of distinct taxpayers sharing a contact. |
| **Caching & Latency** | **Redis Cache-Aside + `cached_db` Sessions:** Dashboard (30s TTL) and revenue summary (5m TTL) are cached in Redis with explicit invalidation on payment/reversal/bill writes, and `SESSION_ENGINE = "cached_db"` avoids a remote Postgres round-trip on every authenticated request. |
| **Real-Time Updates** | **60-Second Polling over WebSockets:** Keeps deployment simple behind standard WSGI (`gunicorn` + `whitenoise`) without requiring an ASGI/WebSocket server. |
| **Forecasting** | **Linear Regression:** Used as a lightweight, transparent demonstration model for next-quarter trend projection, not as an audited budget forecast. |

---

## 4. Known Limitations & Stretch Items

- **PDF Bill Generation & Live SMS/Email Delivery:** Excluded from this POC; billing statements are returned via JSON/UI.
- **WebSockets / Server-Sent Events:** Replaced by 60-second client polling on the dashboard.
- **Tariff Effective Dating:** Tariff tiers and fixed charges are currently configured in `backendcore/settings.py`; multi-tenant production should move them to database-managed effective-dated tables.
- **Bulk Limits:** CSV assessment uploads and bulk payment callbacks are capped at 500 records per request.

---

## 5. Local Setup Instructions

### Option A: Docker Compose (Recommended — PostgreSQL + Redis + Backend)
```powershell
docker compose --env-file .env.example up --build
```
Then seed demo accounts in a second terminal:
```powershell
$env:DEMO_USER_PASSWORD="DemoPass123!"
docker compose exec -e DEMO_USER_PASSWORD=DemoPass123! backend python manage.py seed_demo_data
```

### Option B: Bare Local Run (SQLite Fallback + Frontend)

**1. Backend (`waterbill/backend/`):**
```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

$env:DB_ENGINE="django.db.backends.sqlite3"
$env:DB_NAME=".\db.sqlite3"
$env:DEMO_USER_PASSWORD="DemoPass123!"

python manage.py migrate
python manage.py seed_roles
python manage.py seed_demo_data
python manage.py runserver 127.0.0.1:8000
```

**2. Frontend (`waterbill/frontend/`):**
```powershell
cd frontend
npm install
# Optional: set VITE_API_BASE_URL in frontend/.env (defaults to http://localhost:8000)
npm run dev
```
Open `http://localhost:5173`.

---

## 6. Demo Users for Testing Login

All synthetic demo accounts created by `seed_demo_data` share the password set in `DEMO_USER_PASSWORD` (e.g. `DemoPass123!`):

| Username | Email | Role | Notes |
| :--- | :--- | :--- | :--- |
| `ircub_demo_admin` | `ircub-demo-admin@example.test` | System Administrator | Full access, roles, users, FMIS, dashboard |
| `ircub_demo_revenue` | `ircub-demo-revenue@example.test` | Revenue Officer | Register payers, create assessments, capture payments |
| `ircub_demo_supervisor` | `ircub-demo-supervisor@example.test` | Revenue Supervisor | Review duplicates, approve/release cycles, approve reversals, post FMIS |
| `ircub_demo_water` | `ircub-demo-water@example.test` | Water Billing Officer | Water accounts, meter readings, run billing cycles |
| `ircub_demo_auditor` | `ircub-demo-auditor@example.test` | Auditor | Strict read-only access (write requests return `403`) |
| `ircub_demo_customer` | `ircub-demo-customer@example.test` | Taxpayer/Customer | Linked to `Payer ID: 1`, `DEMO-WATER-001`, and `KES 1000.00` bill |

---

## 7. Automated Tests & Verification Results

### Run Commands
```powershell
# Backend (from waterbill/backend/)
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test -v 2

# Frontend (from waterbill/frontend/)
npm test
npm run build
```

### Verified Test Summary
- **Backend (`manage.py test`):** **71 / 71 tests passing** across all 9 domain apps:
  - `accounts.tests`: Username/email login, password policy, role name validation, role permission seeding, cached role choices, idempotent `seed_demo_data`.
  - `audit.tests`: Tamper-evident audit logging, actor snapshots, read-only audit API enforcement.
  - `backendcore.tests`: JSON request parsing, bounded pagination, rate limiting (`429`), security headers.
  - `billing.tests`: Tiered water billing, 5-digit rollover & estimated readings, billing cycle anomaly review & segregation of duties, parallel batch processing, HMAC + `Idempotency-Key` (`409` body conflict), duplicate `external_ref` rejection, duplicate payer flagging, channel statement replay protection, cache invalidation.
  - `dashboard.tests`: Month windowing, collections vs. targets, linear regression forecast, anomaly alerts, Redis-failure fallback.
  - `payers.tests`: Payer creation, unique TIN, duplicate review queue, customer self-service isolation.
  - `payments.tests`: Multi-currency FX snapshots, mock exchange rate validation, 3x retry status checks, two-person payment reversals.
  - `reconciliation.tests`: Balanced multi-currency FMIS journals, 3x exponential backoff retries, double-post prevention, reversal journals.
  - `revenue.tests`: Revenue type & GL mapping validation, effective dates.
- **Frontend (`npm test` & `npm run build`):** **5 / 5 unit tests passing** (input validation rules) and clean TypeScript + Vite production bundle (`29` modules).

---

## 8. API Documentation, Postman & ERD

- **OpenAPI 3 Spec:** [`backend/openapi.yaml`](backend/openapi.yaml)
- **Postman Collection (v2.1):** [`ircub_postman_collection.json`](ircub_postman_collection.json)
- **Entity Relationship Diagram:** [`ERD.md`](ERD.md) and [`erd_diagram.jpg`](erd_diagram.jpg)
