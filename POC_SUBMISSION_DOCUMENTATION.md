# IRCUB — Proof of Concept (POC) Submission Documentation

**Candidate Assessment:** Software Developer Evaluation — Farsight Africa Group (ICT Department)  
**Project:** Integrated Revenue Collection & Utility Billing Platform (IRCUB)  
**Live Frontend:** https://ircub.vercel.app/  
**Live Backend API:** https://ircub-backend.onrender.com  
**Source Repository:** https://github.com/chipukizii/IRCUB  

---

## 1. Executive Summary & Technology Stack

IRCUB is a functional full-stack Proof of Concept designed to automate tax revenue collection, state water utility billing, multi-channel payment intake, and General Ledger (GL) posting to the government Financial Management Information System (FMIS).

| Layer | Technology Choice | Purpose |
| :--- | :--- | :--- |
| **Backend Framework** | Python 3 + Django (Modular Monolith) | Domain APIs, RBAC, ACID transactions, ORM, validation |
| **Frontend Framework** | React 19 + TypeScript + Vite | Role-based SPA, tablet-friendly forms, dashboard |
| **Primary Database** | PostgreSQL 16 (Neon / Docker) | Production relational store with ACID & unique constraints |
| **Local Fallback DB** | SQLite 3 | Lightweight local development & test fallback |
| **Caching & Sessions** | Redis (`RedisCache` + `cached_db`) | Report caching, rate limiting, low-latency session reads |
| **App Server & Static** | Gunicorn + WhiteNoise | Production WSGI serving behind Render TLS proxy |
| **API & Docs** | OpenAPI 3 (`backend/openapi.yaml`), Postman v2.1, Mermaid + Visual ERD | Contract, testing, and schema documentation |
| **Deployment** | Vercel (Frontend), Render (Backend), Docker Compose (Local) | Hosted live demo + reproducible container stack |

---

## 2. Module-by-Module Compliance Audit (Met vs. Unmet Deliverables)

Below is a requirement-by-requirement breakdown against **Section 2: Proof of Concept (POC) Implementation** (Pages 6–9 of the evaluation brief).

### Module 1: User & Role Management
| Requirement | Status | Implementation & Notes |
| :--- | :--- | :--- |
| 6 hierarchical roles (`System Administrator`, `Revenue Supervisor`, `Revenue Officer`, `Water Billing Officer`, `Auditor`, `Taxpayer/Customer`) | **MET** | Seeded via `python manage.py seed_roles` in `accounts/`. |
| Database-backed dynamic permissions | **MET** | Uses Django `Group` + `Permission` models; every API endpoint enforces permissions server-side. |
| Custom roles & permission assignment | **MET** | `POST /api/admin/roles/` (with 5–20 char name validation) and `PATCH` support. |
| Segregation of duties | **MET** | Enforced in backend services: reversal requester cannot approve reversal; water cycle creator cannot approve/release cycle. |
| Secure login/logout & password policy | **MET** | Session + CSRF auth (`GET /api/auth/csrf/`, `POST /api/auth/login/`, `POST /api/auth/logout/`), 8+ char mixed-case + digit password policy. |
| Optional Two-Factor Authentication (2FA) | **UNMET (Deferred)** | Marked optional in the brief; omitted to prioritize core financial workflows within the 5-day POC window. |

### Module 2: Taxpayer & Customer Registry
| Requirement | Status | Implementation & Notes |
| :--- | :--- | :--- |
| Register individuals & businesses with unique TIN | **MET** | `payers` app enforces unique TIN, optional National ID, phone, and email. |
| Link one payer to multiple revenue obligations & water accounts | **MET** | Foreign keys from `Assessment` and `WaterAccount` to `Payer`. |
| Detect likely duplicate registrations & flag for review | **MET** | Matching phone, email, or National ID creates an `OPEN` `PayerDuplicateReview` record (`/api/payers/duplicates/`) without auto-merging. |
| 360-degree payer profile view | **MET** | Shows assessments, water accounts/bills, payments, and running balance; customer self-service (`/api/payers/me/`) isolates linked payers via `PayerUser`. |

### Module 3: Tax Revenue Assessment & Collection
| Requirement | Status | Implementation & Notes |
| :--- | :--- | :--- |
| Configurable revenue types with rates & GL codes | **MET** | `revenue` app (`/api/revenue-types/`) with category (`TAX`/`WATER`), GL code, rate type, and effective dates. |
| Unique payment reference / control number per assessment | **MET** | Auto-generated unique `control_number` on each `Assessment`. |
| Bulk CSV transaction uploader with row-level validation & summary | **MET** | `POST /api/assessments/bulk/` (up to 500 rows) returns total, accepted, rejected, and per-row rejection reason. |
| Tamper-evident audit tracking (who, when, before/after) | **MET** | Append-only `AuditEvent` table (`GET /api/audit/`) written inside the same DB transaction; read-only even for Auditors/Admins in Django Admin. |
| Advanced filters (payer, revenue type, amount, channel, status, date range) | **MET** | Supported across assessment and payment list endpoints with bounded pagination. |

### Module 4: Water Utility Billing
| Requirement | Status | Implementation & Notes |
| :--- | :--- | :--- |
| Meter readings (individual & CSV), rejecting lower readings unless rollover/replacement | **MET** | `billing` app rejects decreasing `ACTUAL` readings unless flagged `ROLLOVER` or `REPLACEMENT`, and handles 5-digit rollover (`99,990 → 00,015`). |
| Monthly billing cycle with tiered tariff, carried arrears & applied payments | **MET** | Progressive tiers from `WATER_TARIFF_CONFIG`, carries forward unpaid arrears, and updates balances on payment. |
| Flag abnormal consumption (>200% of 3-month average) before release | **MET** | Cycles with anomalies enter `REVIEW` (`WATER_ANOMALY_MULTIPLIER = 2.00`), requiring separate supervisor approval before release. |
| Customer statement showing bills, payments & running balance | **MET** | Exposed via `/api/water/statements/{payer_id}/` and customer UI. |
| Generate bill (PDF) and send mock SMS/email notification | **UNMET (Deferred)** | Documented in `README.md`: PDF rendering and live/mock SMS-email dispatch were deferred so core billing accuracy, anomaly review, and statements could be completed and tested first. |

### Module 5: Payment Channel Integration
| Requirement | Status | Implementation & Notes |
| :--- | :--- | :--- |
| Mock bank & mobile money APIs + dynamic FX rates (`USD` & local `KES`/`SOS`) | **MET** | `/api/payments/exchange-rates/` serves mock rates; each payment persists an immutable rate, timestamp, and KES-equivalent snapshot. |
| Initiate/receive payment + signed callback verification + status update | **MET** | `POST /api/payments/capture/`, `POST /api/payments/callback/`, and `POST /api/payments/bulk/` verify time-bounded HMAC-SHA256 + `Idempotency-Key` (`409` on body conflict) and update assessment status. |
| Retry failed status checks up to 3 times & notify supervisor on permanent failure | **MET** | `POST /api/payments/{id}/check-status/` persists each `PaymentStatusAttempt`, stops after 3 attempts, and flags permanent failures for supervisor review. |
| Daily channel reconciliation report comparing IRCUB vs. statement file | **MET** | `/api/payments/statements/upload/` & `/api/payments/reconciliation/daily/` match references, amounts, currencies, and channels. |

### Module 6: FMIS Posting & Reconciliation
| Requirement | Status | Implementation & Notes |
| :--- | :--- | :--- |
| Configurable revenue type to GL code mapping | **MET** | Stored on `RevenueType.gl_code`. |
| Daily journal batches (`Pending`, `Posted`, `Failed`, `Reversed`) | **MET** | `FmisJournalBatch` tracks all four states plus `attempts` and `fmis_reference`. |
| Post to mock FMIS API, store FMIS reference & prevent double-posting | **MET** | `POST /api/fmis/post-daily/` verifies `debits == credits` per currency, retries 3x with exponential backoff, and excludes already-posted payments. |
| Reconciliation screen (IRCUB vs. FMIS totals per GL & day, with drill-down) | **MET** | `/api/fmis/batches/` and `/api/fmis/batches/{id}/` store `payment_ids` for transaction-level drill-down. |

### Module 7: Dashboard with Predictive Analytics
| Requirement | Status | Implementation & Notes |
| :--- | :--- | :--- |
| Revenue trends by revenue type & channel | **MET** | `/api/dashboard/summary/` + React dashboard charts. |
| Collections vs. targets & water billed vs. collected | **MET** | `/api/dashboard/targets/` + water efficiency metrics. |
| Next-quarter predicted revenue (linear regression) | **MET** | `/api/dashboard/forecast/` computes a labeled linear regression projection. |
| Real-time alerts (collection drops, reversal spikes) | **MET** | `/api/dashboard/alerts/` with acknowledgement workflow. |
| Performance optimization (server-side aggregation + async updates) | **MET (Polling)** | Server-side aggregation cached in Redis (`30s` dashboard / `5m` summary) with write invalidation + 60-second frontend polling. *(WebSockets omitted in favor of polling for standard WSGI hosting.)* |

### POC Submission Deliverables (Page 9)
| Deliverable | Status | Location |
| :--- | :--- | :--- |
| Git repository with meaningful commit history | **MET** | https://github.com/chipukizii/IRCUB |
| README with setup, stack, assumptions & limitations | **MET** | `README.md` & `backend/README.md` |
| Entity Relationship Diagram (ERD) & seed/test scripts | **MET** | `ERD.md`, `erd_diagram.jpg`, `seed_roles`, `seed_demo_data` |
| API documentation (OpenAPI 3) & Postman collection | **MET** | `backend/openapi.yaml`, `ircub_postman_collection.json` |
| Automated tests & instructions | **MET** | **71** Django tests + **5** frontend unit tests |
| Deployment (Docker Compose + hosted demo link) | **MET** | `docker-compose.yml` + https://ircub.vercel.app/ |

---

## 3. Stated Assumptions

1. **Simulated External Systems:** Exchange rates (`KES`, `USD`, `SOS`), bank/mobile-money status checks, and FMIS REST postings are simulated with deterministic mock services; no real funds or live taxpayer data are used.
2. **Financial Year & Currency Handling:** Multi-currency totals remain separated by currency in collection reports and FMIS journal lines; FMIS batch headline totals are explicitly converted to `KES` using the payment's immutable capture-time FX snapshot.
3. **Human-in-the-Loop Duplicate Resolution:** Duplicate payer matches are never auto-merged because distinct taxpayers (e.g., family members or business representatives) can legitimately share a phone number or email.
4. **Forecast Interpretation:** The linear regression revenue forecast is an illustrative trend indicator, not an audited government budget projection.
5. **Cross-Origin Hosting:** In production, the React SPA on Vercel (`https://ircub.vercel.app`) communicates with Django on Render (`https://ircub-backend.onrender.com`) using HTTPS with `SameSite=None; Secure` session and CSRF cookies.

---

## 4. Engineering Tradeoffs

1. **Modular Monolith vs. Microservices:** Chose a Django modular monolith (`accounts`, `payers`, `revenue`, `billing`, `payments`, `reconciliation`, `dashboard`, `audit`) over separate microservices so payment creation, assessment balance updates, and audit events execute in a **single ACID database transaction** without distributed-transaction complexity.
2. **Redis Cache-Aside + Explicit Invalidation vs. Uncached Queries:** Caching dashboard (`30s` TTL) and revenue summary (`5m` TTL) aggregates in Redis—and explicitly invalidating keys on payment, reversal, target, or bill writes—eliminates repeated heavy aggregations against hosted PostgreSQL while keeping post-write totals fresh.
3. **`cached_db` Sessions vs. Pure DB Sessions:** Storing Django sessions in Redis backed by PostgreSQL eliminates a remote Postgres round-trip on every authenticated API call, cutting hosted-DB latency significantly.
4. **60-Second Polling vs. WebSockets:** Chose 60-second client polling over WebSockets so the backend deploys cleanly on standard WSGI (`gunicorn` + `whitenoise`) without requiring an ASGI/channel-layer infrastructure.
5. **Config-Driven Tariffs vs. DB Tariff Versioning:** Water tariff tiers are read from `settings.WATER_TARIFF_CONFIG` (never hard-coded in business logic) for POC simplicity, trading off runtime UI editing of tariff bands.

---

## 5. Known Limitations

- **No PDF Bill Export or Live SMS/Email Gateway:** Customer statements are rendered in the UI/API rather than exported as PDFs or dispatched via an SMS/SMTP provider.
- **No Two-Factor Authentication (2FA):** Optional 2FA was deferred; password complexity, CSRF, rate limiting, and RBAC are enforced instead.
- **Bulk Upload Cap:** CSV assessment uploads and bulk payment callbacks are capped at **500 records** per request to protect synchronous HTTP worker memory and timeouts.
- **Tariff Bands in Settings:** Moving tariff bands from `settings.py` into effective-dated database tables is recommended before multi-tenant production rollout.

---

## 6. Demo Login Accounts & Verification

All seeded demo accounts share the password configured via `DEMO_USER_PASSWORD` (e.g. `DemoPass123!` locally):

| Username | Role | Primary Flows to Test |
| :--- | :--- | :--- |
| `ircub_demo_admin` | System Administrator | Dashboard, Custom Roles, Users, FMIS, Audit |
| `ircub_demo_revenue` | Revenue Officer | Payer Search/Register, Assessments, Payment Capture |
| `ircub_demo_supervisor` | Revenue Supervisor | Duplicate Review, Cycle Approval, Reversal Approval, FMIS |
| `ircub_demo_water` | Water Billing Officer | `DEMO-WATER-001`, Meter Readings, Run Billing Cycle |
| `ircub_demo_auditor` | Auditor | Read-only verification (`POST` requests blocked with `403`) |
| `ircub_demo_customer` | Taxpayer/Customer | Self-service view (`Payer ID: 1`, `DEMO-WATER-001`, `KES 1000.00` bill) |

**Automated Test Results:**
- **Backend (`python manage.py test`):** **71 / 71 tests passing** across all 9 Django apps.
- **Frontend (`npm test` & `npm run build`):** **5 / 5 unit tests passing** and clean TypeScript + Vite production build.

---

## 7. AI Coding Assistant Declaration

In accordance with the evaluation instructions (Page 2), AI coding assistants (Antigravity / Gemini) were used as a development aid for scaffolding, refactoring, test generation, and documentation review. All architecture decisions, business rules, SQL/PL-SQL logic, and submitted code have been reviewed, tested, and verified by the candidate.
