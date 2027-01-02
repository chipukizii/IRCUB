# IRCUB — Panel Q&A & System Design Walkthrough Guide

Use this step-by-step guide to prepare for the **15-minute live Q&A** after your Loom/demo walkthrough. Every answer is grounded directly in the architecture, tradeoffs, and code you built for **IRCUB**.

---

## Step 1: Architecture & System Design Questions

### Q1. Why did you choose a Django modular monolith instead of microservices?
- **What they are testing:** Whether you pick architecture based on actual constraints rather than hype.
- **Your Answer:**
  > *"In a financial system, when a payment is captured, three things must happen together atomically: the `Payment` row is created, the `Assessment` balance/status updates, and an `AuditEvent` is recorded. With a modular monolith, all of that runs inside a single ACID database transaction (`transaction.atomic()`). Microservices would have introduced distributed-transaction complexity (Sagas/outbox), network latency, and DevOps overhead for a 5-day POC. Instead, I enforced strict domain boundaries across nine Django apps (`accounts`, `payers`, `revenue`, `billing`, `payments`, `reconciliation`, `dashboard`, `audit`, `backendcore`). If payment volume ever requires independent scaling, `payments` can be extracted into its own service cleanly because the domain boundaries are already separated."*

### Q2. How would this system handle 5,000+ payments per minute at month-end?
- **What they are testing:** Bottleneck identification and horizontal scaling strategy.
- **Your Answer:**
  > *"Right now, bulk uploads and callbacks are capped at 500 records per synchronous HTTP request to protect worker memory and timeouts, and valid records are processed in parallel by revenue category using a worker pool. To scale to 5,000+ payments/minute in production, I would:*
  > 1. *Put an **asynchronous queue** (e.g., Celery + Redis or RabbitMQ) in front of `process_payment_batch` so the API validates the HMAC signature and `Idempotency-Key`, persists the raw intake payload, and immediately returns `202 Accepted`.*
  > 2. *Scale **stateless Gunicorn workers** horizontally behind a load balancer (already possible because sessions are in Redis via `cached_db`).*
  > 3. *Add **PostgreSQL range partitioning** on `payment(paid_at)` and covering indexes (`(paid_at, revenue_code) INCLUDE (amount)`) so 50M+ row queries stay fast via partition pruning and index-only scans.*
  > 4. *Route heavy dashboard/audit reads to a **PostgreSQL read replica**."*

---

## Step 2: Payments, Idempotency & Concurrency Questions

### Q3. How do you guarantee a payment is never processed or posted to FMIS twice?
- **What they are testing:** Idempotency at API, application, and database layers.
- **Your Answer:**
  > *"We enforce idempotency at three layers—never relying on just one:*
  > 1. *API Layer (`Idempotency-Key`):** Every callback stores its key and request hash in `IdempotencyRecord`. An exact retry returns the original response with `idempotent_replay: true`; reusing the same key with a different body returns `409 Conflict`.*
  > 2. *Database Layer (`external_ref`):** `Payment.external_ref` has a `UNIQUE` constraint, and `IntegrityError` is caught cleanly in `transaction.atomic()`, so even two simultaneous threads cannot insert the same payment.*
  > 3. *FMIS Layer:* `post_daily_collections_to_fmis` only selects payments with `fmis_status = 'PENDING'` and updates them to `'POSTED'` with `fmis_batch_ref` inside the same transaction as saving the `FmisJournalBatch`. Re-running `post-daily` for the same date creates zero duplicate batches."*

### Q4. How do you prevent forged or replayed webhook callbacks?
- **What they are testing:** Webhook security beyond basic auth.
- **Your Answer:**
  > *"Every provider callback must include `X-Signature` and `X-Timestamp`. We verify a **5-minute time-bounded HMAC-SHA256** signature using `hmac.compare_digest` (constant-time comparison to prevent timing attacks). Expired timestamps or invalid signatures are rejected with `401 Unauthorized` before any database write occurs."*

### Q5. What happens if the bank/mobile-money provider or FMIS is down?
- **What they are testing:** Resilience, retries, and failure visibility.
- **Your Answer:**
  > *"For provider status checks, `POST /api/payments/{id}/check-status/` logs every `PaymentStatusAttempt` and stops after **3 retries**, leaving permanent failures visible in the supervisor queue rather than looping infinitely. For FMIS posting, `post_daily_collections_to_fmis` retries up to **3 times with exponential backoff** (`0.5s`, `1.0s`, ...). If all 3 fail, it marks the `FmisJournalBatch` and its linked payments as `FAILED` with `last_error` so a supervisor can review and re-trigger safely once FMIS recovers."*

---

## Step 3: Data Integrity, Security & Governance Questions

### Q6. Why do you flag duplicate payers instead of automatically merging them?
- **What they are testing:** Domain judgment and financial data safety.
- **Your Answer:**
  > *"Auto-merging financial identities is dangerous—two family members or a business and its accountant can legitimately share a phone number or email. Instead, when a new payer matches an existing phone, email, or national ID, we allow registration (with a unique TIN) and automatically create an `OPEN` `PayerDuplicateReview` record. A supervisor then explicitly confirms or dismisses it, keeping financial history clean and auditable."*

### Q7. How do you enforce Segregation of Duties and prevent audit tampering?
- **What they are testing:** Authorization depth and compliance controls.
- **Your Answer:**
  > *"First, authorization is enforced on every backend API endpoint via Django permission wrappers—never just hidden in the React menu. Auditors are blocked from all non-read HTTP methods (`403 Forbidden`). Second, sensitive workflows check actor identity: the user who requests a payment reversal cannot approve it, and the user who creates a water billing cycle cannot approve or release it. Third, every state change writes an append-only `AuditEvent` (with actor, timestamp, and before/after snapshots) inside the same database transaction, and `AuditEvent` is read-only even in Django Admin."*

### Q8. How did you handle cross-origin security between Vercel (`ircub.vercel.app`) and Render (`ircub-backend.onrender.com`)?
- **What they are testing:** Practical full-stack deployment & browser security knowledge.
- **Your Answer:**
  > *"Because the frontend and backend sit on different domains (`vercel.app` vs `onrender.com`), standard `SameSite=Lax` cookies are blocked by browsers on cross-site `POST` requests. We configured `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` explicitly for `https://ircub.vercel.app`, enabled `SECURE_PROXY_SSL_HEADER` behind Render's TLS proxy, and enforced `SameSite=None; Secure` on both session and CSRF cookies—while also supporting a same-origin Vercel `/api/*` rewrite."*

---

## Step 4: Water Billing, Multi-Currency & Performance Questions

### Q9. How do you handle multi-currency accounting without mixing currencies?
- **What they are testing:** Financial accuracy in multi-currency systems.
- **Your Answer:**
  > *"We never add `KES + USD + SOS` together directly. Each payment stores its original `amount` and `currency`, plus an immutable snapshot of `exchange_rate_to_kes`, `base_amount_kes`, and rate source at capture time—so later FX rate changes never rewrite historical books. Collection reports separate totals by currency, and FMIS journal lines verify `total_debits == total_credits` **within each currency** before posting."*

### Q10. How do you handle meter rollovers and abnormal water consumption?
- **What they are testing:** Edge-case handling in utility billing.
- **Your Answer:**
  > *"Decreasing `ACTUAL` meter readings are rejected by default to catch typos. However, if flagged as `ROLLOVER` on a 5-digit meter (e.g., `99,990 → 00,015`), consumption is computed as `(100,000 - previous) + current = 25 m³`. Estimated readings use the average of the last 3 actual consumptions. Before a billing cycle is released, any account exceeding `200%` of its 3-month average is flagged and moves the cycle to `REVIEW`, requiring separate supervisor sign-off."*

### Q11. How did you solve slow latency against hosted PostgreSQL, and what are the tradeoffs of your caching strategy?
- **What they are testing:** Performance tuning and cache invalidation awareness.
- **Your Answer:**
  > *"Against a remote hosted Postgres (like Neon), every uncached request pays a TLS + network round-trip. I solved this in three ways:*
  > 1. *Changed `SESSION_ENGINE` to `cached_db` so authenticated requests read sessions from **Redis** instead of querying Postgres every time.*
  > 2. *Enabled `DB_CONN_MAX_AGE = 300` with health checks to reuse warm database connections.*
  > 3. *Used **Cache-Aside + Explicit Invalidation** in Redis for dashboard (`30s` TTL) and revenue summary (`5m` TTL) reports, with graceful fallback to Postgres if Redis is down. The tradeoff is a small write-path invalidation step whenever a payment, reversal, target, or bill is saved—in exchange for fast reads and zero stale totals."*

---

## Step 5: Honest Scope & "What Would You Improve Next?"

### Q12. What did you intentionally leave out of the POC, and what would you build next for production?
- **What they are testing:** Self-awareness, prioritization, and production readiness.
- **Your Answer:**
  > *"To deliver all 7 core modules cleanly within the 5-day window, I documented four intentional POC boundaries:*
  > 1. *PDF bill export and live SMS/email gateways (currently JSON/UI statements).*
  > 2. *Optional 2FA (currently password policy + CSRF + rate limiting + RBAC).*
  > 3. *WebSockets (replaced with 60-second polling so it runs cleanly on standard Gunicorn/WSGI).*
  > 4. *Tariff bands live in `settings.py` rather than effective-dated database tables.*
  >
  > *For production, my immediate next steps would be: moving tariffs to effective-dated DB tables, offloading bulk CSV/webhook processing to Celery + Redis workers, integrating real bank/M-Pesa/FMIS credentials via a secrets manager, and adding Playwright E2E tests in CI."*

---

## Step 6: Code Optimization Cheat Sheet (If They Pick Any Function)

If the panel points to **any** function in your code and asks *"How is this optimized?"* or *"How would you optimize this?"*, use this **3-part formula**:
1. **What it avoids:** (e.g., *"Avoids N+1 queries / full table scans / float drift"*)
2. **The professional term:** (from the table below)
3. **The complexity / impact:** (e.g., *"Turns `O(N)` DB round-trips into `O(1)`"*).

| Situation in Code | Professional Term to Use | Ready-to-Say Explanation |
| :--- | :--- | :--- |
| **Looping over related models** | **Eager Loading / Eliminating N+1 Queries** (`select_related`, `prefetch_related`) | *"Instead of executing a separate query per record inside a loop, we eager-load relations so the query count stays constant (`O(1)` round-trips) regardless of dataset size."* |
| **Validating bulk CSV / JSON batches** | **Batch Pre-fetching & `O(1)` Hash/Set Lookups** | *"We load active revenue codes, payer IDs, and existing references into a `set`/`dict` once before the loop, making per-row validation `O(1)` instead of `N` database lookups."* |
| **Reports, totals, dashboards** | **Database-Side Pushdown Aggregation** (`SUM`, `GROUP BY`, `.values().annotate()`) | *"We push aggregation and pagination down to PostgreSQL rather than loading raw rows into Python memory—minimizing network I/O and memory footprint."* |
| **Repeated read endpoints** | **Cache-Aside with Explicit Write Invalidation** | *"We serve hot aggregates from Redis (`30s`–`5m` TTL) and explicitly invalidate keys on writes, trading a tiny write-path hook for sub-millisecond reads."* |
| **Input / signature / auth checks** | **Fail-Fast / Early Return** | *"We validate cheap invariants first—HMAC signature, timestamp, `Idempotency-Key`, and JSON schema—and short-circuit before acquiring locks or hitting the database."* |
| **Parallel batch processing** | **Bounded Concurrency & Short Critical Sections** | *"We partition work across a bounded worker pool and keep `transaction.atomic()` blocks as short as possible to minimize lock contention and deadlock risk."* |
| **SQL date / filter queries** | **Sargable Predicates & Covering Indexes** | *"We write range filters like `paid_at >= start AND paid_at < end` instead of wrapping columns in functions, enabling index range scans and partition pruning."* |
| **Money & tariff math** | **Fixed-Point `Decimal` Arithmetic & Config-Driven Rules** | *"We use `Decimal` (`ROUND_HALF_UP`) to eliminate floating-point rounding drift, and keep tariff bands in config so rate changes don't require code edits."* |
| **List endpoints** | **Bounded Pagination & Payload Projection** | *"All list endpoints enforce bounded pagination (`page_size <= 100`) and project only needed fields, preventing unbounded memory spikes."* |

