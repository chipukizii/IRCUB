# IRCUB Revenue Frontend

Responsive React/Vite workspace for the IRCUB modular-monolith backend. Navigation and actions are shown using the signed-in user's effective Django permissions; the backend remains authoritative for authorization.

## Run locally

1. Start the Django API from `backend` at `http://localhost:8000`.
2. From this folder, install dependencies and start Vite:

   ```powershell
   npm.cmd install
   npm.cmd run dev
   ```

3. Open `http://localhost:5173` and sign in with a backend user.

The app uses Django session cookies and obtains a fresh CSRF token before each state-changing request. Local development and deployed builds use same-origin `/api` proxying: Vite forwards `/api/*` to `http://localhost:8000`, and Vercel rewrites `/api/*` to the backend deployment. No `VITE_API_BASE_URL` override is required.

For local development, keep the frontend and API origins in Django's
`CORS_ALLOWED_ORIGINS`/`CSRF_TRUSTED_ORIGINS` configuration. The backend also
includes `http://localhost:5173` and `http://127.0.0.1:5173` as local defaults.
If login returns 403, inspect the login response in browser DevTools: a Django
CSRF HTML response normally indicates an origin/trusted-origin mismatch or a
missing CSRF cookie/header, while a JSON `Invalid username or password` response
indicates the request reached authentication.

For Vercel deployment, keep API traffic same-origin through `vercel.json`.
Requests to `/api/*` are rewritten to the Render backend. If
`VITE_API_BASE_URL` is present in Vercel, remove it; the frontend always uses
same-origin `/api` routing. Verify DevTools requests are under
`https://ircub.vercel.app/api/` rather than directly under Render.

If `/api/auth/csrf/` returns HTTP 200 with HTML (including Render's service
waking/loading page), the frontend reports that the endpoint did not return
Django JSON. Check proxy deployment and wait for Render to finish starting
before retrying login. Do not treat the HTML response as a CSRF token.

Use the monorepo with Vercel Root Directory unset (repository root). In this
layout, the deployed project uses the repository-root `vercel.json`, builds
`frontend`, and serves `frontend/dist`. Do not set the Vercel Root Directory
to `frontend` for this configuration: doing so can prevent Vercel from loading
the repository-root proxy configuration.

## Workflows

- Dashboard: revenue and water-billing summaries, per-currency targets/trends, labelled forecast, and operational alerts.
- Payers: paginated search, payer profiles, duplicate review, and customer-only linked account views.
- Assessments: filtered assessment register, manual issue, and validated CSV import with row-level results.
- Payments: bank, simulated mobile money/M-Pesa, and staff cash capture; printable receipt, provider-status retry, segregation-of-duties reversal approvals, and channel statement reconciliation.
- Water billing: accounts, meter readings and CSV import, monthly cycle run/review/release, and printable water statements.
- FMIS: daily posting to the mock adapter, batch status, journal lines, and payment drill-down.
- Administration: user/role permissions, revenue-to-GL setup, and monthly targets. New account passwords require at least 8 characters, including an uppercase letter, a lowercase letter, and a number. Previously loaded role choices are shown immediately and refreshed in the background.
- Audit: read-only event search and before/after details.

Customer accounts can view and pay only for linked payer profiles. Forms validate each field according to its purpose and show backend validation errors. The UI intentionally does not globally reject characters in names, passwords, or notes: client-side character filtering is not SQL-injection protection. Database safety depends on backend validation and parameterized Django ORM queries.

Exchange rates, mobile money/M-Pesa, provider status checks, and FMIS posting use the backend's mock adapters. No live Safaricom transaction, bank integration, or external payment callback is implied. Print/Save PDF uses the browser's print dialog; no PDF service or live notification provider is implied.

## Checks

```powershell
npm.cmd run test
npm.cmd run build
npm.cmd run lint
```

Customer and staff forms mirror the server-side field boundaries. Pasting is
allowed; values are validated before submission and rejected by the API if
they do not match the same rules.
