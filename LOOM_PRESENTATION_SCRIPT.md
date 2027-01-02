# IRCUB — Detailed 8-Minute Loom Presentation Script (Copy-Paste Ready)

**Live Frontend:** https://ircub.vercel.app/  
**Live Backend API:** https://ircub-backend.onrender.com/  
**Repository:** https://github.com/chipukizii/IRCUB  
**Demo Password (all 6 roles):** `DemoPass123!` *(or your configured `DEMO_USER_PASSWORD`)*

---

## Pre-Recording Checklist (30 seconds before clicking Record)
1. Open **Tab 1:** `https://ircub.vercel.app/` (Sign In page).
2. Open **Tab 2:** `https://ircub-backend.onrender.com/` (live JSON API index — warms up Render before you record).
3. Open **Tab 3:** Your GitHub repo (`ERD.md` showing the visual diagram + Mermaid schema).
4. Keep a small sticky note of the demo usernames: `ircub_demo_admin`, `ircub_demo_water`, `ircub_demo_supervisor`, `ircub_demo_customer`.

---

## 0:00 – 1:15 | Intro: The Problem, What We Built & System Architecture
*[Start on Tab 1 (`https://ircub.vercel.app/`), then briefly switch to Tab 3 (`ERD.md`) and Tab 2 (`ircub-backend.onrender.com`).]*

"Hey everyone! Today I’m walking you through **IRCUB**—the **Integrated Revenue Collection and Utility Billing Platform** built for the Ministry of Finance and the State Water Agency.

Let’s start with the **problem**. Historically, tax collection and water utility billing sit in disconnected silos—leading to duplicate taxpayer records, manual reconciliation errors, unflagged abnormal water bills, double-posted payments, and delayed reporting into the government’s **FMIS (Financial Management Information System)**.

To solve this, I designed and deployed a full-stack system:
- **Frontend:** A **React + TypeScript** single-page app hosted on **Vercel**, designed for both desktop officers and tablet use.
- **Backend:** A **Django** REST-style API hosted on **Render** behind Gunicorn and WhiteNoise.
- **Data & Caching Layer:** **PostgreSQL 16** as the relational source of truth, paired with **Redis** for caching and low-latency sessions.

Now, a quick **architecture decision**: I chose a **modular monolith** over microservices. In a financial platform, when a payment lands, three things must succeed or fail together: creating the payment record, updating the assessment balance, and writing an audit event. A modular monolith lets all three run inside a **single ACID database transaction (`transaction.atomic()`)** without distributed-transaction complexity. At the same time, every domain—`accounts`, `payers`, `revenue`, `billing`, `payments`, `reconciliation`, `dashboard`, and `audit`—is strictly separated, so any module like `payments` can be extracted into its own service later if scale demands it."

---

## 1:15 – 2:30 | Module 1 & 7: RBAC, Security & Executive Dashboard
*[Sign in as `ircub_demo_admin` / `DemoPass123!`. Stay on Dashboard first, then open Administration.]*

"I’m signing in as `ircub_demo_admin`, our **System Administrator**.

First, we land on the **Executive Dashboard**. Here we track:
1. **Revenue trends over time** broken down by revenue type and payment channel.
2. **Collections vs. monthly targets** and **water billed vs. collected** (collection efficiency).
3. A **next-quarter revenue forecast** powered by a labeled **linear regression** model.
4. **Real-time anomaly alerts**—for example, sudden week-over-week drops in collections or spikes in payment reversals, which supervisors can acknowledge right here.

From a **performance** standpoint, running heavy aggregations against a hosted PostgreSQL database on every page load would be slow. So I implemented **Redis Cache-Aside with Explicit Write Invalidation**: dashboard aggregates are cached for 30 seconds and revenue summaries for 5 minutes, and any payment, reversal, target, or bill write immediately invalidates the affected cache keys. Plus, Django sessions use **`cached_db`** (backed by Redis) with `DB_CONN_MAX_AGE = 300` so authenticated requests don’t pay a remote Postgres round-trip on every call. The dashboard also refreshes automatically via **60-second polling**—a deliberate tradeoff over WebSockets so the app deploys cleanly on standard Gunicorn/WSGI.

*[Click into Administration → Roles & Users.]*

Under **Administration**, we have **six database-backed roles**: System Administrator, Revenue Supervisor, Revenue Officer, Water Billing Officer, Auditor, and Taxpayer/Customer—plus the ability to create custom roles and assign granular permissions. Crucially, **every permission is enforced on the backend API**, not just hidden in the UI, and we enforce **segregation of duties**: the user who requests a reversal cannot approve it, and the user who creates a water cycle cannot release it."

---

## 2:30 – 3:45 | Module 2: Taxpayer Registry & Duplicate Flagging
*[Click into Payers, search `DEMO`, open the payer profile, then open Duplicate Reviews.]*

"Moving to the **Taxpayer & Customer Registry**. When I search `DEMO`, we open our seeded payer’s **360-degree profile**: personal/business details, unique TIN, linked water account `DEMO-WATER-001`, assessments, payment history, and current balance.

Now, what happens if an officer registers a new payer with a unique TIN, but reuses an existing **phone number, email, or National ID**? That’s an important **data-integrity tradeoff**: we allow the registration (so legitimate family members or business representatives sharing a contact aren’t blocked), and we **never auto-merge** financial identities. Instead, the backend automatically flags the pair into **Duplicate Reviews** in `OPEN` status, where a supervisor can review both records side-by-side and explicitly confirm or dismiss the flag."

---

## 3:45 – 4:45 | Module 3: Tax Assessments, Bulk CSV & Tamper-Evident Audit Log
*[Click into Assessments, show revenue types/CSV uploader, then open Audit Log.]*

"In **Tax Assessments & Collection**, revenue types are configured with their **GL codes**, rate types, and effective dates, and every assessment generates a unique **control number**.

For bulk intake, our **CSV uploader** accepts up to 500 records per request, validates every row before saving, and returns a detailed summary of total rows, accepted rows, rejected rows, and the exact reason each failed row was rejected. And across the entire frontend, API errors are translated into plain-English messages—so non-technical officers never see cryptic HTTP status codes.

*[Click into Audit Log.]*

Every create, update, approval, and reversal writes an **append-only `AuditEvent`** inside the same database transaction, capturing the actor, timestamp, and before-and-after snapshots. Audit entries are strictly read-only—not even an Admin or Auditor can alter or delete them."

---

## 4:45 – 5:55 | Module 4: Water Utility Billing & Anomaly Detection
*[Log out → sign in as `ircub_demo_water` / `DemoPass123!` (or stay as Admin) → open Water Billing.]*

"Next, let’s look at **Water Utility Billing**—let’s inspect water account `DEMO-WATER-001`.

Officers can capture meter readings individually or via CSV. The system validates readings chronologically and rejects any decreasing `ACTUAL` reading unless it’s explicitly flagged as a **5-digit meter rollover** (for example, `99,990 → 00,015` giving `25 m³`) or a **meter replacement**—and estimated readings automatically average the last 3 actual consumptions.

When a monthly **billing cycle** runs, it applies progressive domestic, commercial, or institutional tariffs from configuration (never hard-coded in business logic), carries forward unpaid arrears, and checks for **abnormal consumption**. Any account exceeding **200% of its 3-month average** is flagged, putting the cycle into `REVIEW` so a different supervisor must approve and release it before bills become payable."

---

## 5:55 – 7:05 | Module 5 & 6: Payments, Idempotency & FMIS Reconciliation
*[Open Payments, then Reconciliation (FMIS).]*

"In **Payments**, we support **Bank**, **Mobile Money**, and **Cash** across `KES`, `USD`, and `SOS`. Dynamic exchange rates are fetched from our mock rates endpoint, and every payment stores an **immutable FX snapshot** (rate, timestamp, and KES equivalent) at capture time so later rate fluctuations never alter historical accounting.

To guarantee **zero duplicate payments**:
1. Provider callbacks verify a **5-minute time-bounded HMAC-SHA256** signature.
2. Every callback requires an **Idempotency-Key**: an exact retry returns the original response (`idempotent_replay: true`), while reusing a key with a modified payload returns `409 Conflict`.
3. `external_ref` has a database unique constraint, and unresolved provider status checks retry up to **3 times** before escalating for supervisor review.

*[Open Reconciliation / FMIS.]*

In **FMIS Posting & Reconciliation**, daily confirmed, non-reversed collections are grouped by **GL code and currency**. Before posting to the mock FMIS REST endpoint, the service verifies **debits equal credits within each currency**. Failed postings retry up to **3 times with exponential backoff** before marking the batch `FAILED` for manual review, already-posted payments can never be double-posted, and supervisors can drill down from any batch straight to the underlying transactions."

---

## 7:05 – 8:00 | Customer Self-Service, Assumptions, Limitations & Wrap-Up
*[Log out → sign in as `ircub_demo_customer` / `DemoPass123!`.]*

"Finally, signing in as `ircub_demo_customer` demonstrates **Taxpayer Self-Service**. Through explicit `PayerUser` ownership links, customers only see their own payer profile, water account `DEMO-WATER-001`, and their released `KES 1000.00` bill.

To wrap up with our **assumptions and known limitations**:
- **Mocked External Systems:** Exchange rates, provider status checks, and FMIS REST endpoints are simulated—no real funds or live taxpayer data are used.
- **Deferred Stretch Items:** PDF bill generation, live SMS/email gateways, optional 2FA, and WebSockets were intentionally deferred to focus on core financial accuracy, idempotency, and auditability; bulk uploads are capped at 500 rows per synchronous request.
- **Config-Driven Tariffs:** Tariff bands live in `settings.py` for this POC and would move to effective-dated database tables for multi-tenant production.

Everything is verified by **71 passing Django unit and integration tests**, **5 frontend unit tests**, an OpenAPI 3 spec, a Postman collection, a visual + Mermaid ERD, and Docker Compose. Thank you for watching—I’m ready for your questions!"
