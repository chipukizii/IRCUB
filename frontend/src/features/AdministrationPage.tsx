import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import type { AdminRoles, Page, RevenueTarget, RevenueType, Role, User } from '../api'
import { EmptyState, Notice, Pagination, Panel } from '../shared'
import { money } from '../format'
import { textLengthError } from '../formValidation.js'

type UserForm = { username: string; email: string; password: string; confirmPassword: string; roles: string[]; payer_ids: string }
type RevenueForm = Pick<RevenueType, 'revenue_code' | 'name' | 'gl_code' | 'category' | 'rate_type'> & {
  rate: string
  effective_from: string
  effective_to: string
  is_active: boolean
}

const emptyUser: UserForm = { username: '', email: '', password: '', confirmPassword: '', roles: [], payer_ids: '' }
const emptyRevenue: RevenueForm = { revenue_code: '', name: '', category: 'TAX', gl_code: '', rate_type: 'FLAT', rate: '', effective_from: '', effective_to: '', is_active: true }
const currentMonth = new Date().toISOString().slice(0, 7)
const passwordPolicy = /^(?=.*[a-z])(?=.*[A-Z])(?=.*[0-9]).{8,}$/
const ROLE_CHOICES_CACHE_MS = 5 * 60 * 1000
const roleChoicesByUser = new Map<number, { data: AdminRoles; expiresAt: number }>()

function getCachedRoleChoices(userId: number): AdminRoles | null {
  const cached = roleChoicesByUser.get(userId)
  if (!cached) return null
  if (cached.expiresAt <= Date.now()) {
    roleChoicesByUser.delete(userId)
    return null
  }
  return cached.data
}

export function AdministrationPage({ user }: { user: User }) {
  const [section, setSection] = useState<'users' | 'roles' | 'revenue' | 'targets'>('users')
  const [users, setUsers] = useState<Page<User> | null>(null)
  const [roleData, setRoleData] = useState<AdminRoles | null>(() => getCachedRoleChoices(user.id))
  const [revenues, setRevenues] = useState<Page<RevenueType> | null>(null)
  const [targets, setTargets] = useState<Page<RevenueTarget> | null>(null)
  const [userForm, setUserForm] = useState<UserForm>(emptyUser)
  const [showUserPassword, setShowUserPassword] = useState(false)
  const [showConfirmPassword, setShowConfirmPassword] = useState(false)
  const [editingUser, setEditingUser] = useState<User | null>(null)
  const [roleForm, setRoleForm] = useState({ name: '', permissions: [] as string[] })
  const [editingRole, setEditingRole] = useState(false)
  const [revenueForm, setRevenueForm] = useState<RevenueForm>(emptyRevenue)
  const [editingRevenue, setEditingRevenue] = useState<string | undefined>()
  const [targetForm, setTargetForm] = useState({ revenue_code: '', target_month: currentMonth, currency: 'KES', amount: '' })
  const [editingTargetId, setEditingTargetId] = useState<number | undefined>()
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const canManageUsers = user.permissions.includes('auth.change_group')
  const canManageRoles = user.permissions.includes('auth.change_group')
  const canViewRevenue = user.permissions.includes('revenue.view_revenuetype')
  const canAddRevenue = user.permissions.includes('revenue.add_revenuetype')
  const canChangeRevenue = user.permissions.includes('revenue.change_revenuetype')
  const canManageRevenue = canViewRevenue && (canAddRevenue || canChangeRevenue)
  const canViewTargets = canViewRevenue && user.permissions.includes('dashboard.view_revenuetarget')
  const canAddTargets = canViewTargets && user.permissions.includes('dashboard.add_revenuetarget')
  const canChangeTargets = canViewTargets && user.permissions.includes('dashboard.change_revenuetarget')
  const canManageTargets = canAddTargets || canChangeTargets
  const sections = [
    ...(canManageUsers ? [{ id: 'users' as const, label: 'Users' }] : []),
    ...(canManageRoles ? [{ id: 'roles' as const, label: 'Roles & permissions' }] : []),
    ...(canManageRevenue ? [{ id: 'revenue' as const, label: 'Revenue types' }] : []),
    ...(canManageTargets ? [{ id: 'targets' as const, label: 'Targets' }] : []),
  ]
  const activeSection = sections.some((item) => item.id === section) ? section : sections[0]?.id ?? section

  /** Refresh role choices in the background while keeping the short-lived UI cache warm. */
  const loadRoles = useCallback(async () => {
    const data = await api.roles()
    roleChoicesByUser.set(user.id, { data, expiresAt: Date.now() + ROLE_CHOICES_CACHE_MS })
    setRoleData(data)
  }, [user.id])

  /** Fetch data only for sections the current user is authorized to manage. */
  const loadSection = useCallback(async (nextSection = section) => {
    setError('')
    setLoading(true)
    const jobs: Promise<void>[] = []
    if (nextSection === 'users' && canManageUsers) jobs.push(api.users().then(setUsers))
    if (nextSection === 'users' && canManageRoles) jobs.push(loadRoles())
    if (nextSection === 'roles' && canManageRoles) jobs.push(loadRoles())
    if (nextSection === 'revenue' && canManageRevenue) jobs.push(api.revenueTypes(true).then(setRevenues))
    if (nextSection === 'targets' && canManageTargets) {
      jobs.push(api.revenueTypes().then((result) => setRevenues(result)))
      jobs.push(api.revenueTargets().then((result) => setTargets(result)))
    }
    const settled = await Promise.allSettled(jobs)
    const rejected = settled.find((result) => result.status === 'rejected')
    if (rejected?.status === 'rejected') setError(rejected.reason instanceof Error ? rejected.reason.message : 'Could not load configuration.')
    setLoading(false)
  }, [canManageUsers, canManageRoles, canManageRevenue, canManageTargets, loadRoles, section])

  useEffect(() => {
    if (!sections.length) return
    const initialRequest = window.setTimeout(() => void loadSection(activeSection), 0)
    return () => window.clearTimeout(initialRequest)
  }, [activeSection, loadSection, sections.length])

  /** Create a user with explicit roles and optional linked payer profile IDs. */
  async function saveUser(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const payerIds = userForm.payer_ids.trim() ? userForm.payer_ids.split(',').map((id) => id.trim()) : []
    if (payerIds.some((id) => !/^\d+$/.test(id))) return setError('Payer profile IDs must be comma-separated numbers.')
    if (!userForm.roles.length) return setError('Assign at least one role.')
    if (!editingUser && !passwordPolicy.test(userForm.password)) return setError('Password must be at least 8 characters and include an uppercase letter, a lowercase letter, and a number.')
    if (!editingUser && userForm.password !== userForm.confirmPassword) return setError('Passwords do not match.')
    setLoading(true)
    setError('')
    try {
      if (editingUser) {
        await api.updateUser(editingUser.id, { roles: userForm.roles, payer_ids: payerIds.map(Number) })
        setMessage(`Roles and linked accounts updated for ${editingUser.username}.`)
      } else {
        await api.createUser({ username: userForm.username.trim(), email: userForm.email.trim(), password: userForm.password, roles: userForm.roles, payer_ids: payerIds.map(Number) })
        setMessage('User created.')
      }
      setEditingUser(null)
      setUserForm(emptyUser)
      setShowUserPassword(false)
      setShowConfirmPassword(false)
      await loadSection('users')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not save user.')
    } finally {
      setLoading(false)
    }
  }

  /** Toggle a role permission while preserving all other checked permissions. */
  function togglePermission(permission: string) {
    setRoleForm((current) => ({ ...current, permissions: current.permissions.includes(permission) ? current.permissions.filter((item) => item !== permission) : [...current.permissions, permission] }))
  }

  /** Create a role and persist its least-privilege permission set. */
  async function saveRole(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const nameError = textLengthError(roleForm.name, 'Role name')
    if (nameError) return setError(nameError)
    if (!/^[A-Za-z][A-Za-z0-9 _-]{4,19}$/.test(roleForm.name.trim())) return setError('Role name must start with a letter and use only letters, numbers, spaces, underscores, or hyphens.')
    if (!roleForm.permissions.length) return setError('Choose at least one permission for this role.')
    setLoading(true)
    setError('')
    try {
      await api.saveRole(roleForm.name.trim(), roleForm.permissions)
      setMessage(`Role ${roleForm.name.trim()} ${editingRole ? 'updated' : 'created'}.`)
      setRoleForm({ name: '', permissions: [] })
      setEditingRole(false)
      await loadSection('roles')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not create role.')
    } finally {
      setLoading(false)
    }
  }

  /** Create or update a revenue type and its general-ledger mapping. */
  async function saveRevenue(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^[A-Z0-9._-]{1,30}$/.test(revenueForm.revenue_code.trim())) return setError('Revenue code must use 1–30 letters, numbers, periods, underscores, or hyphens.')
    const nameError = textLengthError(revenueForm.name, 'Revenue name')
    if (nameError) return setError(nameError)
    if (!revenueForm.gl_code.trim() || revenueForm.gl_code.length > 30) return setError('GL code is required and must be at most 30 characters.')
    if (revenueForm.rate && (!/^\d+(?:\.\d{1,4})?$/.test(revenueForm.rate) || Number(revenueForm.rate) < 0)) return setError('Rate must be a non-negative number with up to four decimal places.')
    setLoading(true)
    setError('')
    try {
      await api.saveRevenueType({ ...revenueForm, revenue_code: revenueForm.revenue_code.trim(), name: revenueForm.name.trim(), gl_code: revenueForm.gl_code.trim(), rate: revenueForm.rate || null }, editingRevenue)
      setMessage(`Revenue type ${revenueForm.revenue_code} saved.`)
      setEditingRevenue(undefined)
      setRevenueForm(emptyRevenue)
      await loadSection('revenue')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not save revenue type.')
    } finally {
      setLoading(false)
    }
  }

  /** Save a monthly target as a decimal amount in its stated currency. */
  async function saveTarget(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(targetForm.target_month)) return setError('Choose a valid target month.')
    if (!/^\d+(?:\.\d{1,2})?$/.test(targetForm.amount) || Number(targetForm.amount) <= 0) return setError('Target must be positive with up to two decimal places.')
    setLoading(true)
    setError('')
    try {
      await api.saveRevenueTarget(targetForm, editingTargetId)
      setMessage(editingTargetId ? 'Monthly revenue target updated.' : 'Monthly revenue target saved.')
      setEditingTargetId(undefined)
      setTargetForm({ ...targetForm, amount: '' })
      await loadSection('targets')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not save target.')
    } finally {
      setLoading(false)
    }
  }

  if (!sections.length) return <Notice kind="info">You do not have permission to manage system configuration.</Notice>

  return (
    <div className="feature-stack">
      {error && <Notice>{error}</Notice>}
      {message && <Notice kind="success">{message}</Notice>}
      <div className="section-tabs" role="tablist" aria-label="Administration sections">
        {sections.map((item) => <button key={item.id} className={activeSection === item.id ? 'selected' : ''} role="tab" aria-selected={activeSection === item.id} onClick={() => setSection(item.id)}>{item.label}</button>)}
      </div>

      {activeSection === 'users' && canManageUsers && <Panel title="User accounts" description="Assign roles and linked payer IDs. Disabled users cannot start new sessions.">
        <form className="form-grid form-card user-account-form form-vertical" onSubmit={(event) => void saveUser(event)}>
          {!editingUser && <>
            <label>Username<input minLength={3} maxLength={150} placeholder="e.g. taylor.mwangi" required value={userForm.username} onChange={(event) => setUserForm({ ...userForm, username: event.target.value })} /></label>
            <label>Email<input type="email" maxLength={254} placeholder="e.g. taylor@example.org" required value={userForm.email} onChange={(event) => setUserForm({ ...userForm, email: event.target.value })} /></label>
            <div className="password-field">
              <label htmlFor="new-user-password">Password</label>
              <div className="password-input-control">
                <input id="new-user-password" type={showUserPassword ? 'text' : 'password'} minLength={8} pattern={passwordPolicy.source} title="Use at least 8 characters with one uppercase letter, one lowercase letter, and one number." autoComplete="new-password" placeholder="Enter a password" required value={userForm.password} onChange={(event) => setUserForm({ ...userForm, password: event.target.value })} />
                <button type="button" className="secondary password-toggle" aria-label={showUserPassword ? 'Hide password' : 'Show password'} aria-pressed={showUserPassword} onClick={() => setShowUserPassword((visible) => !visible)}>{showUserPassword ? 'Hide' : 'Show'}</button>
              </div>
              <small>At least 8 characters with one uppercase letter, one lowercase letter, and one number.</small>
            </div>
            <div className="password-field">
              <label htmlFor="confirm-user-password">Confirm password</label>
              <div className="password-input-control">
                <input id="confirm-user-password" type={showConfirmPassword ? 'text' : 'password'} minLength={8} pattern={passwordPolicy.source} title="Use the same password entered above." autoComplete="new-password" placeholder="Re-enter the password" required value={userForm.confirmPassword} onChange={(event) => setUserForm({ ...userForm, confirmPassword: event.target.value })} aria-invalid={Boolean(userForm.confirmPassword && userForm.password !== userForm.confirmPassword)} />
                <button type="button" className="secondary password-toggle" aria-label={showConfirmPassword ? 'Hide confirmation password' : 'Show confirmation password'} aria-pressed={showConfirmPassword} onClick={() => setShowConfirmPassword((visible) => !visible)}>{showConfirmPassword ? 'Hide' : 'Show'}</button>
              </div>
              {userForm.confirmPassword && userForm.password !== userForm.confirmPassword && <small className="password-mismatch" role="alert">Passwords do not match.</small>}
            </div>
          </>}
          <label>Roles<select aria-busy={loading && !roleData} multiple size={Math.max(3, Math.min(roleData?.results.length ?? 4, 6))} value={userForm.roles} onChange={(event) => setUserForm({ ...userForm, roles: Array.from(event.target.selectedOptions, (option) => option.value) })}>
            {roleData === null && <option disabled value="">{error ? 'Roles unavailable' : 'Loading roles…'}</option>}
            {roleData?.results.length === 0 && <option disabled value="">No roles configured</option>}
            {roleData?.results.map((role) => <option key={role.name} value={role.name}>{role.name}</option>)}
          </select><small>Select one or more roles. Use Ctrl/Command-click to select multiple.</small>{roleData?.results.length === 0 && <small>Create a role in Roles &amp; permissions before assigning one.</small>}</label>
          <label>Linked payer IDs (comma-separated)<input inputMode="numeric" placeholder="e.g. 12, 18" value={userForm.payer_ids} onChange={(event) => setUserForm({ ...userForm, payer_ids: event.target.value })} /><small>Find IDs in the Payers page. Enter IDs separated by commas; leave blank for staff accounts.</small></label>
          <div className="form-actions"><button className="primary" disabled={loading}>{editingUser ? 'Update user' : 'Create user'}</button>{editingUser && <button type="button" className="secondary" onClick={() => { setEditingUser(null); setUserForm(emptyUser) }}>Cancel</button>}</div>
        </form>
        {users?.results.length ? <div className="table-scroll"><table><thead><tr><th>Username</th><th>Email</th><th>Roles</th><th>Linked payer IDs</th><th>Status</th><th>Actions</th></tr></thead><tbody>
          {users.results.map((account) => <tr key={account.id}><td>{account.username}</td><td>{account.email || '—'}</td><td>{account.roles.join(', ')}</td><td>{account.payer_ids.join(', ') || '—'}</td><td>{account.is_active ? 'Active' : 'Disabled'}</td><td className="row-actions"><button className="text-button" onClick={() => { setEditingUser(account); setUserForm({ ...emptyUser, roles: account.roles, payer_ids: account.payer_ids.join(', ') }) }}>Edit roles</button><button className="text-button" onClick={() => api.updateUser(account.id, { is_active: !account.is_active }).then(() => loadSection('users')).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not update account.'))}>{account.is_active ? 'Disable' : 'Enable'}</button></td></tr>)}
        </tbody></table></div> : <EmptyState>{loading ? 'Loading users…' : 'No user accounts to show.'}</EmptyState>}
        <Pagination page={users} onChange={(number) => api.users(number).then(setUsers).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Could not load users.'))} />
      </Panel>}

      {activeSection === 'roles' && canManageRoles && <Panel title="Role permissions" description="Create roles with explicit permissions. Review sensitive combinations before assignment.">
        <form className="role-form" onSubmit={(event) => void saveRole(event)}>
          <label>Role name<input minLength={5} maxLength={20} placeholder="e.g. Revenue Clerk" required disabled={editingRole} value={roleForm.name} onChange={(event) => setRoleForm({ ...roleForm, name: event.target.value })} /></label>
          <fieldset className="permission-list"><legend>Available permissions ({roleForm.permissions.length} selected)</legend><small>Select only the permissions needed for this role.</small>{(roleData?.available_permissions ?? []).map((permission) => <label key={permission} className="permission-option"><input type="checkbox" checked={roleForm.permissions.includes(permission)} onChange={() => togglePermission(permission)} /><span>{permission}</span></label>)}</fieldset>
          <div className="form-actions"><button className="primary" disabled={loading}>{editingRole ? 'Save role changes' : 'Create role'}</button>{editingRole && <button type="button" className="secondary" onClick={() => { setEditingRole(false); setRoleForm({ name: '', permissions: [] }) }}>Cancel</button>}</div>
        </form>
        {roleData?.results.length ? <div className="table-scroll"><table><thead><tr><th>Role</th><th>Permissions</th><th /></tr></thead><tbody>{roleData.results.map((role: Role) => <tr key={role.id}><td>{role.name}</td><td>{role.permissions.join(', ')}</td><td><button className="text-button" onClick={() => { setEditingRole(true); setRoleForm({ name: role.name, permissions: role.permissions }) }}>Edit</button></td></tr>)}</tbody></table></div> : <EmptyState>No roles are available.</EmptyState>}
      </Panel>}

      {activeSection === 'revenue' && canManageRevenue && <Panel title="Revenue types and GL mapping" description="Configure revenue codes, tariff/rate details, and the GL codes used by FMIS." actions={canAddRevenue ? <button className="primary" onClick={() => { setEditingRevenue(undefined); setRevenueForm(emptyRevenue) }}>Add revenue type</button> : undefined}>
        {(canAddRevenue || editingRevenue) && <>
        <form className="form-grid form-card form-vertical" onSubmit={(event) => void saveRevenue(event)}>
          <label>Revenue code<input maxLength={30} placeholder="e.g. DEMO_WATER" required disabled={Boolean(editingRevenue)} value={revenueForm.revenue_code} onChange={(event) => setRevenueForm({ ...revenueForm, revenue_code: event.target.value.toUpperCase() })} /></label>
          <label>Name<input minLength={5} maxLength={20} placeholder="e.g. Water service fee" required value={revenueForm.name} onChange={(event) => setRevenueForm({ ...revenueForm, name: event.target.value })} /></label>
          <label>Category<select value={revenueForm.category} onChange={(event) => setRevenueForm({ ...revenueForm, category: event.target.value as RevenueType['category'] })}><option value="TAX">Tax or fee</option><option value="WATER">Water billing</option></select><small>Choose the type of revenue this code represents.</small></label>
          <label>GL code<input maxLength={30} placeholder="e.g. GL_4010" required value={revenueForm.gl_code} onChange={(event) => setRevenueForm({ ...revenueForm, gl_code: event.target.value.toUpperCase() })} /></label>
          <label>Rate type<select value={revenueForm.rate_type} onChange={(event) => setRevenueForm({ ...revenueForm, rate_type: event.target.value as RevenueType['rate_type'] })}><option value="FLAT">Flat amount</option><option value="PER_UNIT">Per unit</option><option value="PERCENT">Percentage</option></select></label>
          <label>Rate<input inputMode="decimal" maxLength={15} placeholder="e.g. 25.00" value={revenueForm.rate} onChange={(event) => setRevenueForm({ ...revenueForm, rate: event.target.value })} /><small>Optional; enter a non-negative amount or rate.</small></label>
          <label>Effective from<input type="date" value={revenueForm.effective_from} onChange={(event) => setRevenueForm({ ...revenueForm, effective_from: event.target.value })} /><small>Optional start date for this rate.</small></label>
          <label>Effective to<input type="date" value={revenueForm.effective_to} onChange={(event) => setRevenueForm({ ...revenueForm, effective_to: event.target.value })} /><small>Optional end date for this rate.</small></label>
          <label className="check-label"><input type="checkbox" checked={revenueForm.is_active} onChange={(event) => setRevenueForm({ ...revenueForm, is_active: event.target.checked })} /> Active revenue type</label>
          <div className="form-actions"><button className="primary" disabled={loading}>{editingRevenue ? 'Save changes' : 'Add revenue type'}</button>{editingRevenue && <button type="button" className="secondary" onClick={() => { setEditingRevenue(undefined); setRevenueForm(emptyRevenue) }}>Cancel</button>}</div>
        </form>
        </>}
        {revenues?.results.length ? <div className="table-scroll"><table><thead><tr><th>Code</th><th>Name</th><th>Category</th><th>GL code</th><th>Rate</th><th>Status</th><th /></tr></thead><tbody>
          {revenues.results.map((revenue) => <tr key={revenue.revenue_code}><td>{revenue.revenue_code}</td><td>{revenue.name}</td><td>{revenue.category}</td><td>{revenue.gl_code}</td><td>{revenue.rate_type} · {revenue.rate ?? '—'}</td><td>{revenue.is_active ? 'Active' : 'Inactive'}</td><td>{canChangeRevenue && <button className="text-button" onClick={() => { setEditingRevenue(revenue.revenue_code); setRevenueForm({ revenue_code: revenue.revenue_code, name: revenue.name, category: revenue.category, gl_code: revenue.gl_code, rate_type: revenue.rate_type, rate: revenue.rate ?? '', effective_from: revenue.effective_from ?? '', effective_to: revenue.effective_to ?? '', is_active: revenue.is_active }) }}>Edit</button>}</td></tr>)}
        </tbody></table></div> : <EmptyState>{loading ? 'Loading revenue types…' : 'No revenue types configured.'}</EmptyState>}
      </Panel>}

      {activeSection === 'targets' && canManageTargets && <Panel title="Monthly revenue targets" description="Targets are recorded per currency so collection comparisons remain meaningful.">
        {(canAddTargets || editingTargetId) && <>
        <form className="form-grid form-card form-vertical" onSubmit={(event) => void saveTarget(event)}>
          <label>Revenue type<select required value={targetForm.revenue_code} onChange={(event) => setTargetForm({ ...targetForm, revenue_code: event.target.value })}><option value="">Select revenue</option>{revenues?.results.map((item) => <option key={item.revenue_code} value={item.revenue_code}>{item.name}</option>)}</select></label>
          <label>Target month<input type="month" required value={targetForm.target_month} onChange={(event) => setTargetForm({ ...targetForm, target_month: event.target.value })} /><small>Choose the month this target covers.</small></label>
          <label>Currency<select value={targetForm.currency} onChange={(event) => setTargetForm({ ...targetForm, currency: event.target.value })}><option>KES</option><option>USD</option><option>SOS</option></select></label>
          <label>Target amount<input inputMode="decimal" maxLength={15} placeholder="e.g. 250000.00" required value={targetForm.amount} onChange={(event) => setTargetForm({ ...targetForm, amount: event.target.value })} /></label>
          <div className="form-actions"><button className="primary" disabled={loading}>{editingTargetId ? 'Update target' : 'Save target'}</button>{editingTargetId && <button type="button" className="secondary" onClick={() => { setEditingTargetId(undefined); setTargetForm({ revenue_code: '', target_month: currentMonth, currency: 'KES', amount: '' }) }}>Cancel</button>}</div>
        </form>
        </>}
        {targets?.results.length ? <div className="table-scroll"><table><thead><tr><th>Month</th><th>Revenue</th><th>Target</th><th /></tr></thead><tbody>{targets.results.map((target) => <tr key={target.id}><td>{target.target_month}</td><td>{target.revenue_name}</td><td>{money(target.amount, target.currency)}</td><td>{canChangeTargets && <button className="text-button" onClick={() => { setEditingTargetId(target.id); setTargetForm({ revenue_code: target.revenue_code, target_month: target.target_month.slice(0, 7), currency: target.currency, amount: target.amount }) }}>Edit</button>}</td></tr>)}</tbody></table></div> : <EmptyState>{loading ? 'Loading targets…' : 'No targets configured.'}</EmptyState>}
      </Panel>}
    </div>
  )
}
