// Prefer a same-origin `/api` proxy. A configured VITE_API_BASE_URL enables
// direct cross-origin development or fallback deployments (for example Render).
const configuredApiBaseUrl =
  (import.meta.env.VITE_API_BASE_URL?.trim() || '').replace(/\/+$/, '')
const isLocalHost =
  typeof window !== 'undefined' &&
  (window.location.hostname === 'localhost' ||
    window.location.hostname === '127.0.0.1')
const configuredApiHost = (() => {
  if (!configuredApiBaseUrl || configuredApiBaseUrl.startsWith('/')) return ''
  try {
    return new URL(configuredApiBaseUrl).hostname.toLowerCase()
  } catch {
    return ''
  }
})()
const shouldIgnoreConfiguredProductionOrigin =
  !isLocalHost &&
  (!configuredApiBaseUrl ||
    configuredApiBaseUrl.startsWith('/') ||
    configuredApiHost === 'ircub.vercel.app' ||
    configuredApiHost.endsWith('.vercel.app'))
const API_BASE_URL =
  isLocalHost
    ? configuredApiBaseUrl
    : shouldIgnoreConfiguredProductionOrigin
      ? 'https://ircub-backend.onrender.com'
      : configuredApiBaseUrl

export type Page<T> = {
  results: T[]
  count: number
  page: number
  page_size: number
  total_pages: number
  next: number | null
  previous: number | null
}

export type User = {
  id: number
  username: string
  email: string
  roles: string[]
  permissions: string[]
  payer_ids: number[]
  is_active: boolean
}

export type Payer = {
  payer_id: number
  payer_type: 'INDIVIDUAL' | 'BUSINESS'
  full_name: string
  tin: string
  national_id?: string
  phone?: string
  email?: string
  water_accounts?: Array<Pick<WaterAccount, 'account_no' | 'meter_no' | 'tariff_class' | 'status'>>
}

export type RevenueType = {
  revenue_code: string
  name: string
  category: 'TAX' | 'WATER'
  gl_code: string
  rate_type: 'FLAT' | 'PER_UNIT' | 'PERCENT'
  rate: string | null
  effective_from: string | null
  effective_to: string | null
  is_active: boolean
}

export type PaymentLine = {
  amount: string
  currency: 'KES' | 'USD' | 'SOS'
  channel: 'BANK' | 'MOBILE_MONEY' | 'CASH'
  external_ref: string
  assessment_id?: number
}

export type Receipt = {
  receipt_no: string
  captured_at: string
  payer: Pick<Payer, 'payer_id' | 'full_name' | 'tin' | 'phone'>
  revenue_type: Pick<RevenueType, 'revenue_code' | 'name' | 'category'>
  total_amount: string
  accepted: number
  rejected: number
  accepted_lines: Array<{
    id: number
    amount: string
    currency: string
    channel: string
    external_ref: string
    paid_at: string
    fx_rate_to_kes?: string
    base_amount_kes?: string
  }>
  reasons: Array<{ record_index: number; external_ref: string; reason: string }>
}

export type Assessment = {
  id: number
  payer_id?: number
  payer_name?: string
  revenue_code?: string
  revenue_name?: string
  control_number: string
  amount_due: string
  current_charge: string | null
  arrears_amount: string
  penalty_amount: string
  due_date: string
  status: string
  bill_status: string
  currency: string
  billing_period: string | null
  water_account_id: number | null
  consumption_m3: string | null
  is_estimated: boolean
  anomaly_flag: boolean
  outstanding_amount?: string
}

export type WaterAccount = {
  account_no: string
  meter_no: string
  payer_id: number
  payer_name: string
  tariff_class: string
  status: string
}

export type MeterReading = {
  id: number
  account_no: string
  read_date: string
  reading_value: string | null
  reading_type: string
  note: string
  entered_by_id: number | null
}

export type BillingCycle = {
  id: number
  period: string
  status: string
  summary: Record<string, unknown>
  created_by_id: number | null
  reviewed_by_id: number | null
  released_by_id: number | null
  review_note: string
}

export type Payment = {
  payment_id: number
  payer_id: number
  payer_name: string
  revenue_code: string
  amount: string
  currency: string
  fx_rate_to_kes: string | null
  base_amount_kes: string | null
  channel: string
  external_ref: string
  paid_at: string
  fmis_status: string
  provider_status: string
  provider_check_attempts: number
  provider_last_error: string
  reversed_at: string | null
}

export type LinkedPayment = {
  id: number
  amount: string
  currency: string
  channel: string
  external_ref: string
  paid_at: string
  provider_status: string
  fmis_status: string
  reversed_at: string | null
}

export type RevenueTarget = {
  id: number
  revenue_code: string
  revenue_name: string
  target_month: string
  currency: string
  amount: string
}

export type DashboardAlert = {
  id: number
  type: string
  severity: string
  message: string
  details: Record<string, unknown>
  created_at: string
  acknowledged_by_id: number | null
  acknowledged_at: string | null
}

export type ChannelStatement = {
  id: number
  statement_date: string
  channel: string
  source_file_name: string
  summary: { received: number; matched: number; unmatched: number; mismatched: number }
  uploaded_by_id: number | null
  created_at: string
}

export type FmisBatch = {
  id: number
  batch_id?: number
  batch_date: string
  total_debits: string
  total_credits: string
  currency_totals: Record<string, string>
  lines?: Array<Record<string, string>>
  status: string
  attempts: number
  fmis_reference: string
  last_error: string
  is_reversal: boolean
  reversal_of_id: number | null
  payment_ids: number[]
}

export type Role = { id: number; name: string; permissions: string[] }
export type AdminRoles = { results: Role[]; available_permissions: string[] }
export type DuplicateReview = {
  id: number
  payer: { id: number; full_name: string; tin: string }
  candidate: { id: number; full_name: string; tin: string }
  matching_fields: string[]
  status: string
  review_note: string
  created_at: string
}

export class ApiError extends Error {
  readonly status: number
  readonly data: unknown

  /** Preserve the HTTP status and backend response for UI-specific error handling. */
  constructor(message: string, status: number, data: unknown) {
    super(message)
    this.status = status
    this.data = data
  }
}

/** Recognize capture responses that include a partial-rejection receipt. */
export function isReceipt(data: unknown): data is Receipt {
  return (
    typeof data === 'object' &&
    data !== null &&
    'receipt_no' in data &&
    typeof data.receipt_no === 'string' &&
    'accepted' in data &&
    typeof data.accepted === 'number' &&
    'reasons' in data &&
    Array.isArray(data.reasons)
  )
}

function friendlyStatusMessage(status: number): string {
  switch (status) {
    case 400:
    case 422:
      return 'Please check the information you entered and try again.'
    case 401:
      return 'Your session has expired or your sign-in details are incorrect. Please sign in again.'
    case 403:
      return 'You do not have permission to perform this action.'
    case 404:
      return 'The requested record could not be found.'
    case 409:
      return 'This action conflicts with an existing record. Please refresh and try again.'
    case 413:
      return 'The uploaded file is too large. Please choose a smaller file.'
    case 429:
      return 'You are sending requests too quickly. Please wait a moment and try again.'
    default:
      return status >= 500
        ? 'The service is temporarily unavailable. Please try again in a few moments.'
        : 'Something went wrong while processing your request. Please try again.'
  }
}

/** Obtain a current CSRF token before making any session-authenticated change. */
async function csrfToken(): Promise<string> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}/api/auth/csrf/`, {
      credentials: 'include',
      cache: 'no-store',
    })
  } catch {
    throw new ApiError(
      'Unable to reach the server right now. Please check your connection and try again.',
      0,
      {},
    )
  }
  const text = await response.text()
  const contentType = response.headers.get('content-type')?.toLowerCase() ?? ''
  if (contentType.includes('text/html') || text.trim().startsWith('<!DOCTYPE') || text.trim().startsWith('<html')) {
    throw new ApiError(
      'The server is waking up or temporarily unavailable. Please wait a moment and try again.',
      response.status,
      {},
    )
  }
  let data: { csrf_token?: string; error?: string } = {}
  try {
    data = JSON.parse(text) as { csrf_token?: string; error?: string }
  } catch {
    data = {}
  }
  if (!response.ok || !data.csrf_token) {
    throw new ApiError(
      data.error ?? friendlyStatusMessage(response.status),
      response.status,
      data,
    )
  }
  return data.csrf_token
}

function messageFrom(data: unknown, status: number): string {
  if (typeof data === 'object' && data !== null) {
    const body = data as Record<string, unknown>
    if (typeof body.error === 'string' && body.error.trim()) return body.error
    if (typeof body.detail === 'string' && body.detail.trim()) return body.detail
    if (typeof body.message === 'string' && body.message.trim()) return body.message
    if (typeof body.last_error === 'string' && body.last_error.trim()) return body.last_error
    if (Array.isArray(body.reasons) && body.reasons.length > 0) {
      const reasonMessages = body.reasons
        .map((item) => {
          if (typeof item === 'object' && item !== null && 'reason' in item) {
            return String((item as { reason?: unknown }).reason ?? '')
          }
          return String(item)
        })
        .filter(Boolean)
      if (reasonMessages.length > 0) return reasonMessages.join(' ')
    }
    if (Array.isArray(body.errors) && body.errors.length > 0) {
      return body.errors.map(String).join(' ')
    }
    if (typeof body.errors === 'object' && body.errors !== null) {
      const entries = Object.entries(body.errors)
        .map(([field, message]) => `${field}: ${Array.isArray(message) ? message.join(', ') : String(message)}`)
        .filter(Boolean)
      if (entries.length > 0) return entries.join(' ')
    }
  }
  return friendlyStatusMessage(status)
}

/** Send credentialed API requests and expose backend failures as readable errors. */
async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  headers.set('Accept', 'application/json')
  if (typeof options.body === 'string') headers.set('Content-Type', 'application/json')
  if (options.method && options.method !== 'GET') headers.set('X-CSRFToken', await csrfToken())

  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      credentials: 'include',
    })
  } catch {
    throw new ApiError(
      'Unable to reach the server right now. Please check your connection and try again.',
      0,
      {},
    )
  }
  const text = await response.text()
  let data: unknown = {}
  try {
    data = JSON.parse(text) as unknown
  } catch {
    data = {}
  }
  if (!response.ok) {
    const contentType = response.headers.get('content-type')?.toLowerCase() ?? ''
    const isHtml =
      contentType.includes('text/html') ||
      text.trim().startsWith('<!DOCTYPE') ||
      text.trim().startsWith('<html')
    const hasJsonBody =
      typeof data === 'object' &&
      data !== null &&
      !Array.isArray(data) &&
      Object.keys(data).length > 0
    const plainResponse =
      !isHtml && response.status < 500 && response.status !== 403
        ? text.replace(/\s+/g, ' ').trim().slice(0, 220)
        : ''
    const message = hasJsonBody
      ? messageFrom(data, response.status)
      : plainResponse || friendlyStatusMessage(response.status)
    throw new ApiError(message, response.status, data)
  }
  return data as T
}

function query(values: Record<string, string | number | boolean | undefined>): string {
  const params = new URLSearchParams()
  Object.entries(values).forEach(([key, value]) => {
    if (value !== undefined && value !== '') params.set(key, String(value))
  })
  const result = params.toString()
  return result ? `?${result}` : ''
}

function jsonBody(value: unknown): string {
  return JSON.stringify(value)
}

function uploadBody(file: File, fields: Record<string, string> = {}): FormData {
  const form = new FormData()
  form.append('file', file)
  Object.entries(fields).forEach(([key, value]) => form.append(key, value))
  return form
}

export const api = {
  /** Authenticate the user and create a Django session. */
  login: (username: string, password: string) =>
    request<{ user: User }>('/api/auth/login/', { method: 'POST', body: jsonBody({ username, password }) }),
  /** Restore the current user from an existing browser session. */
  currentUser: () => request<{ user: User }>('/api/auth/me/'),
  /** End the current Django session. */
  logout: () => request<{ message: string }>('/api/auth/logout/', { method: 'POST', body: '{}' }),

  /** Search the paginated payer directory. */
  payers: (filters: { q?: string; page?: number } = {}) =>
    request<Page<Payer>>(`/api/payers/search/${query({ q: filters.q, page: filters.page, page_size: 25 })}`),
  /** Load payer profiles linked to a self-service account. */
  linkedPayers: () => request<{
    payers: Array<
      Pick<Payer, 'payer_id' | 'full_name' | 'tin'> & {
        assessments: Assessment[]
        payments: LinkedPayment[]
        water_accounts: WaterAccount[]
      }
    >
  }>('/api/payers/me/'),
  /** Create or update an individual or business payer. */
  savePayer: (payload: Partial<Payer> & { payer_type: string; full_name: string; tin: string }, payerId?: number) =>
    request<{ payer: Payer; duplicate_review_required: boolean; duplicate_reviews: DuplicateReview[] }>(
      payerId ? `/api/payers/${payerId}/` : '/api/payers/',
      { method: payerId ? 'PATCH' : 'POST', body: jsonBody(payload) },
    ),
  /** Load and resolve likely payer duplicate reviews. */
  duplicateReviews: (status = 'OPEN') =>
    request<Page<DuplicateReview>>(`/api/payers/duplicates/${query({ status, page_size: 100 })}`),
  resolveDuplicate: (id: number, status: 'CONFIRMED' | 'NOT_DUPLICATE', review_note: string) =>
    request<{ review: DuplicateReview }>(`/api/payers/duplicates/${id}/`, {
      method: 'PATCH',
      body: jsonBody({ status, review_note }),
    }),

  /** Load active revenue types for operational forms or all types for configuration. */
  revenueTypes: (includeInactive = false) =>
    request<Page<RevenueType>>(`/api/revenue-types/${query({ page: 1, page_size: 100, include_inactive: includeInactive || undefined })}`),
  saveRevenueType: (payload: Partial<RevenueType> & Pick<RevenueType, 'revenue_code' | 'name' | 'category' | 'gl_code'>, originalCode?: string) =>
    request<{ revenue_type: RevenueType }>(
      originalCode ? `/api/revenue-types/${encodeURIComponent(originalCode)}/` : '/api/revenue-types/',
      { method: originalCode ? 'PATCH' : 'POST', body: jsonBody(payload) },
    ),

  /** List and create assessments, including validated CSV uploads. */
  assessments: (filters: Record<string, string | number | undefined> = {}) =>
    request<Page<Assessment>>(`/api/assessments/${query({ ...filters, page_size: 25 })}`),
  createAssessment: (payload: Record<string, unknown>) =>
    request<{ assessment: Assessment }>('/api/assessments/create/', { method: 'POST', body: jsonBody(payload) }),
  uploadAssessments: (file: File) =>
    request<UploadResult>('/api/assessments/bulk/', { method: 'POST', body: uploadBody(file) }),

  /** Capture payment lines and receive a receipt or detailed rejection result. */
  capture: (payerId: number, revenueCode: string, lines: PaymentLine[]) =>
    request<Receipt>('/api/payments/capture/', {
      method: 'POST',
      body: jsonBody({ payer_id: payerId, revenue_code: revenueCode, lines }),
    }),
  payments: (filters: Record<string, string | number | undefined> = {}) =>
    request<Page<Payment>>(`/api/payments/${query({ ...filters, page_size: 25 })}`),
  checkPaymentStatus: (id: number) =>
    request<{ payment: Payment; new_attempts: Array<{ attempt_number: number; status: string; error_message: string }> }>(
      `/api/payments/${id}/check-status/`,
      { method: 'POST', body: '{}' },
    ),
  requestReversal: (paymentId: number, reason: string) =>
    request<{ id: number; status: string }>(`/api/payments/${paymentId}/reversal-requests/`, {
      method: 'POST',
      body: jsonBody({ reason }),
    }),
  reversals: (status = '') =>
    request<Page<Reversal>>(`/api/payments/reversals/${query({ status, page_size: 100 })}`),
  decideReversal: (id: number, approve: boolean, decision_note: string) =>
    request<ReversalDecision>(`/api/payments/reversals/${id}/decision/`, {
      method: 'POST',
      body: jsonBody({ approve, decision_note }),
    }),
  exchangeRates: () => request<{ base_currency: string; rates_to_kes: Record<string, string>; warning: string }>('/api/payments/exchange-rates/'),
  channelStatements: () => request<Page<ChannelStatement>>(`/api/payments/statements/${query({ page_size: 100 })}`),
  uploadChannelStatement: (file: File, channel: string, statement_date: string) =>
    request<{ statement: ChannelStatement }>('/api/payments/statements/upload/', {
      method: 'POST',
      body: uploadBody(file, { channel, statement_date }),
    }),
  channelStatementDetail: (id: number) => request<StatementDetail>(`/api/payments/statements/${id}/`),
  dailyChannelReconciliation: (date: string, channel: string) =>
    request<DailyReconciliation>(`/api/payments/reconciliation/daily/${query({ date, channel })}`),

  /** Manage water accounts, readings, cycles, and statements. */
  waterAccounts: (q = '', page = 1) =>
    request<Page<WaterAccount>>(`/api/water/accounts/${query({ q, page, page_size: 25 })}`),
  createWaterAccount: (payload: Record<string, unknown>) =>
    request<{ account: WaterAccount }>('/api/water/accounts/create/', { method: 'POST', body: jsonBody(payload) }),
  meterReadings: (accountNo = '', page = 1) =>
    request<Page<MeterReading>>(`/api/water/readings/${query({ account_no: accountNo, page, page_size: 25 })}`),
  createMeterReading: (payload: Record<string, unknown>) =>
    request<{ reading: MeterReading }>('/api/water/readings/create/', { method: 'POST', body: jsonBody(payload) }),
  uploadMeterReadings: (file: File) =>
    request<UploadResult>('/api/water/readings/bulk/', { method: 'POST', body: uploadBody(file) }),
  billingCycles: (page = 1) =>
    request<Page<BillingCycle>>(`/api/water/cycles/${query({ page, page_size: 25 })}`),
  runBillingCycle: (period: string) =>
    request<{ cycle: BillingCycle }>('/api/water/cycles/run/', { method: 'POST', body: jsonBody({ period }) }),
  reviewBillingCycle: (id: number, note: string) =>
    request<{ cycle: BillingCycle }>(`/api/water/cycles/${id}/review/`, { method: 'POST', body: jsonBody({ note }) }),
  releaseBillingCycle: (id: number) =>
    request<{ cycle: BillingCycle }>(`/api/water/cycles/${id}/release/`, { method: 'POST', body: '{}' }),
  waterStatement: (payerId: number) => request<WaterStatement>(`/api/water/statements/${payerId}/`),

  /** Read and post FMIS batches with transaction drill-down. */
  fmisBatches: (filters: Record<string, string | number | undefined> = {}) =>
    request<Page<FmisBatch>>(`/api/fmis/batches/${query({ ...filters, page_size: 25 })}`),
  fmisBatch: (id: number) => request<{ batch: FmisBatch; payments: Payment[] }>(`/api/fmis/batches/${id}/`),
  postDailyFmis: (date: string) =>
    request<{ batch_id?: number; status?: string; fmis_reference?: string; attempts?: number; last_error?: string; message?: string }>(
      '/api/fmis/post-daily/',
      { method: 'POST', body: jsonBody({ date }) },
    ),

  /** Load dashboard metrics, forecast, alerts, and monthly targets. */
  dashboardSummary: () => request<DashboardSummary>('/api/dashboard/summary/'),
  revenueSummary: () => request<{ summary: Array<Record<string, string | number>> }>('/api/reports/revenue-summary/'),
  forecast: () => request<Forecast>('/api/dashboard/forecast/'),
  alerts: () => request<Page<DashboardAlert>>(`/api/dashboard/alerts/${query({ acknowledged: 'false', page_size: 50 })}`),
  acknowledgeAlert: (id: number) =>
    request<{ alert: DashboardAlert }>(`/api/dashboard/alerts/${id}/acknowledge/`, { method: 'POST', body: '{}' }),
  revenueTargets: (month = '') =>
    request<Page<RevenueTarget>>(`/api/dashboard/targets/${query({ target_month: month, page_size: 100 })}`),
  saveRevenueTarget: (payload: Record<string, unknown>, id?: number) =>
    request<{ target: RevenueTarget }>(id ? `/api/dashboard/targets/${id}/` : '/api/dashboard/targets/', {
      method: id ? 'PATCH' : 'POST',
      body: jsonBody(payload),
    }),

  /** Load tamper-evident audit history for an entity or date-independent page. */
  auditEvents: (filters: { entity_type?: string; entity_id?: string; page?: number } = {}) =>
    request<Page<AuditEvent>>(`/api/audit/${query({ ...filters, page_size: 25 })}`),

  /** Configure roles and administer user accounts. */
  roles: () => request<AdminRoles>('/api/admin/roles/'),
  saveRole: (name: string, permissions: string[]) =>
    request<{ id: number; name: string; permissions: string[] }>('/api/admin/roles/', {
      method: 'POST',
      body: jsonBody({ name, permissions }),
    }),
  users: (page = 1) => request<Page<User>>(`/api/admin/users/${query({ page, page_size: 25 })}`),
  createUser: (payload: { username: string; password: string; email: string; roles: string[]; payer_ids: number[] }) =>
    request<{ user: User }>('/api/admin/users/', { method: 'POST', body: jsonBody(payload) }),
  updateUser: (id: number, payload: { is_active?: boolean; roles?: string[]; payer_ids?: number[] }) =>
    request<{ user: User }>(`/api/admin/users/${id}/`, { method: 'PATCH', body: jsonBody(payload) }),
}

export type UploadResult = {
  received: number
  accepted: number
  rejected: number
  accepted_rows: Array<{ row: number; assessment_id?: number; reading_id?: number }>
  rejected_rows: Array<{ row: number; reason: string; payer_tin?: string; account_no?: string }>
}

export type Reversal = {
  id: number
  payment_id: number
  external_ref: string
  amount: string
  currency: string
  status: string
  reason: string
  decision_note: string
  requested_by_id: number
  approved_by_id: number | null
  created_at: string
  decided_at: string | null
}

export type ReversalDecision = {
  reversal_id: number
  status: string
  payment_id: number
  fmis_batch_id: number | null
  fmis_status: string | null
  fmis_reference: string
  fmis_error: string
}

export type StatementDetail = {
  statement: ChannelStatement
  entries: Array<{
    id: number
    external_ref: string
    amount: string
    currency: string
    paid_at: string | null
    match_status: string
    matched_payment_id: number | null
    reason: string
  }>
}

export type DailyReconciliation = {
  statement: ChannelStatement
  currency_totals: Array<{ currency: string; statement_total: string; ircub_total: string; difference: string }>
  missing_from_statement: Array<{ payment_id: number; external_ref: string; amount: string; currency: string }>
  unmatched_count: number
  mismatch_count: number
}

export type WaterStatement = {
  payer_id: number
  payer_name: string
  accounts: WaterAccount[]
  bills: Assessment[]
  payments: Payment[]
}

export type DashboardSummary = {
  period: string
  revenue_by_channel: Array<{
    revenue_code: string
    revenue_name: string
    category: string
    channel: string
    currency: string
    total: string
    payment_count: number
  }>
  monthly_trend: Array<{
    month: string
    revenue_code: string
    revenue_name: string
    channel: string
    currency: string
    total: string
  }>
  targets: Array<{ revenue_code: string; revenue_name: string; currency: string; target: string; collected: string }>
  water: Array<{ currency: string; billed: string; collected: string; arrears: string }>
}

export type Forecast = {
  model: string
  label: string
  history_month_count: number
  forecast_month_count: number
  series: Array<{
    currency: string
    method: string
    history: Array<{ month: string; amount: string }>
    forecast: Array<{ month: string; amount: string }>
  }>
  insufficient_data: boolean
}

export type AuditEvent = {
  id: number
  actor_id: number | null
  actor_username: string | null
  action: string
  entity_type: string
  entity_id: string
  before: Record<string, unknown>
  after: Record<string, unknown>
  metadata: Record<string, unknown>
  created_at: string
}
