import { useEffect, useState } from 'react'
import { api } from '../api'
import type { Assessment, Page, RevenueType, User, UploadResult } from '../api'
import { EmptyState, Notice, Pagination, Panel } from '../shared'
import { money } from '../format'

type Filters = { payer_id: string; revenue_code: string; status: string; due_after: string; due_before: string }

const initialFilters: Filters = { payer_id: '', revenue_code: '', status: '', due_after: '', due_before: '' }

export function AssessmentsPage({ user }: { user: User }) {
  const [page, setPage] = useState<Page<Assessment> | null>(null)
  const [revenues, setRevenues] = useState<RevenueType[]>([])
  const [filters, setFilters] = useState<Filters>(initialFilters)
  const [pageNumber, setPageNumber] = useState(1)
  const [showCreate, setShowCreate] = useState(false)
  const [form, setForm] = useState({ payer_id: '', revenue_code: '', amount_due: '', due_date: '', penalty_amount: '0', currency: 'KES', control_number: '' })
  const [file, setFile] = useState<File | null>(null)
  const [previewRows, setPreviewRows] = useState<string[][]>([])
  const [uploadResult, setUploadResult] = useState<UploadResult | null>(null)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const canCreate = user.permissions.includes('billing.add_assessment')

  /** Load assessments with backend-bounded filters and pagination. */
  async function load(nextPage = pageNumber) {
    setError('')
    setLoading(true)
    try {
      const result = await api.assessments({ ...filters, page: nextPage })
      setPage(result)
      setPageNumber(nextPage)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load assessments.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    let active = true
    Promise.allSettled([api.revenueTypes(), api.assessments({ page: 1 })]).then((results) => {
      if (!active) return
      if (results[0].status === 'fulfilled') setRevenues(results[0].value.results)
      else setError(results[0].reason instanceof Error ? results[0].reason.message : 'Could not load revenue types.')
      if (results[1].status === 'fulfilled') setPage(results[1].value)
      else setError(results[1].reason instanceof Error ? results[1].reason.message : 'Could not load assessments.')
    })
    return () => { active = false }
  }, [])

  /** Validate and create a manual assessment using the server's field rules. */
  async function createAssessment(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^\d+$/.test(form.payer_id)) return setError('Payer ID must contain digits only.')
    if (!/^\d+(?:\.\d{1,2})?$/.test(form.amount_due) || Number(form.amount_due) <= 0) return setError('Amount must be positive with at most two decimal places.')
    if (!/^\d+(?:\.\d{1,2})?$/.test(form.penalty_amount) || Number(form.penalty_amount) < 0) return setError('Penalty must be zero or a positive amount.')
    setLoading(true)
    setError('')
    try {
      await api.createAssessment({ ...form, payer_id: Number(form.payer_id) })
      setMessage('Assessment created and recorded in the audit trail.')
      setShowCreate(false)
      setForm({ payer_id: '', revenue_code: '', amount_due: '', due_date: '', penalty_amount: '0', currency: 'KES', control_number: '' })
      await load(1)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not create assessment.')
    } finally {
      setLoading(false)
    }
  }

  /** Parse CSV locally for a useful preview before the backend validates every row. */
  async function chooseFile(nextFile: File | null) {
    setFile(nextFile)
    setUploadResult(null)
    setError('')
    if (!nextFile) {
      setPreviewRows([])
      return
    }
    if (nextFile.size > 2 * 1024 * 1024) {
      setError('CSV file must not exceed 2 MiB.')
      setPreviewRows([])
      return
    }
    let rows: string[][]
    try {
      const text = await nextFile.text()
      rows = text.split(/\r?\n/).filter(Boolean).slice(0, 6).map((row) => row.split(',').map((cell) => cell.trim()))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not read the selected CSV.')
      setPreviewRows([])
      return
    }
    const required = ['payer_tin', 'revenue_code', 'amount_due', 'due_date']
    if (!required.every((header) => rows[0]?.includes(header))) {
      setError(`CSV needs these headers: ${required.join(', ')}.`)
      setPreviewRows(rows)
      return
    }
    setPreviewRows(rows)
  }

  /** Upload a locally previewed CSV and display the backend's row-level report. */
  async function uploadCsv(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!file || error) return
    setLoading(true)
    setError('')
    try {
      const result = await api.uploadAssessments(file)
      setUploadResult(result)
      setMessage(`Upload checked ${result.received} rows: ${result.accepted} accepted, ${result.rejected} rejected.`)
      await load(1)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Assessment upload failed.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="feature-stack">
      {error && <Notice>{error}</Notice>}
      {message && <Notice kind="success">{message}</Notice>}
      <Panel title="Assessment register" description="Filter by payer, revenue type, status, and due-date range." actions={canCreate ? <button className="primary" onClick={() => setShowCreate((value) => !value)}>Create assessment</button> : undefined}>
        <form className="filter-grid assessment-filter-form" onSubmit={(event) => { event.preventDefault(); void load(1) }}>
          <label>Payer ID<input inputMode="numeric" placeholder="e.g. 12" value={filters.payer_id} onChange={(event) => setFilters({ ...filters, payer_id: event.target.value })} /></label>
          <label>Revenue type<select value={filters.revenue_code} onChange={(event) => setFilters({ ...filters, revenue_code: event.target.value })}><option value="">All</option>{revenues.map((revenue) => <option key={revenue.revenue_code} value={revenue.revenue_code}>{revenue.name}</option>)}</select></label>
          <label>Status<select value={filters.status} onChange={(event) => setFilters({ ...filters, status: event.target.value })}><option value="">All statuses</option><option>OPEN</option><option>PART_PAID</option><option>PAID</option><option>ROLLED_OVER</option></select></label>
          <label>Due after<input type="date" value={filters.due_after} onChange={(event) => setFilters({ ...filters, due_after: event.target.value })} /><small>Show assessments due on or after this date.</small></label>
          <label>Due before<input type="date" value={filters.due_before} onChange={(event) => setFilters({ ...filters, due_before: event.target.value })} /><small>Show assessments due on or before this date.</small></label>
          <button className="secondary filter-submit">Apply filters</button>
        </form>
        {showCreate && canCreate && <form className="form-grid form-card assessment-entry-form" onSubmit={(event) => void createAssessment(event)}>
          <label>Payer ID<input inputMode="numeric" placeholder="e.g. 12" required value={form.payer_id} onChange={(event) => setForm({ ...form, payer_id: event.target.value })} /></label>
          <label>Revenue type<select required value={form.revenue_code} onChange={(event) => setForm({ ...form, revenue_code: event.target.value })}><option value="">Choose revenue</option>{revenues.map((item) => <option key={item.revenue_code} value={item.revenue_code}>{item.name}</option>)}</select></label>
          <label>Amount due<input inputMode="decimal" maxLength={15} placeholder="e.g. 5000.00" required value={form.amount_due} onChange={(event) => setForm({ ...form, amount_due: event.target.value })} /></label>
          <label>Penalty<input inputMode="decimal" maxLength={15} placeholder="e.g. 0.00" value={form.penalty_amount} onChange={(event) => setForm({ ...form, penalty_amount: event.target.value })} /></label>
          <label>Due date<input type="date" required value={form.due_date} onChange={(event) => setForm({ ...form, due_date: event.target.value })} /><small>Select the payment due date.</small></label>
          <label>Currency<select value={form.currency} onChange={(event) => setForm({ ...form, currency: event.target.value })}><option>KES</option><option>USD</option><option>SOS</option></select></label>
          <label>Control number (optional)<input maxLength={40} placeholder="e.g. CTRL-2026-001" value={form.control_number} onChange={(event) => setForm({ ...form, control_number: event.target.value })} /></label>
          <div className="form-actions"><button className="primary" disabled={loading}>Save assessment</button><button type="button" className="secondary" onClick={() => setShowCreate(false)}>Cancel</button></div>
        </form>}
        {page?.results.length ? <div className="table-scroll"><table><thead><tr><th>Control number</th><th>Payer</th><th>Revenue</th><th>Due</th><th>Amount</th><th>Penalty</th><th>Outstanding</th><th>Status</th></tr></thead><tbody>
          {page.results.map((item) => <tr key={item.id}><td>{item.control_number}</td><td>{item.payer_name ?? item.payer_id}</td><td>{item.revenue_name ?? item.revenue_code}</td><td>{item.due_date}</td><td>{money(item.amount_due, item.currency)}</td><td>{money(item.penalty_amount, item.currency)}</td><td>{money(item.outstanding_amount ?? item.amount_due, item.currency)}</td><td><span className="badge">{item.status}</span>{item.bill_status !== 'RELEASED' && <small className="subtle">{item.bill_status}</small>}</td></tr>)}
        </tbody></table></div> : <EmptyState>{loading ? 'Loading assessments…' : 'No assessments match these filters.'}</EmptyState>}
        <Pagination page={page} onChange={(number) => void load(number)} />
      </Panel>

      {canCreate && <Panel title="Bulk assessment import" description="Preview the CSV headers, upload, then review accepted and rejected rows.">
        <form className="upload-row" onSubmit={(event) => void uploadCsv(event)}>
          <label>Assessment CSV<input type="file" accept=".csv,text/csv" onChange={(event) => void chooseFile(event.target.files?.[0] ?? null)} /><small>Choose the CSV file containing the assessments to import.</small></label>
          <button className="primary" disabled={!file || loading || Boolean(error)}>Validate and import</button>
        </form>
        {previewRows.length > 0 && <div className="csv-preview"><strong>Preview</strong><small>First {previewRows.length - 1} data rows shown. Server validation is authoritative.</small><div className="table-scroll"><table><tbody>{previewRows.map((row, index) => <tr key={index}>{row.map((cell, cellIndex) => index === 0 ? <th key={cellIndex}>{cell}</th> : <td key={cellIndex}>{cell}</td>)}</tr>)}</tbody></table></div></div>}
        {uploadResult && <div className="upload-summary"><strong>{uploadResult.received} total · {uploadResult.accepted} accepted · {uploadResult.rejected} rejected</strong>{uploadResult.rejected_rows?.map((row, index) => <p key={`${row.row}-${index}`}>Row {row.row}: {row.reason}</p>)}</div>}
      </Panel>}
    </div>
  )
}
