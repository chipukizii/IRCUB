import type { ReactNode } from 'react'
import type { Page } from './api'

/** Present API errors and workflow feedback with an accessible status role. */
export function Notice({
  children,
  kind = 'error',
}: {
  children: ReactNode
  kind?: 'error' | 'success' | 'info'
}) {
  return <div className={`notice notice-${kind}`} role={kind === 'error' ? 'alert' : 'status'}>{children}</div>
}

/** Give related fields and actions a consistent card boundary. */
export function Panel({
  title,
  description,
  actions,
  className,
  children,
}: {
  title: string
  description?: string
  actions?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <section className={`panel workspace-panel${className ? ` ${className}` : ''}`}>
      <div className="section-heading">
        <div><h2>{title}</h2>{description && <p className="muted">{description}</p>}</div>
        {actions}
      </div>
      {children}
    </section>
  )
}

/** Move through a bounded API result page without losing the current filters. */
export function Pagination({
  page,
  onChange,
}: {
  page: Page<unknown> | null
  onChange: (pageNumber: number) => void
}) {
  if (!page || page.total_pages < 2) return null
  return (
    <div className="pagination">
      <button className="secondary" disabled={!page.previous} onClick={() => onChange(page.previous ?? 1)}>Previous</button>
      <span>Page {page.page} of {page.total_pages} · {page.count} records</span>
      <button className="secondary" disabled={!page.next} onClick={() => onChange(page.next ?? page.page)}>Next</button>
    </div>
  )
}

/** Render an empty table state without hiding its surrounding context. */
export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="empty-state">{children}</p>
}
