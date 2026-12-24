import { useEffect, useState } from 'react'
import { api } from '../api'
import type { FmisBatch, Page, Payment, User } from '../api'
import { EmptyState, Notice, Pagination, Panel } from '../shared'
import { money, paymentChannelLabel } from '../format'

const today = new Date().toISOString().slice(0, 10)

export function ReconciliationPage({ user }: { user: User }) {
  const [batches, setBatches] = useState<Page<FmisBatch> | null>(null)
  const [selected, setSelected] = useState<FmisBatch | null>(null)
  const [payments, setPayments] = useState<Payment[]>([])
  const [date, setDate] = useState(today)
  const [filters, setFilters] = useState({ from_date: '', to_date: '', status: '' })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const canPost = user.permissions.includes('reconciliation.post_fmisjournalbatch')

  /** Load FMIS journal batches with bounded server-side filtering and paging. */
  async function load(page = 1) {
    setError('')
    setLoading(true)
    try {
      setBatches(await api.fmisBatches({ ...filters, page }))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load FMIS batches.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    let active = true
    api.fmisBatches({ page: 1 })
      .then((result) => { if (active) setBatches(result) })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : 'Could not load FMIS batches.') })
    return () => { active = false }
  }, [])

  /** Build a balanced daily journal and post it through the mock FMIS adapter. */
  async function postDaily(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return setError('Choose a valid posting date.')
    setLoading(true)
    setError('')
    setMessage('')
    try {
      const result = await api.postDailyFmis(date)
      setMessage(result.batch_id ? `Batch ${result.batch_id} ${result.status}. ${result.fmis_reference ? `FMIS reference ${result.fmis_reference}.` : result.last_error ?? ''}` : result.message ?? 'No eligible collections for that date.')
      await load(1)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'FMIS posting failed.')
      await load(1)
    } finally {
      setLoading(false)
    }
  }

  /** Open a batch and its linked payments for transaction-level inspection. */
  async function openBatch(batch: FmisBatch) {
    setError('')
    try {
      const result = await api.fmisBatch(batch.id)
      setSelected(result.batch)
      setPayments(result.payments)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load batch details.')
    }
  }

  return (
    <div className="feature-stack">
      {error && <Notice>{error}</Notice>}
      {message && <Notice kind="success">{message}</Notice>}
      {canPost && <Panel title="Post daily collections" description="Create an idempotent journal from eligible confirmed payments. The FMIS adapter is simulated for this POC.">
        <form className="inline-form" onSubmit={(event) => void postDaily(event)}><label>Collection date<input type="date" required value={date} onChange={(event) => setDate(event.target.value)} /><small>Choose the date of the confirmed collections to post.</small></label><button className="primary" disabled={loading}>Build and post journal</button></form>
      </Panel>}
      <Panel title="FMIS journal batches" description="Review posting status, balanced totals, GL lines, and linked payment transactions.">
        <form className="filter-grid form-vertical" onSubmit={(event) => { event.preventDefault(); void load(1) }}>
          <label>From date<input type="date" value={filters.from_date} onChange={(event) => setFilters({ ...filters, from_date: event.target.value })} /><small>Optional first day to include.</small></label>
          <label>To date<input type="date" value={filters.to_date} onChange={(event) => setFilters({ ...filters, to_date: event.target.value })} /><small>Optional last day to include.</small></label>
          <label>Status<select value={filters.status} onChange={(event) => setFilters({ ...filters, status: event.target.value })}><option value="">All statuses</option><option>PENDING</option><option>POSTED</option><option>FAILED</option><option>REVERSED</option></select></label>
          <button className="secondary filter-submit">Filter batches</button>
        </form>
        {batches?.results.length ? <div className="table-scroll"><table><thead><tr><th>Batch</th><th>Date</th><th>Status</th><th>Debits</th><th>Credits</th><th>Attempts</th><th>FMIS reference</th><th /></tr></thead><tbody>
          {batches.results.map((batch) => <tr key={batch.id}><td>#{batch.id}</td><td>{batch.batch_date}</td><td><span className="badge">{batch.status}</span></td><td>{money(batch.total_debits, 'KES')}</td><td>{money(batch.total_credits, 'KES')}</td><td>{batch.attempts}</td><td>{batch.fmis_reference || batch.last_error || '—'}</td><td><button className="text-button" onClick={() => void openBatch(batch)}>Details</button></td></tr>)}
        </tbody></table></div> : <EmptyState>{loading ? 'Loading journals…' : 'No FMIS batches match these filters.'}</EmptyState>}
        <Pagination page={batches} onChange={(number) => void load(number)} />
      </Panel>

      {selected && <Panel title={`Batch #${selected.id} · ${selected.batch_date}`} description={`${selected.status} · ${selected.attempts} attempt(s) · ${selected.fmis_reference || selected.last_error || 'No FMIS reference'}`} actions={<button className="secondary" onClick={() => { setSelected(null); setPayments([]) }}>Close details</button>}>
        <div className="data-grid"><div><span>Total debits · KES</span><strong>{money(selected.total_debits)}</strong></div><div><span>Total credits · KES</span><strong>{money(selected.total_credits)}</strong></div><div><span>Currency totals</span><strong>{Object.entries(selected.currency_totals).map(([currency, amount]) => `${currency} ${amount}`).join(' · ') || '—'}</strong></div></div>
        <h3 className="subheading">Journal lines</h3>
        {selected.lines?.length ? <div className="table-scroll"><table><thead><tr><th>Direction</th><th>Account / GL</th><th>Revenue</th><th>Amount</th><th>Currency</th></tr></thead><tbody>{selected.lines.map((line, index) => <tr key={index}><td><span className="badge">{line.type ?? '—'}</span></td><td>{line.gl_code ?? line.account_code ?? line.account ?? '—'}</td><td>{line.revenue_code ?? line.description ?? '—'}</td><td>{line.amount ?? '—'}</td><td>{line.currency ?? 'KES'}</td></tr>)}</tbody></table></div> : <EmptyState>No journal lines included.</EmptyState>}
        <h3 className="subheading">Linked payments ({payments.length})</h3>
        {payments.length ? <div className="table-scroll"><table><thead><tr><th>Payment</th><th>Payer</th><th>Revenue</th><th>Amount</th><th>Channel</th><th>Status</th></tr></thead><tbody>{payments.map((payment) => <tr key={payment.payment_id}><td>{payment.external_ref}</td><td>{payment.payer_name}</td><td>{payment.revenue_code}</td><td>{money(payment.amount, payment.currency)}</td><td>{paymentChannelLabel(payment.channel)}</td><td>{payment.fmis_status}</td></tr>)}</tbody></table></div> : <EmptyState>No payment rows linked.</EmptyState>}
      </Panel>}
    </div>
  )
}
