import { useState } from 'react'
import { api } from '../api'
import type { AuditEvent, Page } from '../api'
import { EmptyState, Notice, Pagination, Panel } from '../shared'

export function AuditPage() {
  const [filters, setFilters] = useState({ entity_type: '', entity_id: '' })
  const [events, setEvents] = useState<Page<AuditEvent> | null>(null)
  const [expanded, setExpanded] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  /** Search the append-only audit log using server-side entity filters. */
  async function load(page = 1) {
    setError('')
    setLoading(true)
    try {
      setEvents(await api.auditEvents({ ...filters, page }))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load audit events.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="feature-stack">
      {error && <Notice>{error}</Notice>}
      <Panel title="Audit trail" description="Read-only history of security-sensitive changes, approvals, and payment events.">
        <form className="filter-grid" onSubmit={(event) => { event.preventDefault(); void load(1) }}>
          <label>Entity type<input maxLength={60} placeholder="e.g. payments.payment" value={filters.entity_type} onChange={(event) => setFilters({ ...filters, entity_type: event.target.value })} /></label>
          <label>Entity ID<input maxLength={80} placeholder="e.g. 42" value={filters.entity_id} onChange={(event) => setFilters({ ...filters, entity_id: event.target.value })} /></label>
          <button className="secondary filter-submit">Search events</button>
        </form>
        {events?.results.length ? <div className="table-scroll"><table><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead><tbody>
          {events.results.map((event) => <tr key={event.id}><td>{new Date(event.created_at).toLocaleString()}</td><td>{event.actor_username ?? `User #${event.actor_id ?? 'system'}`}</td><td><span className="badge">{event.action}</span></td><td>{event.entity_type} · {event.entity_id}</td><td><button className="text-button" onClick={() => setExpanded(expanded === event.id ? null : event.id)}>{expanded === event.id ? 'Hide' : 'View'}</button>{expanded === event.id && <pre className="json-summary">{JSON.stringify({ before: event.before, after: event.after, metadata: event.metadata }, null, 2)}</pre>}</td></tr>)}
        </tbody></table></div> : <EmptyState>{loading ? 'Loading audit events…' : 'Search to view audit events.'}</EmptyState>}
        <Pagination page={events} onChange={(number) => void load(number)} />
      </Panel>
    </div>
  )
}
