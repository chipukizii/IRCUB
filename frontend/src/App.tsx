import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { ApiError, api } from './api'
import type { User } from './api'
import { DashboardPage } from './features/DashboardPage'
import { PayersPage } from './features/PayersPage'
import { AssessmentsPage } from './features/AssessmentsPage'
import { PaymentsPage } from './features/PaymentsPage'
import { WaterBillingPage } from './features/WaterBillingPage'
import { ReconciliationPage } from './features/ReconciliationPage'
import { AdministrationPage } from './features/AdministrationPage'
import { AuditPage } from './features/AuditPage'
import './App.css'

type View =
  | 'dashboard'
  | 'payers'
  | 'assessments'
  | 'payments'
  | 'water'
  | 'reconciliation'
  | 'administration'
  | 'audit'

type NavigationItem = { id: View; label: string; permission: string }

const navigation: NavigationItem[] = [
  { id: 'dashboard', label: 'Dashboard', permission: 'payments.view_payment' },
  { id: 'payers', label: 'Payers', permission: 'payers.view_payer' },
  { id: 'assessments', label: 'Assessments', permission: 'billing.view_assessment' },
  { id: 'payments', label: 'Payments', permission: 'payments.view_payment' },
  { id: 'water', label: 'Water billing', permission: 'billing.view_wateraccount' },
  { id: 'reconciliation', label: 'Reconciliation', permission: 'reconciliation.view_fmisjournalbatch' },
  { id: 'administration', label: 'Administration', permission: 'auth.change_group' },
  { id: 'audit', label: 'Audit trail', permission: 'audit.view_auditevent' },
]

function hasPermission(user: User, permission: string): boolean {
  return user.permissions?.includes(permission) ?? false
}

function getNavigation(user: User): NavigationItem[] {
  const canViewPayers = hasPermission(user, 'payers.view_payer')
  const canViewOwnPayers = hasPermission(user, 'payers.view_own_account')
  const canManageRevenue = hasPermission(user, 'revenue.view_revenuetype')
    && ['revenue.add_revenuetype', 'revenue.change_revenuetype']
      .some((permission) => hasPermission(user, permission))
  const canManageTargets = hasPermission(user, 'revenue.view_revenuetype')
    && hasPermission(user, 'dashboard.view_revenuetarget')
    && ['dashboard.add_revenuetarget', 'dashboard.change_revenuetarget']
      .some((permission) => hasPermission(user, permission))
  const canAdminister = hasPermission(user, 'auth.change_group') || canManageRevenue || canManageTargets

  return navigation.flatMap((item) => {
    if (item.id === 'payers' && !canViewPayers && canViewOwnPayers) {
      return [{ ...item, label: 'My accounts' }]
    }
    if (
      item.id === 'payments'
      && !hasPermission(user, item.permission)
      && (
        hasPermission(user, 'payments.add_payment')
        || hasPermission(user, 'payers.make_own_payment')
      )
    ) {
      return [{ ...item, label: 'Make a payment' }]
    }
    if (item.id === 'administration' && canAdminister) return [item]
    return hasPermission(user, item.permission) ? [item] : []
  })
}

function pageTitle(view: View): string {
  return navigation.find((item) => item.id === view)?.label ?? 'IRCUB'
}

function LoginPage({ onLogin }: { onLogin: (user: User) => void }) {
  const [loginIdentifier, setLoginIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  /** Authenticate the user and create a Django session. */
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setLoading(true)
    try {
      const { user } = await api.login(loginIdentifier.trim(), password)
      setPassword('')
      onLogin(user)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Sign in failed.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="login-page">
      <form className="login-card" onSubmit={submit}>
        <div className="brand-mark">F</div>
        <p className="eyebrow">IRCUB • REVENUE SERVICES</p>
        <h1>Welcome back</h1>
        <p className="muted">Sign in to manage revenue and utility billing.</p>
        {error && <div className="alert" role="alert">{error}</div>}
        <label>Username or email<input autoComplete="username" placeholder="e.g. taylor.mwangi or taylor@example.org" required value={loginIdentifier} onChange={(event) => setLoginIdentifier(event.target.value)} /></label>
        <label>Password<input autoComplete="current-password" type="password" placeholder="Enter your password" required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
        <button className="primary full" disabled={loading}>{loading ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </main>
  )
}

function AppFrame({
  user,
  onSignOut,
  navigationOpen,
  onToggleNavigation,
  children,
}: {
  user: User
  onSignOut: () => void
  navigationOpen: boolean
  onToggleNavigation: () => void
  children: ReactNode
}) {
  const [profileOpen, setProfileOpen] = useState(false)
  const profileRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!profileOpen) return

    function handlePointerDown(event: PointerEvent) {
      if (event.target instanceof Node && !profileRef.current?.contains(event.target)) {
        setProfileOpen(false)
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') setProfileOpen(false)
    }

    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [profileOpen])

  return (
    <div className="app-shell">
      <header className="topbar">
        <button
          className={`menu-toggle ${navigationOpen ? 'is-open' : ''}`}
          type="button"
          aria-label={navigationOpen ? 'Close navigation menu' : 'Open navigation menu'}
          aria-controls="main-navigation"
          aria-expanded={navigationOpen}
          onClick={onToggleNavigation}
        >
          <span />
          <span />
          <span />
        </button>
        <a className="brand" href="#" aria-label="IRCUB home">
          <span className="brand-mark small">F</span>
          <span className="brand-title">IRCUB • REVENUE SERVICES</span>
        </a>
        <div className="user-menu" ref={profileRef}>
          <button
            className="profile-trigger"
            type="button"
            aria-label={`View profile for ${user.username}`}
            aria-controls="profile-popover"
            aria-expanded={profileOpen}
            onClick={() => setProfileOpen((open) => !open)}
          >
            <span className="avatar">{user.username.slice(0, 1).toUpperCase()}</span>
            <span className="profile-chevron" aria-hidden="true" />
          </button>
          {profileOpen && (
            <section className="profile-popover" id="profile-popover" aria-label="Account details">
              <div className="profile-heading">
                <span className="avatar">{user.username.slice(0, 1).toUpperCase()}</span>
                <div><strong>{user.username}</strong><small>{user.roles.join(', ') || 'No role assigned'}</small></div>
              </div>
              <dl className="profile-details">
                <div><dt>User ID</dt><dd>{user.id}</dd></div>
                <div><dt>Email</dt><dd>{user.email || 'Not provided'}</dd></div>
                {user.payer_ids.length > 0 && <div><dt>Linked payer IDs</dt><dd>{user.payer_ids.join(', ')}</dd></div>}
              </dl>
              <button className="profile-sign-out" type="button" onClick={onSignOut}>Sign out</button>
            </section>
          )}
        </div>
      </header>
      {children}
    </div>
  )
}

const TAB_AUTH_KEY = 'ircub_tab_authenticated'

function App() {
  const [user, setUser] = useState<User | null>(null)
  const [view, setView] = useState<View>('dashboard')
  const [navigationOpen, setNavigationOpen] = useState(false)
  const [sessionLoading, setSessionLoading] = useState(() => Boolean(sessionStorage.getItem(TAB_AUTH_KEY)))
  const [sessionError, setSessionError] = useState('')

  useEffect(() => {
    const desktopNavigation = window.matchMedia('(min-width: 901px)')
    const closeNavigationOnDesktop = () => {
      if (desktopNavigation.matches) setNavigationOpen(false)
    }

    desktopNavigation.addEventListener('change', closeNavigationOnDesktop)
    return () => desktopNavigation.removeEventListener('change', closeNavigationOnDesktop)
  }, [])

  useEffect(() => {
    if (!navigationOpen) return
    function closeNavigationOnEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') setNavigationOpen(false)
    }
    document.addEventListener('keydown', closeNavigationOnEscape)
    return () => document.removeEventListener('keydown', closeNavigationOnEscape)
  }, [navigationOpen])

  useEffect(() => {
    if (!sessionStorage.getItem(TAB_AUTH_KEY)) return
    api.currentUser()
      .then(({ user: current }) => setUser(current))
      .catch((reason: unknown) => {
        sessionStorage.removeItem(TAB_AUTH_KEY)
        if (!(reason instanceof ApiError && reason.status === 401)) {
          setSessionError(reason instanceof Error ? reason.message : 'Could not restore your session.')
        }
      })
      .finally(() => setSessionLoading(false))
  }, [])

  const visibleNavigation = useMemo(() => user ? getNavigation(user) : [], [user])

  const activeView = visibleNavigation.some((item) => item.id === view)
    ? view
    : visibleNavigation[0]?.id ?? 'dashboard'

  /** End the server-side session and discard client-side identity state. */
  async function signOut() {
    try {
      await api.logout()
    } catch (reason) {
      setSessionError(reason instanceof Error ? reason.message : 'Could not end the session cleanly.')
    } finally {
      sessionStorage.removeItem(TAB_AUTH_KEY)
      setUser(null)
      setView('dashboard')
      setNavigationOpen(false)
    }
  }

  if (sessionLoading) return <main className="loading-screen" aria-live="polite">Restoring your secure session…</main>
  if (!user) {
    return (
      <>
        {sessionError && <div className="session-error" role="alert">{sessionError}</div>}
        <LoginPage
          onLogin={(current) => {
            sessionStorage.setItem(TAB_AUTH_KEY, '1')
            setSessionError('')
            setUser(current)
          }}
        />
      </>
    )
  }

  const customerOnly = hasPermission(user, 'payers.view_own_account') && !hasPermission(user, 'payers.view_payer')
  const content = (() => {
    switch (activeView) {
      case 'dashboard':
        return <DashboardPage user={user} />
      case 'payers':
        return <PayersPage selfService={customerOnly} user={user} />
      case 'assessments':
        return <AssessmentsPage user={user} />
      case 'payments':
        return <PaymentsPage user={user} selfService={customerOnly} />
      case 'water':
        return <WaterBillingPage user={user} />
      case 'reconciliation':
        return <ReconciliationPage user={user} />
      case 'administration':
        return <AdministrationPage user={user} />
      case 'audit':
        return <AuditPage />
    }
  })()

  return (
    <AppFrame
      user={user}
      onSignOut={() => void signOut()}
      navigationOpen={navigationOpen}
      onToggleNavigation={() => setNavigationOpen((open) => !open)}
    >
      <div className={`workspace ${navigationOpen ? 'navigation-open' : ''}`}>
        {navigationOpen && <button className="mobile-nav-backdrop" type="button" aria-label="Close navigation menu" onClick={() => setNavigationOpen(false)} />}
        <aside className="sidebar" id="main-navigation" aria-label="Main navigation">
          <p className="nav-caption">WORKSPACE</p>
          {visibleNavigation.map((item) => (
            <button
              key={item.id}
              className={`nav-item ${activeView === item.id ? 'active' : ''}`}
              aria-current={activeView === item.id ? 'page' : undefined}
              onClick={() => {
                setView(item.id)
                setNavigationOpen(false)
              }}
            >
              <span className={`nav-icon icon-${item.id}`} aria-hidden="true" />
              {item.label}
            </button>
          ))}
          {customerOnly && <p className="sidebar-help">You can only view and pay linked payer accounts.</p>}
        </aside>
        <main className="main-content">
          <div className="page-heading">
            <div><p className="eyebrow">IRCUB • REVENUE SERVICES</p><h1>{pageTitle(activeView)}</h1></div>
          </div>
          {content}
          <footer>Farsight Africa <span>·</span> IRCUB Revenue Collection</footer>
        </main>
      </div>
    </AppFrame>
  )
}

export default App
