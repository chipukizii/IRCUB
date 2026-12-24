import { useEffect, useState } from 'react'
import { api } from '../api'
import type { BillingCycle, MeterReading, Page, User, WaterAccount } from '../api'
import { EmptyState, Notice, Pagination, Panel } from '../shared'
import { money } from '../format'
import { textLengthError } from '../formValidation.js'

const today = new Date().toISOString().slice(0, 10)
const currentMonth = today.slice(0, 7)

export function WaterBillingPage({ user }: { user: User }) {
  const [accounts, setAccounts] = useState<Page<WaterAccount> | null>(null)
  const [readings, setReadings] = useState<Page<MeterReading> | null>(null)
  const [cycles, setCycles] = useState<Page<BillingCycle> | null>(null)
  const [search, setSearch] = useState('')
  const [accountNo, setAccountNo] = useState('')
  const [statementPayer, setStatementPayer] = useState('')
  const [statement, setStatement] = useState<Awaited<ReturnType<typeof api.waterStatement>> | null>(null)
  const [accountForm, setAccountForm] = useState({ account_no: '', meter_no: '', payer_id: '', tariff_class: '' })
  const [readingForm, setReadingForm] = useState({ account_no: '', read_date: today, reading_value: '', reading_type: 'ACTUAL', note: '' })
  const [period, setPeriod] = useState(currentMonth)
  const [readingFile, setReadingFile] = useState<File | null>(null)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(false)

  const canCreateAccount = user.permissions.includes('billing.add_wateraccount')
  const canReadMeter = user.permissions.includes('billing.add_meterreading')
  const canRunCycle = user.permissions.includes('billing.add_billingcycle')
  const canReviewCycle = user.permissions.includes('billing.approve_waterbillingcycle')
  const canReleaseCycle = user.permissions.includes('billing.release_waterbillingcycle')

  const billTotals = new Map<string, number>()
  statement?.bills.forEach((bill) => billTotals.set(bill.currency, (billTotals.get(bill.currency) ?? 0) + Number(bill.amount_due)))

  /** Fetch accounts, meter readings, and cycle history for the selected filters. */
  async function loadAll() {
    const results = await Promise.allSettled([
      api.waterAccounts(search),
      api.meterReadings(accountNo),
      api.billingCycles(),
    ])
    if (results[0].status === 'fulfilled') setAccounts(results[0].value)
    if (results[1].status === 'fulfilled') setReadings(results[1].value)
    if (results[2].status === 'fulfilled') setCycles(results[2].value)
    const failures = results.filter((result) => result.status === 'rejected')
    if (failures.length) {
      setError(failures.map((result) => result.status === 'rejected' && result.reason instanceof Error ? result.reason.message : 'A water-billing section failed to load.').join(' '))
    }
  }

  useEffect(() => {
    let active = true
    Promise.allSettled([api.waterAccounts(), api.meterReadings(), api.billingCycles()]).then((results) => {
      if (!active) return
      if (results[0].status === 'fulfilled') setAccounts(results[0].value)
      if (results[1].status === 'fulfilled') setReadings(results[1].value)
      if (results[2].status === 'fulfilled') setCycles(results[2].value)
      const failures = results.filter((result) => result.status === 'rejected')
      if (failures.length) {
        setError(failures.map((result) => result.status === 'rejected' && result.reason instanceof Error ? result.reason.message : 'A water-billing section failed to load.').join(' '))
      }
    })
    return () => { active = false }
  }, [])

  /** Register a water account after validating its identifiers and payer link. */
  async function createAccount(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^\d+$/.test(accountForm.payer_id)) return setError('Payer ID must contain digits only.')
    if (!/^[A-Za-z0-9._/-]{2,30}$/.test(accountForm.account_no.trim())) return setError('Account number must be 2–30 letters, numbers, or . _ / - characters.')
    if (!/^[A-Za-z0-9._/-]{2,30}$/.test(accountForm.meter_no.trim())) return setError('Meter number must be 2–30 letters, numbers, or . _ / - characters.')
    setLoading(true)
    setError('')
    try {
      await api.createWaterAccount({ ...accountForm, payer_id: Number(accountForm.payer_id) })
      setMessage('Water account created.')
      setAccountForm({ account_no: '', meter_no: '', payer_id: '', tariff_class: '' })
      await loadAll()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not create water account.')
    } finally {
      setLoading(false)
    }
  }

  /** Record an actual or explicitly estimated meter reading. */
  async function createReading(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^[A-Za-z0-9._/-]{2,30}$/.test(readingForm.account_no.trim())) return setError('Enter a valid water account number.')
    if (readingForm.reading_type !== 'ESTIMATED' && (!/^\d+(?:\.\d{1,2})?$/.test(readingForm.reading_value) || Number(readingForm.reading_value) < 0)) return setError('Reading must be zero or a positive value with up to two decimal places.')
    const noteError = textLengthError(readingForm.note, 'Reading note', { optional: true })
    if (noteError) return setError(noteError)
    setLoading(true)
    setError('')
    try {
      const { reading_value, ...readingFields } = readingForm
      await api.createMeterReading({ ...readingFields, account_no: readingForm.account_no.trim(), ...(readingForm.reading_type === 'ESTIMATED' ? {} : { reading_value }) })
      setMessage('Meter reading recorded. Decreases are rejected unless the meter rollover or replacement is explicitly recorded.')
      setReadingForm({ ...readingForm, reading_value: '', note: '' })
      await loadAll()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not record meter reading.')
    } finally {
      setLoading(false)
    }
  }

  /** Run a monthly billing cycle and surface its review status and exceptions. */
  async function runCycle(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(period)) return setError('Choose a valid billing month.')
    setLoading(true)
    setError('')
    try {
      const { cycle } = await api.runBillingCycle(period)
      setMessage(`Cycle ${cycle.period} created with status ${cycle.status}. Review its summary before releasing bills.`)
      await loadAll()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not run billing cycle.')
    } finally {
      setLoading(false)
    }
  }

  /** Record the billing review note for the selected cycle. */
  async function reviewCycle(cycle: BillingCycle) {
    const note = window.prompt(`Review note for ${cycle.period} (5–20 characters), e.g. Meter check:`)
    if (!note?.trim()) return
    const noteError = textLengthError(note, 'Review note')
    if (noteError) return setError(noteError)
    try {
      await api.reviewBillingCycle(cycle.id, note.trim())
      setMessage(`Cycle ${cycle.period} reviewed.`)
      await loadAll()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not review cycle.')
    }
  }

  /** Release reviewed bills as a separate authorized operation. */
  async function releaseCycle(cycle: BillingCycle) {
    if (!window.confirm(`Release the bills from ${cycle.period}? This action is recorded and cannot be undone.`)) return
    try {
      await api.releaseBillingCycle(cycle.id)
      setMessage(`Bills for ${cycle.period} released.`)
      await loadAll()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not release cycle.')
    }
  }

  /** Upload a meter-reading CSV; validation and row errors are returned by the backend. */
  async function uploadReadings(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!readingFile) return setError('Choose a reading CSV file.')
    if (readingFile.size > 2 * 1024 * 1024) return setError('CSV file must not exceed 2 MiB.')
    setLoading(true)
    setError('')
    try {
      const result = await api.uploadMeterReadings(readingFile)
      setMessage(`Reading import: ${result.accepted} accepted, ${result.rejected} rejected from ${result.received} rows.`)
      if (result.rejected_rows.length) setError(result.rejected_rows.map((row) => `Row ${row.row}: ${row.reason}`).join(' · '))
      await loadAll()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Meter-reading upload failed.')
    } finally {
      setLoading(false)
    }
  }

  /** Open a payer's water statement and permit a print-to-PDF copy. */
  async function loadStatement(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^\d+$/.test(statementPayer)) return setError('Payer ID must contain digits only.')
    setError('')
    try {
      setStatement(await api.waterStatement(Number(statementPayer)))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load water statement.')
    }
  }

  return (
    <div className="feature-stack">
      {error && <Notice>{error}</Notice>}
      {message && <Notice kind="success">{message}</Notice>}
      <Panel title="Water accounts" description="Manage account-to-payer links and tariff classifications." actions={<form className="compact-search" onSubmit={(event) => { event.preventDefault(); void loadAll() }}><input aria-label="Search water accounts" placeholder="Search account or payer" value={search} onChange={(event) => setSearch(event.target.value)} /><button className="secondary">Search</button></form>}>
        {canCreateAccount && <form className="form-grid form-card form-vertical" onSubmit={(event) => void createAccount(event)}>
          <label>Account number<input required maxLength={30} placeholder="e.g. WTR-001" value={accountForm.account_no} onChange={(event) => setAccountForm({ ...accountForm, account_no: event.target.value })} /></label>
          <label>Meter number<input required maxLength={30} placeholder="e.g. MTR-001" value={accountForm.meter_no} onChange={(event) => setAccountForm({ ...accountForm, meter_no: event.target.value })} /></label>
          <label>Payer ID<input inputMode="numeric" placeholder="e.g. 12" required value={accountForm.payer_id} onChange={(event) => setAccountForm({ ...accountForm, payer_id: event.target.value })} /></label>
          <label>Tariff class<select required value={accountForm.tariff_class} onChange={(event) => setAccountForm({ ...accountForm, tariff_class: event.target.value })}><option value="">Choose tariff</option><option value="DOMESTIC">Domestic</option><option value="COMMERCIAL">Commercial</option><option value="INSTITUTIONAL">Institutional</option></select><small>Choose the tariff used to calculate this account's water bill.</small></label>
          <div className="form-actions"><button className="primary" disabled={loading}>Add account</button></div>
        </form>}
        {accounts?.results.length ? <div className="table-scroll"><table><thead><tr><th>Account</th><th>Meter</th><th>Payer</th><th>Tariff</th><th>Status</th></tr></thead><tbody>
          {accounts.results.map((account) => <tr key={account.account_no}><td>{account.account_no}</td><td>{account.meter_no}</td><td>{account.payer_name} · #{account.payer_id}</td><td>{account.tariff_class}</td><td><span className="badge">{account.status}</span></td></tr>)}
        </tbody></table></div> : <EmptyState>No water accounts found.</EmptyState>}
        <Pagination page={accounts} onChange={(number) => api.waterAccounts(search, number).then(setAccounts).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not load accounts.'))} />
      </Panel>

      <Panel title="Meter readings" description="Enter actual or estimated readings. Decreases require meter rollover or replacement handling.">
        {canReadMeter && <form className="form-grid form-vertical" onSubmit={(event) => void createReading(event)}>
          <label>Account number<input required maxLength={30} placeholder="e.g. WTR-001" value={readingForm.account_no} onChange={(event) => setReadingForm({ ...readingForm, account_no: event.target.value })} /></label>
          <label>Read date<input type="date" max={today} required value={readingForm.read_date} onChange={(event) => setReadingForm({ ...readingForm, read_date: event.target.value })} /><small>Choose the date the meter was read.</small></label>
          <label>Meter reading<input inputMode="decimal" maxLength={15} placeholder="e.g. 125.5" required={readingForm.reading_type !== 'ESTIMATED'} disabled={readingForm.reading_type === 'ESTIMATED'} value={readingForm.reading_value} onChange={(event) => setReadingForm({ ...readingForm, reading_value: event.target.value })} /></label>
          <label>Reading type<select value={readingForm.reading_type} onChange={(event) => setReadingForm({ ...readingForm, reading_type: event.target.value, reading_value: event.target.value === 'ESTIMATED' ? '' : readingForm.reading_value })}><option value="ACTUAL">Actual</option><option value="ESTIMATED">Estimated</option><option value="ROLLOVER">Rollover</option><option value="REPLACEMENT">Replacement</option></select><small>Choose the type printed on the meter-reading record.</small></label>
          <label>Note<input minLength={5} maxLength={20} placeholder="e.g. Meter replaced" value={readingForm.note} onChange={(event) => setReadingForm({ ...readingForm, note: event.target.value })} /><small>Optional; if entered, use 5–20 characters.</small></label>
          <div className="form-actions"><button className="primary" disabled={loading}>Record reading</button></div>
        </form>}
        {canReadMeter && <form className="upload-row" onSubmit={(event) => void uploadReadings(event)}><label>Bulk CSV<input type="file" accept=".csv,text/csv" required onChange={(event) => setReadingFile(event.target.files?.[0] ?? null)} /><small>Choose the CSV file containing meter readings.</small></label><button className="secondary" disabled={!readingFile || loading}>Upload readings</button></form>}
        <form className="compact-search reading-filter" onSubmit={(event) => { event.preventDefault(); void loadAll() }}><label>Filter by account<input placeholder="e.g. WTR-001" value={accountNo} onChange={(event) => setAccountNo(event.target.value)} /></label><button className="secondary">Filter readings</button></form>
        {readings?.results.length ? <div className="table-scroll"><table><thead><tr><th>Account</th><th>Date</th><th>Reading</th><th>Type</th><th>Note</th></tr></thead><tbody>
          {readings.results.map((reading) => <tr key={reading.id}><td>{reading.account_no}</td><td>{reading.read_date}</td><td>{reading.reading_value ?? '—'}</td><td>{reading.reading_type}</td><td>{reading.note || '—'}</td></tr>)}
        </tbody></table></div> : <EmptyState>No meter readings found.</EmptyState>}
      </Panel>

      <Panel title="Monthly billing cycles" description="Run, review, and release are separate permission-controlled steps.">
        {canRunCycle && <form className="inline-form" onSubmit={(event) => void runCycle(event)}><label>Billing month<input type="month" required value={period} onChange={(event) => setPeriod(event.target.value)} /><small>Select the month to bill.</small></label><button className="primary" disabled={loading}>Run billing cycle</button></form>}
        {cycles?.results.length ? <div className="table-scroll"><table><thead><tr><th>Period</th><th>Status</th><th>Summary</th><th>Review note</th><th>Actions</th></tr></thead><tbody>
          {cycles.results.map((cycle) => <tr key={cycle.id}><td>{cycle.period}</td><td><span className="badge">{cycle.status}</span></td><td><details><summary>View summary</summary><pre className="json-summary">{JSON.stringify(cycle.summary, null, 2)}</pre></details></td><td>{cycle.review_note || '—'}</td><td className="row-actions">
            {canReviewCycle && cycle.status === 'REVIEW' && <button className="text-button" onClick={() => void reviewCycle(cycle)}>Review</button>}
            {canReleaseCycle && ['DRAFT', 'APPROVED'].includes(cycle.status) && <button className="text-button" onClick={() => void releaseCycle(cycle)}>Release bills</button>}
          </td></tr>)}
        </tbody></table></div> : <EmptyState>No billing cycles have been run.</EmptyState>}
        <Pagination page={cycles} onChange={(number) => api.billingCycles(number).then(setCycles).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not load billing cycles.'))} />
      </Panel>

      <Panel className="print-statement-panel" title="Water customer statement" description="Print this statement or use your browser's print-to-PDF option.">
        <form className="inline-form" onSubmit={(event) => void loadStatement(event)}><label>Payer ID<input inputMode="numeric" placeholder="e.g. 12" required value={statementPayer} onChange={(event) => setStatementPayer(event.target.value)} /></label><button className="secondary">Load statement</button></form>
        {statement && <div className="statement-print">
          <div className="statement-title"><div><p className="eyebrow">CUSTOMER STATEMENT</p><h3>{statement.payer_name}</h3><span>Payer #{statement.payer_id}</span></div><button className="secondary no-print" onClick={() => window.print()}>Print / Save PDF</button></div>
          <h4 className="subheading">Water accounts</h4>
          {statement.accounts.length ? <div className="table-scroll"><table><thead><tr><th>Account</th><th>Meter</th><th>Tariff</th><th>Status</th></tr></thead><tbody>{statement.accounts.map((account) => <tr key={account.account_no}><td>{account.account_no}</td><td>{account.meter_no}</td><td>{account.tariff_class}</td><td>{account.status}</td></tr>)}</tbody></table></div> : <EmptyState>No linked accounts.</EmptyState>}
          <h4 className="subheading">Bills and payments</h4>
          <div className="data-grid"><div><span>Open bills</span><strong>{statement.bills.filter((bill) => bill.status !== 'PAID').length}</strong></div><div><span>Payments recorded</span><strong>{statement.payments.length}</strong></div>{[...billTotals.entries()].map(([currency, total]) => <div key={currency}><span>Water billed · {currency}</span><strong>{money(total, currency)}</strong></div>)}</div>
          {statement.bills.length > 0 && <div className="table-scroll"><table><thead><tr><th>Control number</th><th>Account</th><th>Period</th><th>Due</th><th>Amount</th><th>Status</th></tr></thead><tbody>{statement.bills.map((bill) => <tr key={bill.id}><td>{bill.control_number}</td><td>{bill.water_account_id ?? '—'}</td><td>{bill.billing_period ?? '—'}</td><td>{bill.due_date}</td><td>{money(bill.amount_due, bill.currency)}</td><td>{bill.status}</td></tr>)}</tbody></table></div>}
        </div>}
      </Panel>
    </div>
  )
}
