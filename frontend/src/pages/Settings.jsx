import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { errorMessage, get, post, put } from '../api'
import { useAuth } from '../auth'
import { DataTable, Field, PageHeader, StatusBadge, useToast } from '../components/ui'

const NUMBERS = [
  ['max_line_qty', 'Max quantity per line (above → ON HOLD)'],
  ['draft_ttl_minutes', 'Quote expires after (minutes)'],
  ['expiry_alert_days', 'Expiry alert window (days)'],
]

function SettingCard({ title, k, value, isAdmin, children }) {
  const qc = useQueryClient()
  const toast = useToast()
  const save = useMutation({
    mutationFn: () => put(`/api/admin/settings/${k}`, value()),
    onSuccess: () => { toast('Saved', 'success'); qc.invalidateQueries({ queryKey: ['settings'] }) },
    onError: (e) => toast(errorMessage(e), 'error'),
  })
  return (
    <div className="card p-4">
      <div className="mb-3 font-semibold">{title}</div>
      {children}
      {isAdmin && <button className="btn-primary" onClick={() => save.mutate()}>Save</button>}
    </div>
  )
}

function Users() {
  const qc = useQueryClient()
  const toast = useToast()
  const { data: users = [] } = useQuery({ queryKey: ['users'], queryFn: () => get('/api/admin/users') })
  const [form, setForm] = useState({ name: '', email: '', password: '', role: 'STAFF' })
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const add = useMutation({
    mutationFn: () => post('/api/admin/users', form),
    onSuccess: () => { toast('User added', 'success'); setForm({ name: '', email: '', password: '', role: 'STAFF' }); qc.invalidateQueries({ queryKey: ['users'] }) },
    onError: (e) => toast(errorMessage(e), 'error'),
  })
  return (
    <div className="mt-6">
      <h2 className="mb-2 text-lg font-semibold">Staff users</h2>
      <DataTable rows={users} columns={[
        { key: 'name', label: 'Name' }, { key: 'email', label: 'Email' },
        { key: 'role', label: 'Role', render: (u) => <StatusBadge value={u.role} /> },
        { key: 'is_active', label: 'Active', render: (u) => (u.is_active ? '✓' : '—') },
      ]} />
      <div className="card mt-3 flex flex-wrap items-end gap-2 p-4">
        <input className="input sm:max-w-44" placeholder="Name" value={form.name} onChange={set('name')} />
        <input className="input sm:max-w-56" placeholder="Email" value={form.email} onChange={set('email')} />
        <input className="input sm:max-w-44" type="password" placeholder="Password (8+)" value={form.password} onChange={set('password')} />
        <select className="input sm:max-w-32" value={form.role} onChange={set('role')}><option>STAFF</option><option>ADMIN</option></select>
        <button className="btn-primary" onClick={() => add.mutate()}>Add user</button>
      </div>
    </div>
  )
}


function ResetDemo() {
  const qc = useQueryClient()
  const toast = useToast()
  const status = useQuery({
    queryKey: ['demo-status'], queryFn: () => get('/api/admin/demo/status'),
    refetchInterval: (q) => (q.state.data?.running ? 2000 : false),
  })
  const running = status.data?.running
  const [wasRunning, setWasRunning] = useState(false)
  if (wasRunning && !running && status.data) {
    setWasRunning(false)
    if (status.data.error) toast(`Reset failed: ${status.data.error}`, 'error')
    else { toast('Demo data restored', 'success'); qc.invalidateQueries() }
  }
  const reset = useMutation({
    mutationFn: () => post('/api/admin/demo/reset'),
    onSuccess: () => { setWasRunning(true); qc.invalidateQueries({ queryKey: ['demo-status'] }) },
    onError: (e) => toast(errorMessage(e), 'error'),
  })
  const start = () => {
    if (window.confirm('Delete all orders, chats and changes, and load fresh demo data? (Logins and the knowledge base are kept.)')) reset.mutate()
  }
  return (
    <div className="card mt-6 flex items-center justify-between gap-4 p-5">
      <div>
        <h2 className="font-semibold">Reset demo data</h2>
        <p className="text-sm text-slate-500">Puts the demo back to a clean state with one month of orders. Takes about a minute.</p>
      </div>
      <button className="btn-primary shrink-0" disabled={running || reset.isPending} onClick={start}>
        {running ? 'Resetting…' : '♻️ Reset demo'}
      </button>
    </div>
  )
}

export default function Settings() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'ADMIN'
  const { data: s } = useQuery({ queryKey: ['settings'], queryFn: () => get('/api/admin/settings') })
  const [edits, setEdits] = useState({})
  if (!s) return <div className="text-slate-400">Loading…</div>
  const val = (k) => edits[k] ?? s[k]
  const setIn = (k, sub) => (e) => setEdits((x) => ({ ...x, [k]: { ...val(k), [sub]: e.target.value } }))
  const setNum = (k) => (e) => setEdits((x) => ({ ...x, [k]: e.target.value }))
  const ro = !isAdmin

  return (
    <div>
      <PageHeader title="Settings">{ro && <span className="text-sm text-slate-500">Read-only: only admins can change settings</span>}</PageHeader>
      <div className="grid gap-4 lg:grid-cols-2">
        <SettingCard title="Tier discounts (%)" k="tier_discounts" value={() => val('tier_discounts')} isAdmin={isAdmin}>
          {['GOLD', 'SILVER', 'STANDARD'].map((t) => (
            <Field key={t} label={t}><input className="input" type="number" disabled={ro} value={val('tier_discounts')[t]} onChange={setIn('tier_discounts', t)} /></Field>
          ))}
        </SettingCard>
        <SettingCard title="Bulk discount" k="bulk_discount" value={() => val('bulk_discount')} isAdmin={isAdmin}>
          <Field label="Order subtotal at least ₹"><input className="input" type="number" disabled={ro} value={val('bulk_discount').threshold} onChange={setIn('bulk_discount', 'threshold')} /></Field>
          <Field label="Extra discount %"><input className="input" type="number" disabled={ro} value={val('bulk_discount').extra_pct} onChange={setIn('bulk_discount', 'extra_pct')} /></Field>
        </SettingCard>
        {NUMBERS.map(([k, label]) => (
          <SettingCard key={k} title={label} k={k} value={() => Number(val(k))} isAdmin={isAdmin}>
            <Field label=""><input className="input" type="number" disabled={ro} value={val(k)} onChange={setNum(k)} /></Field>
          </SettingCard>
        ))}
        <SettingCard title="Store info" k="store_info" value={() => val('store_info')} isAdmin={isAdmin}>
          {Object.keys(s.store_info).map((f) => (
            <Field key={f} label={f.replace('_', ' ')}><input className="input" disabled={ro} value={val('store_info')[f] ?? ''} onChange={setIn('store_info', f)} /></Field>
          ))}
        </SettingCard>
      </div>
      {isAdmin && <ResetDemo />}
      {isAdmin && <Users />}
    </div>
  )
}
