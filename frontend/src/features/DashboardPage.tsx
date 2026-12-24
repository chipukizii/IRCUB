import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import type { DashboardAlert, DashboardSummary, Forecast, Page, User } from '../api'
import { EmptyState, Notice, Panel } from '../shared'
import { money } from '../format'

export function DashboardPage({ user }: { user: User }) {
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
  const [forecast, setForecast] = useState<Forecast | null>(null)
  const [alerts, setAlerts] = useState<Page<DashboardAlert> | null>(null)
  const [error, setError] = useState('')
  const [refreshedAt, setRefreshedAt] = useState<Date | null>(null)

  /** Refresh dashboard metrics, forecast, and open alerts from the API. */
  const refresh = useCallback(async () => {
    const results = await Promise.allSettled([api.dashboardSummary(), api.forecast(), api.alerts()])
    if (results[0].status === 'fulfilled') setSummary(results[0].value)
    if (results[1].status === 'fulfilled') setForecast(results[1].value)
    if (results[2].status === 'fulfilled') setAlerts(results[2].value)
    const failed = results.find((result) => result.status === 'rejected')
    setError(failed ? (failed.status === 'rejected' && failed.reason instanceof Error ? failed.reason.message : 'Some dashboard data is unavailable.') : '')
    setRefreshedAt(new Date())
  }, [])

  useEffect(() => {
    const initialRequest = window.setTimeout(() => void refresh(), 0)
    const timer = window.setInterval(() => void refresh(), 60_000)
    return () => {
      window.clearTimeout(initialRequest)
      window.clearInterval(timer)
    }
  }, [refresh])

  /** Acknowledge one alert while preserving the audit trail and refresh state. */
  async function acknowledge(alert: DashboardAlert) {
    try {
      await api.acknowledgeAlert(alert.id)
      await refresh()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not acknowledge alert.')
    }
  }

  const revenueByCurrency = new Map<string, number>()
  summary?.revenue_by_channel.forEach((item) => {
    revenueByCurrency.set(item.currency, (revenueByCurrency.get(item.currency) ?? 0) + Number(item.total))
  })

  const currencySets = [...new Set([
    ...(summary?.monthly_trend.map((item) => item.currency) ?? []),
    ...(forecast?.series.map((item) => item.currency) ?? []),
  ])]

  return (
    <div className="feature-stack">
      {error && <Notice kind="info">{error}</Notice>}
      <div className="dashboard-toolbar">
        <span>Summary period: {summary?.period ?? 'Loading…'}</span>
        <span>{refreshedAt ? `Updated ${refreshedAt.toLocaleTimeString()}` : 'Refreshing data…'}</span>
        <button className="secondary refresh-icon-button" type="button" aria-label="Refresh dashboard" title="Refresh dashboard" onClick={() => void refresh()}>
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M20 11a8.1 8.1 0 0 0-14.9-4L3 10" />
            <path d="M3 4v6h6" />
            <path d="M4 13a8.1 8.1 0 0 0 14.9 4L21 14" />
            <path d="M21 20v-6h-6" />
          </svg>
        </button>
      </div>
      <div className="metric-grid">
        {[...revenueByCurrency.entries()].map(([currency, total]) => <div className="metric-card" key={currency}><span>Collections · {currency}</span><strong>{money(total, currency)}</strong><small>By approved payments</small></div>)}
        {(summary?.water ?? []).map((item) => <div className="metric-card" key={`water-${item.currency}`}><span>Water billed · {item.currency}</span><strong>{money(item.billed, item.currency)}</strong><small>Collected {money(item.collected, item.currency)}</small></div>)}
        {summary?.water.map((item) => <div className="metric-card" key={`arrears-${item.currency}`}><span>Water arrears · {item.currency}</span><strong>{money(item.arrears, item.currency)}</strong><small>Outstanding water balances</small></div>)}
        {!summary && <div className="metric-card"><span>Collections</span><strong>—</strong><small>Dashboard data is loading</small></div>}
      </div>

      <Panel title="Collections versus targets" description="Collection comparisons are shown separately by currency.">
        {summary?.targets.length ? <div className="target-list">{summary.targets.map((target, index) => {
          const targetAmount = Number(target.target)
          const collected = Number(target.collected)
          const percent = targetAmount > 0 ? Math.min((collected / targetAmount) * 100, 100) : 0
          return <div className="target-row" key={`${target.revenue_code}-${target.currency}-${index}`}>
            <div className="target-heading"><strong>{target.revenue_name}</strong><span>{money(target.collected, target.currency)} / {money(target.target, target.currency)}</span></div>
            <div className="progress-track" role="progressbar" aria-valuenow={Math.round(percent)} aria-valuemin={0} aria-valuemax={100} aria-label={`${target.revenue_name} target progress`}><span style={{ width: `${percent}%` }} /></div>
          </div>
        })}</div> : <EmptyState>No monthly targets are available for this period.</EmptyState>}
      </Panel>

      <Panel title="Revenue trends" description="Monthly collection totals by revenue type; each chart is kept within one currency.">
        {currencySets.length ? currencySets.map((currency) => {
          const rows = summary?.monthly_trend.filter((item) => item.currency === currency) ?? []
          const monthTotals = new Map<string, number>()
          rows.forEach((row) => monthTotals.set(row.month, (monthTotals.get(row.month) ?? 0) + Number(row.total)))
          const entries = [...monthTotals.entries()]
          const max = Math.max(1, ...entries.map(([, value]) => value))
          return <div className="chart-section" key={currency}><h3>{currency}</h3>
            {entries.length ? <div className="bar-chart" role="img" aria-label={`${currency} monthly revenue chart`}>
              {entries.map(([month, value]) => <div className="bar-column" key={month} title={`${month}: ${money(value, currency)}`}><div className="bar-track"><span style={{ height: `${Math.max((value / max) * 100, 2)}%` }} /></div><small>{month.slice(0, 7)}</small><strong>{money(value, currency)}</strong></div>)}
            </div> : <EmptyState>No monthly revenue history.</EmptyState>}
          </div>
        }) : <EmptyState>No revenue trend data available.</EmptyState>}
      </Panel>

      <Panel title="Next-quarter forecast" description={forecast ? `${forecast.label} · ${forecast.history_month_count} months of history` : 'Forecast is loading.'}>
        {forecast?.insufficient_data && <Notice kind="info">Not enough historical data for a reliable forecast.</Notice>}
        {forecast?.series.map((series) => <div className="forecast-row" key={`${series.currency}-${series.method}`}>
          <strong>{series.currency} · {series.method}</strong>
          <div className="forecast-values">{series.forecast.map((item) => <div key={item.month}><span>{item.month}</span><b>{money(item.amount, series.currency)}</b></div>)}</div>
        </div>)}
        {forecast && !forecast.series.length && <EmptyState>No forecast series available.</EmptyState>}
      </Panel>

      <Panel title="Operational alerts" description="Alerts can be acknowledged by permitted supervisors; the event remains in audit history.">
        {alerts?.results.length ? <div className="alert-list">{alerts.results.map((alert) => <div className="alert-row" key={alert.id}>
          <span className={`severity severity-${alert.severity.toLowerCase()}`}>{alert.severity}</span>
          <div><strong>{alert.type.replaceAll('_', ' ')}</strong><p>{alert.message}</p><small>{new Date(alert.created_at).toLocaleString()}</small></div>
          {alert.acknowledged_at ? <span className="badge">Acknowledged</span> : user.permissions.includes('dashboard.acknowledge_dashboardalert') && <button className="secondary" onClick={() => void acknowledge(alert)}>Acknowledge</button>}
        </div>)}</div> : <EmptyState>No open alerts. Anomalies and collection trends are checked by the backend.</EmptyState>}
      </Panel>
    </div>
  )
}
