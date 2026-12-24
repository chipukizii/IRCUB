import { useEffect, useState } from 'react'
import { api } from '../api'
import type { Assessment, DailyReconciliation, Page, Payment, Receipt, Reversal, User } from '../api'
import { EmptyState, Notice, Pagination, Panel } from '../shared'
import { money, paymentChannelLabel } from '../format'
import { textLengthError } from '../formValidation.js'

const currencies = ['KES', 'USD', 'SOS'] as const
const channels = ['BANK', 'MOBILE_MONEY', 'CASH'] as const
const today = new Date().toISOString().slice(0, 10)

export function PaymentsPage({ user, selfService = false }: { user: User; selfService?: boolean }) {
  const [payments, setPayments] = useState<Page<Payment> | null>(null)
  const [linkedProfiles, setLinkedProfiles] = useState<Array<{ payer_id: number; full_name: string; assessments: Assessment[] }>>([])
  const [selectedAssessmentId, setSelectedAssessmentId] = useState('')
  const [reversals, setReversals] = useState<Reversal[]>([])
  const [receipt, setReceipt] = useState<Receipt | null>(null)
  const [rates, setRates] = useState<Record<string, string>>({})
  const [reconciliation, setReconciliation] = useState<DailyReconciliation | null>(null)
  const [filter, setFilter] = useState({ q: '', channel: '', from_date: '', to_date: '' })
  const [form, setForm] = useState({ payer_id: '', revenue_code: '', assessment_id: '', amount: '', currency: 'KES', channel: 'MOBILE_MONEY', external_ref: '' })
  const [statementFile, setStatementFile] = useState<File | null>(null)
  const [statementChannel, setStatementChannel] = useState('BANK')
  const [statementDate, setStatementDate] = useState(today)
  const [reconcileDate, setReconcileDate] = useState(today)
  const [reconcileChannel, setReconcileChannel] = useState('BANK')
  const [pageNumber, setPageNumber] = useState(1)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(false)

  const canCapture = user.permissions.includes('payments.add_payment')
    || (selfService && user.permissions.includes('payers.make_own_payment'))
  const canRequestReversal = user.permissions.includes('payments.reverse_payment')
  const canDecideReversal = user.permissions.includes('payments.approve_payment_reversal')
  const canViewReversals = user.permissions.includes('payments.view_paymentreversalrequest')
  const canUploadStatement = canCapture
  const canViewPayments = user.permissions.includes('payments.view_payment')

  /** Load payments using supported query fields and server-side pagination. */
  async function loadPayments(page = pageNumber) {
    setError('')
    setLoading(true)
    try {
      const result = await api.payments({ ...filter, page })
      setPayments(result)
      setPageNumber(page)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load payments.')
    } finally {
      setLoading(false)
    }
  }

  /** Refresh the authorized reversal queue and provider exchange-rate snapshot. */
  async function loadSupportingData() {
    const tasks = await Promise.allSettled([
      canViewReversals ? api.reversals() : Promise.resolve(null),
      user.permissions.includes('payments.view_payment') ? api.exchangeRates() : Promise.resolve(null),
    ])
    if (tasks[0].status === 'fulfilled' && tasks[0].value) setReversals(tasks[0].value.results)
    if (tasks[1].status === 'fulfilled' && tasks[1].value) setRates(tasks[1].value.rates_to_kes)
    const failed = tasks.find((task) => task.status === 'rejected')
    if (failed?.status === 'rejected') {
      setError((current) => current || (failed.reason instanceof Error ? failed.reason.message : 'Could not load payment support data.'))
    }
  }

  useEffect(() => {
    let active = true
    async function loadInitialData() {
      if (!selfService && user.permissions.includes('payments.view_payment')) {
        const results = await Promise.allSettled([
          api.payments({ page: 1 }),
          canViewReversals ? api.reversals() : Promise.resolve(null),
          api.exchangeRates(),
        ])
        if (!active) return
        if (results[0].status === 'fulfilled') setPayments(results[0].value)
        else setError(results[0].reason instanceof Error ? results[0].reason.message : 'Could not load payments.')
        if (results[1].status === 'fulfilled' && results[1].value) setReversals(results[1].value.results)
        if (results[2].status === 'fulfilled') setRates(results[2].value.rates_to_kes)
        const failed = results.find((result) => result.status === 'rejected')
        if (failed?.status === 'rejected') setError((current) => current || (failed.reason instanceof Error ? failed.reason.message : 'Could not load payment support data.'))
      }
      if (selfService) {
        try {
          const { payers } = await api.linkedPayers()
          if (!active) return
          setLinkedProfiles(payers.map(({ payer_id, full_name, assessments }) => ({ payer_id, full_name, assessments })))
          if (payers.length === 1) setForm((current) => ({ ...current, payer_id: String(payers[0].payer_id) }))
        } catch (reason) {
          if (active) setError(reason instanceof Error ? reason.message : 'Could not load linked accounts.')
        }
      }
    }
    void loadInitialData()
    return () => { active = false }
  }, [selfService, user.permissions, canViewReversals])

  /** Capture one payment line and retain its detailed receipt for printing. */
  async function capture(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^\d+$/.test(form.payer_id)) return setError('Payer ID must contain digits only.')
    if (!/^[A-Za-z0-9!@#_-]{1,80}$/.test(form.external_ref.trim())) return setError('Reference may contain up to 80 letters, numbers, !, @, #, underscore, or hyphen characters.')
    if (!/^\d+(?:\.\d{1,2})?$/.test(form.amount) || Number(form.amount) <= 0) return setError('Amount must be positive with at most two decimal places.')
    if (form.assessment_id && !/^\d+$/.test(form.assessment_id)) return setError('Assessment ID must contain digits only.')
    setLoading(true)
    setError('')
    setMessage('')
    try {
      const result = await api.capture(Number(form.payer_id), form.revenue_code.trim(), [{
        amount: form.amount,
        currency: form.currency as (typeof currencies)[number],
        channel: form.channel as (typeof channels)[number],
        external_ref: form.external_ref.trim(),
        ...(form.assessment_id ? { assessment_id: Number(form.assessment_id) } : {}),
      }])
      setReceipt(result)
      setMessage(`Receipt ${result.receipt_no}: ${result.accepted} accepted, ${result.rejected} rejected.`)
      if (!selfService && user.permissions.includes('payments.view_payment')) await loadPayments(1)
      setForm({ ...form, amount: '', external_ref: '', assessment_id: '' })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Payment capture failed.')
    } finally {
      setLoading(false)
    }
  }

  /** Request a reasoned payment reversal, leaving the original payment intact. */
  async function requestReversal(payment: Payment) {
    const reason = window.prompt(`Why should payment ${payment.external_ref} be reversed? Enter 5–20 characters, e.g. Duplicate charge:`)
    if (!reason?.trim()) return
    const reasonError = textLengthError(reason, 'Reversal reason')
    if (reasonError) return setError(reasonError)
    try {
      await api.requestReversal(payment.payment_id, reason.trim())
      setMessage('Reversal request submitted for independent review.')
      await loadSupportingData()
    } catch (reasonError) {
      setError(reasonError instanceof Error ? reasonError.message : 'Could not request reversal.')
    }
  }

  /** Approve or reject a reversal with a recorded decision note. */
  async function decideReversal(reversal: Reversal, approve: boolean) {
    const decisionNote = window.prompt(approve ? 'Approval note (5–20 characters), e.g. Verified duplicate:' : 'Rejection note (5–20 characters), e.g. Receipt confirmed:')
    if (!decisionNote?.trim()) return
    const noteError = textLengthError(decisionNote, 'Decision note')
    if (noteError) return setError(noteError)
    try {
      const result = await api.decideReversal(reversal.id, approve, decisionNote.trim())
      setMessage(`Reversal ${approve ? 'approved' : 'rejected'}.${result.fmis_status ? ` FMIS posting: ${result.fmis_status}.` : ''}${result.fmis_error ? ` ${result.fmis_error}` : ''}`)
      await loadSupportingData()
      await loadPayments(1)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not decide reversal.')
    }
  }

  /** Upload a channel statement for matching and expose its comparison totals. */
  async function uploadStatement(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!statementFile) return setError('Choose a channel statement CSV first.')
    if (statementFile.size > 2 * 1024 * 1024) return setError('Statement file must not exceed 2 MiB.')
    setLoading(true)
    setError('')
    try {
      const { statement } = await api.uploadChannelStatement(statementFile, statementChannel, statementDate)
      setMessage(`Statement uploaded: ${statement.summary.matched} matched, ${statement.summary.unmatched} unmatched, ${statement.summary.mismatched} mismatched.`)
      setStatementFile(null)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Statement upload failed.')
    } finally {
      setLoading(false)
    }
  }

  /** Compare the selected channel and date with server-validated payment data. */
  async function reconcile(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setLoading(true)
    setError('')
    try {
      setReconciliation(await api.dailyChannelReconciliation(reconcileDate, reconcileChannel))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Daily reconciliation failed.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="feature-stack">
      {error && <Notice>{error}</Notice>}
      {message && <Notice kind="success">{message}</Notice>}
      {canCapture && <Panel title="Capture payment" description="Capture bank, mobile-money, or cash receipts. Duplicate references are rejected by the backend.">
        <form className="form-grid form-vertical" onSubmit={(event) => void capture(event)}>
          {selfService ? <>
            <label>My payer account<select required value={form.payer_id} onChange={(event) => {
              setSelectedAssessmentId('')
              setForm((current) => ({ ...current, payer_id: event.target.value, revenue_code: '', assessment_id: '', amount: '' }))
            }}><option value="">Choose account</option>{linkedProfiles.map((payer) => <option key={payer.payer_id} value={payer.payer_id}>{payer.full_name}</option>)}</select></label>
            <label>Bill or assessment<select value={selectedAssessmentId} onChange={(event) => {
              const assessment = linkedProfiles.find((payer) => String(payer.payer_id) === form.payer_id)?.assessments.find((item) => String(item.id) === event.target.value)
              setSelectedAssessmentId(event.target.value)
              setForm((current) => ({ ...current, revenue_code: assessment?.revenue_code ?? current.revenue_code, assessment_id: event.target.value, amount: assessment?.outstanding_amount ?? assessment?.amount_due ?? current.amount, currency: assessment?.currency ?? current.currency }))
            }}><option value="">Choose an outstanding bill (optional)</option>{(linkedProfiles.find((payer) => String(payer.payer_id) === form.payer_id)?.assessments ?? []).filter((item) => ['OPEN', 'PART_PAID'].includes(item.status)).map((item) => <option key={item.id} value={item.id}>{item.control_number} · {money(item.outstanding_amount ?? item.amount_due, item.currency)}</option>)}</select></label>
            {(!selectedAssessmentId || !form.revenue_code) && (
              <label>Revenue code<input maxLength={30} placeholder="e.g. DEMO_WATER" required value={form.revenue_code} onChange={(event) => setForm({ ...form, revenue_code: event.target.value })} /></label>
            )}
          </> : <>
            <label>Payer ID<input inputMode="numeric" placeholder="e.g. 12" required value={form.payer_id} onChange={(event) => setForm({ ...form, payer_id: event.target.value })} /></label>
            <label>Revenue code<input maxLength={30} placeholder="e.g. DEMO_WATER" required value={form.revenue_code} onChange={(event) => setForm({ ...form, revenue_code: event.target.value })} /></label>
            <label>Assessment ID (optional)<input inputMode="numeric" placeholder="e.g. 42" value={form.assessment_id} onChange={(event) => setForm({ ...form, assessment_id: event.target.value })} /></label>
          </>}
          <label>Amount<input inputMode="decimal" maxLength={15} placeholder="e.g. 1500.00" required value={form.amount} onChange={(event) => setForm({ ...form, amount: event.target.value })} /></label>
          <label>Currency<select value={form.currency} onChange={(event) => setForm({ ...form, currency: event.target.value })}>{currencies.map((currency) => <option key={currency}>{currency}</option>)}</select></label>
          <label>Channel<select value={form.channel} onChange={(event) => setForm({ ...form, channel: event.target.value })}>{channels.filter((channel) => !selfService || channel !== 'CASH').map((channel) => <option key={channel} value={channel}>{paymentChannelLabel(channel)}</option>)}</select></label>
          <label>External reference<input maxLength={80} placeholder="e.g. RCPT-2026-0001" required value={form.external_ref} onChange={(event) => setForm({ ...form, external_ref: event.target.value })} /></label>
          <div className="form-actions"><button className="primary" disabled={loading}>Capture payment</button></div>
        </form>
        <p className="field-help">Reference must be unique. For foreign currency, the captured exchange-rate snapshot is retained with the payment.</p>
        {form.channel === 'MOBILE_MONEY' && <p className="field-help">M-Pesa is a simulated POC channel; this does not initiate a real Safaricom transaction.</p>}
        {Object.keys(rates).length > 0 && <p className="field-help">Mock rate snapshot (KES per unit): {Object.entries(rates).map(([currency, rate]) => `${currency} ${rate}`).join(' · ')}</p>}
      </Panel>}

      {receipt && <Panel className="print-receipt-panel" title="Payment receipt" actions={<button className="secondary no-print" onClick={() => window.print()}>Print receipt</button>}>
        <div className="receipt-print-content">
          <div className="receipt-details"><div><span>Receipt</span><strong>{receipt.receipt_no}</strong></div><div><span>Payer</span><strong>{receipt.payer.full_name} · {receipt.payer.tin}</strong></div><div><span>Revenue</span><strong>{receipt.revenue_type.name}</strong></div><div><span>Total accepted</span><strong>{receipt.accepted} · {money(receipt.total_amount, receipt.accepted_lines[0]?.currency)}</strong></div></div>
          {receipt.accepted_lines.map((line) => <p key={line.id} className="receipt-line">{line.external_ref} · {money(line.amount, line.currency)} · {paymentChannelLabel(line.channel)} · {new Date(line.paid_at).toLocaleString()}</p>)}
        </div>
        {receipt.reasons.map((item, index) => <Notice key={`${item.record_index}-${index}`}>{item.external_ref}: {item.reason}</Notice>)}
      </Panel>}

      {!selfService && canViewPayments && <Panel title="Payment register" description="Filter by date and channel; inspect callback status and request controlled reversals.">
        <form className="filter-grid form-vertical" onSubmit={(event) => { event.preventDefault(); void loadPayments(1) }}>
          <label>Search reference or payer<input maxLength={100} placeholder="e.g. RCPT-2026-0001 or payer name" value={filter.q} onChange={(event) => setFilter({ ...filter, q: event.target.value })} /></label>
          <label>Channel<select value={filter.channel} onChange={(event) => setFilter({ ...filter, channel: event.target.value })}><option value="">All channels</option>{channels.map((channel) => <option key={channel} value={channel}>{paymentChannelLabel(channel)}</option>)}</select></label>
          <label>From<input type="date" value={filter.from_date} onChange={(event) => setFilter({ ...filter, from_date: event.target.value })} /><small>Optional start of the search period.</small></label>
          <label>To<input type="date" value={filter.to_date} onChange={(event) => setFilter({ ...filter, to_date: event.target.value })} /><small>Optional end of the search period.</small></label>
          <button className="secondary filter-submit">Apply filters</button>
        </form>
        {payments?.results.length ? <div className="table-scroll"><table><thead><tr><th>Reference</th><th>Payer</th><th>Revenue</th><th>Amount</th><th>Channel</th><th>Provider</th><th>FMIS</th><th>Actions</th></tr></thead><tbody>
          {payments.results.map((payment) => <tr key={payment.payment_id}><td>{payment.external_ref}<small className="subtle">{new Date(payment.paid_at).toLocaleString()}</small></td><td>{payment.payer_name}</td><td>{payment.revenue_code}</td><td>{money(payment.amount, payment.currency)}</td><td>{paymentChannelLabel(payment.channel)}</td><td><span className="badge">{payment.provider_status}</span>{payment.provider_check_attempts > 0 && <small className="subtle">{payment.provider_check_attempts} checks</small>}{payment.provider_last_error && <small className="subtle">{payment.provider_last_error}</small>}</td><td>{payment.fmis_status}</td><td className="row-actions">
            {['UNVERIFIED', 'CHECK_ERROR'].includes(payment.provider_status) && payment.provider_check_attempts < 3 && user.permissions.includes('payments.approve_payment') && <button className="text-button" onClick={() => void api.checkPaymentStatus(payment.payment_id).then(() => loadPayments()).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Status check failed.'))}>Check status</button>}
            {canRequestReversal && !payment.reversed_at && <button className="text-button" onClick={() => void requestReversal(payment)}>Request reversal</button>}
          </td></tr>)}
        </tbody></table></div> : <EmptyState>{loading ? 'Loading payments…' : 'No payments match these filters.'}</EmptyState>}
        <Pagination page={payments} onChange={(number) => void loadPayments(number)} />
      </Panel>}

      {canViewReversals && <Panel title="Reversal approvals" description="Independent review required; a user cannot approve their own reversal request.">
        {reversals.length ? <div className="table-scroll"><table><thead><tr><th>Payment</th><th>Amount</th><th>Reason</th><th>Requested</th><th>Decision</th></tr></thead><tbody>
          {reversals.map((reversal) => <tr key={reversal.id}><td>{reversal.external_ref}</td><td>{money(reversal.amount, reversal.currency)}</td><td>{reversal.reason}</td><td>{new Date(reversal.created_at).toLocaleDateString()}</td><td className="row-actions">          {reversal.status === 'PENDING' && canDecideReversal ? <><button className="text-button" onClick={() => void decideReversal(reversal, true)}>Approve</button><button className="text-button" onClick={() => void decideReversal(reversal, false)}>Reject</button></> : reversal.status}</td></tr>)}
        </tbody></table></div> : <EmptyState>No reversal requests.</EmptyState>}
      </Panel>}

      {!selfService && canUploadStatement && <Panel title="Channel statement reconciliation" description="Upload a mock channel statement, then compare it against IRCUB payments.">
        <form className="form-grid form-vertical" onSubmit={(event) => void uploadStatement(event)}>
          <label>Statement CSV<input type="file" accept=".csv,text/csv" required onChange={(event) => setStatementFile(event.target.files?.[0] ?? null)} /><small>Choose a daily statement CSV from the selected channel.</small></label>
          <label>Channel<select value={statementChannel} onChange={(event) => setStatementChannel(event.target.value)}>{channels.filter((channel) => channel !== 'CASH').map((channel) => <option key={channel} value={channel}>{paymentChannelLabel(channel)}</option>)}</select></label>
          <label>Statement date<input type="date" required value={statementDate} onChange={(event) => setStatementDate(event.target.value)} /><small>Use the date printed on the provider statement.</small></label>
          <div className="form-actions"><button className="primary" disabled={loading || !statementFile}>Upload statement</button></div>
        </form>
        {canViewPayments && <form className="inline-form" onSubmit={(event) => void reconcile(event)}>
          <label>Compare date<input type="date" required value={reconcileDate} onChange={(event) => setReconcileDate(event.target.value)} /><small>Compare payments for this collection date.</small></label>
          <label>Channel<select value={reconcileChannel} onChange={(event) => setReconcileChannel(event.target.value)}>{channels.map((channel) => <option key={channel} value={channel}>{paymentChannelLabel(channel)}</option>)}</select></label>
          <button className="secondary" disabled={loading}>Run daily comparison</button>
        </form>}
        {reconciliation && <div className="reconciliation-result">
          <div className="data-grid"><div><span>Unmatched</span><strong>{reconciliation.unmatched_count}</strong></div><div><span>Amount mismatches</span><strong>{reconciliation.mismatch_count}</strong></div><div><span>Payments missing on statement</span><strong>{reconciliation.missing_from_statement.length}</strong></div></div>
          <div className="table-scroll"><table><thead><tr><th>Currency</th><th>Statement total</th><th>IRCUB total</th><th>Difference</th></tr></thead><tbody>{reconciliation.currency_totals.map((total) => <tr key={total.currency}><td>{total.currency}</td><td>{money(total.statement_total, total.currency)}</td><td>{money(total.ircub_total, total.currency)}</td><td>{money(total.difference, total.currency)}</td></tr>)}</tbody></table></div>
        </div>}
      </Panel>}
    </div>
  )
}
