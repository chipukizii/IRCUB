import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from '../api'
import type { Assessment, DuplicateReview, LinkedPayment, Page, Payer, Payment, User, WaterStatement } from '../api'
import { EmptyState, Notice, Pagination, Panel } from '../shared'
import { money, paymentChannelLabel } from '../format'
import { nationalIdError, phoneError, textLengthError, tinError } from '../formValidation.js'

type PayerForm = {
  payer_type: 'INDIVIDUAL' | 'BUSINESS'
  full_name: string
  tin: string
  national_id: string
  phone: string
  email: string
}

const blankPayer: PayerForm = {
  payer_type: 'INDIVIDUAL',
  full_name: '',
  tin: '',
  national_id: '',
  phone: '',
  email: '',
}

function validatePayer(form: PayerForm): string {
  const fullNameError = textLengthError(form.full_name, 'Name')
  if (fullNameError) return fullNameError
  const taxIdError = tinError(form.tin)
  if (taxIdError) return taxIdError
  const idError = nationalIdError(form.national_id, true)
  if (idError) return idError
  const contactError = phoneError(form.phone, true)
  if (contactError) return contactError
  if (form.email && (form.email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim()))) return 'Enter a valid email address.'
  return ''
}

function SelfServicePayers() {
  const [profiles, setProfiles] = useState<Array<Pick<Payer, 'payer_id' | 'full_name' | 'tin'> & { assessments: Assessment[]; payments: LinkedPayment[]; water_accounts: Payer['water_accounts'] }>>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.linkedPayers()
      .then(({ payers }) => setProfiles(payers))
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not load your accounts.'))
      .finally(() => setLoading(false))
  }, [])

  if (loading) return <p className="loading-inline">Loading your linked profiles…</p>
  return (
    <div className="feature-stack">
      {error && <Notice>{error}</Notice>}
      {profiles.length === 0 && <EmptyState>No payer profiles are linked to your account. Contact an administrator.</EmptyState>}
      {profiles.map((profile) => (
        <Panel key={profile.payer_id} title={profile.full_name} description={`TIN ${profile.tin}`}>
          <div className="data-grid">
            <div><span>Water accounts</span><strong>{profile.water_accounts?.length ?? 0}</strong></div>
            <div><span>Assessments</span><strong>{profile.assessments.length}</strong></div>
            <div><span>Payments</span><strong>{profile.payments.length}</strong></div>
          </div>
          <h3 className="subheading">Bills and assessments</h3>
          {profile.assessments.length ? (
            <div className="table-scroll"><table><thead><tr><th>Reference</th><th>Due</th><th>Amount</th><th>Status</th></tr></thead>
              <tbody>{profile.assessments.map((bill) => <tr key={bill.id}><td>{bill.control_number}</td><td>{bill.due_date}</td><td>{money(bill.outstanding_amount ?? bill.amount_due, bill.currency)}</td><td><span className="badge">{bill.status}</span></td></tr>)}</tbody>
            </table></div>
          ) : <EmptyState>No bills or assessments are available.</EmptyState>}
          <h3 className="subheading">Linked water accounts</h3>
          {profile.water_accounts?.length ? (
            <div className="account-chips">{profile.water_accounts.map((account) => <span key={account.account_no}>{account.account_no} · {account.tariff_class}</span>)}</div>
          ) : <EmptyState>No water accounts linked.</EmptyState>}
          <h3 className="subheading">Recent payments</h3>
          {profile.payments.length ? (
            <div className="table-scroll"><table><thead><tr><th>Reference</th><th>Date</th><th>Amount</th><th>Channel</th><th>Status</th></tr></thead>
              <tbody>{profile.payments.map((payment) => <tr key={payment.id}><td>{payment.external_ref}</td><td>{new Date(payment.paid_at).toLocaleDateString()}</td><td>{money(payment.amount, payment.currency)}</td><td>{paymentChannelLabel(payment.channel)}</td><td>{payment.fmis_status}</td></tr>)}</tbody>
            </table></div>
          ) : <EmptyState>No payments recorded yet.</EmptyState>}
        </Panel>
      ))}
    </div>
  )
}

export function PayersPage({ selfService, user }: { selfService: boolean; user: User }) {
  const [query, setQuery] = useState('')
  const [page, setPage] = useState<Page<Payer> | null>(null)
  const [selected, setSelected] = useState<Payer | null>(null)
  const [form, setForm] = useState<PayerForm>(blankPayer)
  const [editing, setEditing] = useState(false)
  const [showForm, setShowForm] = useState(false)
  const [reviews, setReviews] = useState<DuplicateReview[]>([])
  const [reviewsLoaded, setReviewsLoaded] = useState(false)
  const [profile, setProfile] = useState<{ assessments: Assessment[]; payments: Payment[]; water: WaterStatement | null } | null>(null)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const canAdd = user.permissions.includes('payers.add_payer')
  const canChange = user.permissions.includes('payers.change_payer')

  /** Fetch a bounded payer-search page without executing user input as code. */
  async function search(searchQuery = query, pageNumber = 1) {
    setError('')
    setLoading(true)
    try {
      const result = await api.payers({ q: searchQuery.trim(), page: pageNumber })
      setPage(result)
      setSelected(null)
      setProfile(null)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Payer search failed.')
    } finally {
      setLoading(false)
    }
  }

  /** Load the selected payer's balances, payments, and water statement in parallel. */
  async function openProfile(payer: Payer) {
    setSelected(payer)
    setError('')
    setProfile(null)
    setLoading(true)
    const [assessments, payments, water] = await Promise.allSettled([
      api.assessments({ payer_id: payer.payer_id, page: 1 }),
      api.payments({ payer_id: payer.payer_id, page: 1 }),
      api.waterStatement(payer.payer_id),
    ])
    setProfile({
      assessments: assessments.status === 'fulfilled' ? assessments.value.results : [],
      payments: payments.status === 'fulfilled' ? payments.value.results : [],
      water: water.status === 'fulfilled' ? water.value : null,
    })
    const failed = [assessments, payments, water].find((item) => item.status === 'rejected')
    if (failed?.status === 'rejected') setError('Some profile sections are unavailable for your role.')
    setLoading(false)
  }

  /** Save a payer and show any duplicate records that require manual review. */
  async function savePayer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const validationError = validatePayer(form)
    if (validationError) {
      setError(validationError)
      return
    }
    setError('')
    setMessage('')
    setLoading(true)
    try {
      const result = await api.savePayer(form, editing ? selected?.payer_id : undefined)
      setSelected(result.payer)
      setShowForm(false)
      setMessage(result.duplicate_review_required ? 'Payer saved. Possible duplicates were added to the review queue.' : 'Payer saved.')
      await search(query)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not save payer.')
    } finally {
      setLoading(false)
    }
  }

  /** Load open duplicate registrations for the authorized review queue. */
  async function loadReviews() {
    setError('')
    try {
      const result = await api.duplicateReviews()
      setReviews(result.results)
      setReviewsLoaded(true)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load duplicate reviews.')
    }
  }

  /** Resolve one duplicate flag without merging or deleting either payer. */
  async function resolveReview(review: DuplicateReview, status: 'CONFIRMED' | 'NOT_DUPLICATE') {
    const note = status === 'CONFIRMED' ? 'Confirmed duplicate' : 'Not a duplicate'
    try {
      await api.resolveDuplicate(review.id, status, note)
      setReviews((current) => current.filter((item) => item.id !== review.id))
      setMessage(`Duplicate review marked ${status === 'CONFIRMED' ? 'confirmed' : 'not a duplicate'}.`)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not update duplicate review.')
    }
  }

  if (selfService) return <SelfServicePayers />

  return (
    <div className="feature-stack">
      {error && <Notice>{error}</Notice>}
      {message && <Notice kind="success">{message}</Notice>}
      <Panel
        title="Payer registry"
        description="Search first to avoid creating duplicate taxpayer records."
        actions={canAdd ? <button className="primary" onClick={() => { setForm(blankPayer); setEditing(false); setShowForm((value) => !value) }}>Add payer</button> : undefined}
      >
        <div className="toolbar">
          <form className="search-form" onSubmit={(event) => { event.preventDefault(); void search() }}>
            <label className="sr-only" htmlFor="payer-query">Search by TIN, phone, name, or account number</label>
            <input id="payer-query" value={query} maxLength={100} placeholder="Search TIN, phone, name, or water account" onChange={(event) => setQuery(event.target.value)} />
            <button className="secondary" disabled={loading}>Search</button>
          </form>
          {user.permissions.includes('payers.review_payer_duplicates') && <button className="secondary" onClick={() => void loadReviews()}>Duplicate review queue</button>}
        </div>
        {showForm && (
          <form className="form-grid form-card form-vertical" onSubmit={(event) => void savePayer(event)}>
            <label>Type<select value={form.payer_type} onChange={(event) => setForm({ ...form, payer_type: event.target.value as PayerForm['payer_type'] })}><option value="INDIVIDUAL">Individual</option><option value="BUSINESS">Business</option></select></label>
            <label>Full or business name<input placeholder="e.g. Amina Hassan" minLength={5} maxLength={20} required value={form.full_name} onChange={(event) => setForm({ ...form, full_name: event.target.value })} /></label>
            <label>TIN<input placeholder="e.g. TIN-12345" minLength={1} maxLength={10} required value={form.tin} onChange={(event) => setForm({ ...form, tin: event.target.value })} /></label>
            <label>National ID<input inputMode="numeric" placeholder="e.g. 12345678" minLength={8} maxLength={10} pattern="[0-9]{8,10}" value={form.national_id} onChange={(event) => setForm({ ...form, national_id: event.target.value })} /></label>
            <label>Phone<input inputMode="numeric" placeholder="e.g. 07123456789" minLength={10} maxLength={13} pattern="[0-9]{10,13}" value={form.phone} onChange={(event) => setForm({ ...form, phone: event.target.value })} /></label>
            <label>Email<input maxLength={254} type="email" placeholder="e.g. amina@example.org" value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} /></label>
            <div className="form-actions"><button className="primary" disabled={loading}>{editing ? 'Save changes' : 'Create payer'}</button><button type="button" className="secondary" onClick={() => setShowForm(false)}>Cancel</button></div>
          </form>
        )}
        {page?.results.length ? (
          <div className="table-scroll"><table><thead><tr><th>ID</th><th>Name</th><th>TIN</th><th>Type</th><th>Accounts</th><th /></tr></thead>
            <tbody>{page.results.map((payer) => <tr key={payer.payer_id}><td>#{payer.payer_id}</td><td>{payer.full_name}</td><td>{payer.tin}</td><td>{payer.payer_type}</td><td>{payer.water_accounts?.length ?? 0}</td><td className="table-actions"><button className="text-button" onClick={() => void openProfile(payer)}>View profile</button>{canChange && <button className="text-button" onClick={() => { setSelected(payer); setForm({ payer_type: payer.payer_type, full_name: payer.full_name, tin: payer.tin, national_id: payer.national_id ?? '', phone: (payer.phone ?? '').replace(/\D/g, ''), email: payer.email ?? '' }); setEditing(true); setShowForm(true) }}>Edit</button>}</td></tr>)}</tbody>
          </table></div>
        ) : <EmptyState>{loading ? 'Searching payers…' : 'Search by payer name, TIN, phone, or water account.'}</EmptyState>}
        <Pagination page={page} onChange={(number) => void search(query, number)} />
      </Panel>

      {reviewsLoaded && (
        <Panel title="Potential duplicates" description="Review matching identity fields; records are never merged automatically.">
          {reviews.length ? <div className="review-list">{reviews.map((review) => <div className="review-row" key={review.id}>
            <div><strong>{review.payer.full_name}</strong> ↔ <strong>{review.candidate.full_name}</strong><small>Matched: {review.matching_fields.join(', ')} · TINs {review.payer.tin} / {review.candidate.tin}</small></div>
            <div className="row-actions"><button className="secondary" onClick={() => void resolveReview(review, 'NOT_DUPLICATE')}>Not duplicate</button><button className="danger-button" onClick={() => void resolveReview(review, 'CONFIRMED')}>Confirm duplicate</button></div>
          </div>)}</div> : <EmptyState>No open duplicate reviews.</EmptyState>}
        </Panel>
      )}

      {selected && (
        <Panel title={`Payer profile · ${selected.full_name}`} description={`Payer ID #${selected.payer_id} · TIN ${selected.tin} · ${selected.phone || 'No phone on record'} · ${selected.email || 'No email on record'}`} actions={<button className="secondary" onClick={() => { setSelected(null); setProfile(null) }}>Close profile</button>}>
          {loading && <p className="loading-inline">Loading profile and balances…</p>}
          {profile && <>
            <div className="data-grid">
              <div><span>Assessments</span><strong>{profile.assessments.length}</strong></div>
              <div><span>Payments</span><strong>{profile.payments.length}</strong></div>
              <div><span>Water accounts</span><strong>{profile.water?.accounts.length ?? selected.water_accounts?.length ?? 0}</strong></div>
            </div>
            <h3 className="subheading">Assessments and bills</h3>
            {profile.assessments.length ? <div className="table-scroll"><table><thead><tr><th>Control number</th><th>Revenue</th><th>Due date</th><th>Amount</th><th>Outstanding</th><th>Status</th></tr></thead><tbody>
              {profile.assessments.map((bill) => <tr key={bill.id}><td>{bill.control_number}</td><td>{bill.revenue_name ?? bill.revenue_code}</td><td>{bill.due_date}</td><td>{money(bill.amount_due, bill.currency)}</td><td>{money(bill.outstanding_amount ?? bill.amount_due, bill.currency)}</td><td>{bill.status}</td></tr>)}
            </tbody></table></div> : <EmptyState>No assessments are available.</EmptyState>}
            <h3 className="subheading">Water accounts</h3>
            {profile.water?.accounts.length ? <div className="account-chips">{profile.water.accounts.map((account) => <span key={account.account_no}>{account.account_no} · meter {account.meter_no} · {account.tariff_class}</span>)}</div> : <EmptyState>No water accounts are linked.</EmptyState>}
            <h3 className="subheading">Recent payments</h3>
            {profile.payments.length ? <div className="table-scroll"><table><thead><tr><th>Reference</th><th>Date</th><th>Revenue</th><th>Amount</th><th>Channel</th><th>FMIS</th></tr></thead><tbody>
              {profile.payments.map((payment) => <tr key={payment.payment_id}><td>{payment.external_ref}</td><td>{new Date(payment.paid_at).toLocaleDateString()}</td><td>{payment.revenue_code}</td><td>{money(payment.amount, payment.currency)}</td><td>{paymentChannelLabel(payment.channel)}</td><td>{payment.fmis_status}</td></tr>)}
            </tbody></table></div> : <EmptyState>No payments are available.</EmptyState>}
          </>}
        </Panel>
      )}
    </div>
  )
}
