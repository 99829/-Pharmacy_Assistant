import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { errorMessage, get, post } from '../api'
import { DataTable, Field, Modal, PageHeader, StatusBadge, useToast } from '../components/ui'
import { formatDateTime, formatINR } from '../format'

const LIMIT = 25

function AddPharmacy({ onClose }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [form, setForm] = useState({ name: '', owner_name: '', phone: '', zone: 'NORTH', tier: 'STANDARD', credit_limit: '50000', address: '' })
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const save = useMutation({
    mutationFn: () => post('/api/admin/pharmacies', { ...form, owner_name: form.owner_name || null, address: form.address || null }),
    onSuccess: () => { toast('Pharmacy registered', 'success'); qc.invalidateQueries({ queryKey: ['pharmacies'] }); onClose() },
    onError: (e) => toast(errorMessage(e), 'error'),
  })
  return (
    <Modal open onClose={onClose} title="Register pharmacy">
      <Field label="Name"><input className="input" value={form.name} onChange={set('name')} /></Field>
      <Field label="Owner"><input className="input" value={form.owner_name} onChange={set('owner_name')} /></Field>
      <Field label="WhatsApp number"><input className="input" value={form.phone} onChange={set('phone')} placeholder="98765 43210" /></Field>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <Field label="Zone"><select className="input" value={form.zone} onChange={set('zone')}>{['NORTH', 'SOUTH', 'EAST', 'WEST'].map((z) => <option key={z}>{z}</option>)}</select></Field>
        <Field label="Tier"><select className="input" value={form.tier} onChange={set('tier')}>{['GOLD', 'SILVER', 'STANDARD'].map((t) => <option key={t}>{t}</option>)}</select></Field>
        <Field label="Credit ₹"><input className="input" type="number" value={form.credit_limit} onChange={set('credit_limit')} /></Field>
      </div>
      <Field label="Address"><input className="input" value={form.address} onChange={set('address')} /></Field>
      <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Close</button><button className="btn-primary" onClick={() => save.mutate()}>Save</button></div>
    </Modal>
  )
}

export default function Customers() {
  const navigate = useNavigate()
  const [filters, setFilters] = useState({ tier: '', zone: '', q: '' })
  const [offset, setOffset] = useState(0)
  const [adding, setAdding] = useState(false)
  const params = Object.fromEntries(Object.entries({ ...filters, limit: LIMIT, offset }).filter(([, v]) => v !== ''))
  const { data } = useQuery({ queryKey: ['pharmacies', 'list', params], queryFn: () => get('/api/admin/pharmacies', params), placeholderData: (p) => p })
  const set = (k) => (e) => { setFilters((f) => ({ ...f, [k]: e.target.value })); setOffset(0) }
  return (
    <div>
      <PageHeader title="Customers"><button className="btn-primary" onClick={() => setAdding(true)}>+ Register pharmacy</button></PageHeader>
      <div className="mb-3 grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
        <input className="input col-span-2 sm:max-w-64" placeholder="Search name, owner, phone" value={filters.q} onChange={set('q')} />
        <select className="input sm:max-w-36" value={filters.tier} onChange={set('tier')}><option value="">All tiers</option>{['GOLD', 'SILVER', 'STANDARD'].map((t) => <option key={t}>{t}</option>)}</select>
        <select className="input sm:max-w-36" value={filters.zone} onChange={set('zone')}><option value="">All zones</option>{['NORTH', 'SOUTH', 'EAST', 'WEST'].map((z) => <option key={z}>{z}</option>)}</select>
      </div>
      <DataTable rows={data?.items} total={data?.total} limit={LIMIT} offset={offset} onPage={setOffset} onRowClick={(r) => navigate(`/customers/${r.id}`)}
        columns={[
          { key: 'name', label: 'Pharmacy', render: (r) => <div><div className="font-medium">{r.name}{!r.is_active && <span className="ml-1 text-xs text-rose-500">(inactive)</span>}</div><div className="text-xs text-slate-400">{r.phone} · {r.zone}</div></div> },
          { key: 'tier', label: 'Tier', render: (r) => <StatusBadge value={r.tier} /> },
          { key: 'lifetime_value', label: 'Lifetime value', className: 'text-right', render: (r) => formatINR(r.lifetime_value, true), sort: (r) => Number(r.lifetime_value) },
          { key: 'order_count', label: 'Orders', className: 'text-right' },
          { key: 'outstanding_balance', label: 'Outstanding / credit', className: 'text-right', sort: (r) => Number(r.outstanding_balance),
            render: (r) => <span>{formatINR(r.outstanding_balance, true)} <span className="text-xs text-slate-400">/ {formatINR(r.credit_limit, true)}</span></span> },
          { key: 'last_order_at', label: 'Last order', render: (r) => formatDateTime(r.last_order_at) },
        ]}
      />
      {adding && <AddPharmacy onClose={() => setAdding(false)} />}
    </div>
  )
}
