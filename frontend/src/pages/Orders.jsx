import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'
import { API_URL, errorMessage, get, patch, post } from '../api'
import { DataTable, Drawer, KpiCard, PageHeader, StatusBadge, useToast } from '../components/ui'
import { formatDateTime, formatINR } from '../format'

const STATUSES = ['', 'ON_HOLD', 'PLACED', 'DISPATCHED', 'DELIVERED', 'CANCELLED']
const LIMIT = 25
const today = () => new Date().toLocaleDateString('en-CA') // YYYY-MM-DD

function Kpis() {
  const { data } = useQuery({
    queryKey: ['orders', 'kpis'],
    queryFn: async () => {
      const [todays, placed, hold] = await Promise.all([
        get('/api/admin/orders', { from: today(), limit: 200 }),
        get('/api/admin/orders', { status: 'PLACED', limit: 1 }),
        get('/api/admin/orders', { status: 'ON_HOLD', limit: 1 }),
      ])
      const live = todays.items.filter((o) => o.status !== 'CANCELLED')
      return { count: todays.total, revenue: live.reduce((s, o) => s + Number(o.total_amount), 0), pending: placed.total, hold: hold.total }
    },
  })
  return (
    <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
      <KpiCard label="Orders today" value={data?.count ?? '…'} />
      <KpiCard label="Revenue today" value={data ? formatINR(data.revenue, true) : '…'} tone="emerald" />
      <KpiCard label="To dispatch" value={data?.pending ?? '…'} hint="PLACED orders" />
      <KpiCard label="On hold" value={data?.hold ?? '…'} tone={data?.hold ? 'amber' : 'slate'} hint="need review" />
    </div>
  )
}

function OrderDrawer({ id, onClose }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [reason, setReason] = useState('')
  const { data: o } = useQuery({ queryKey: ['orders', 'detail', id], queryFn: () => get(`/api/admin/orders/${id}`), enabled: !!id })
  const act = useMutation({
    mutationFn: ({ action, body }) => post(`/api/admin/orders/${id}/${action}`, body),
    onSuccess: (r) => { toast(`${r.order_number} → ${r.status}`, 'success'); qc.invalidateQueries({ queryKey: ['orders'] }) },
    onError: (e) => toast(errorMessage(e), 'error'),
  })
  const [notes, setNotes] = useState(null)
  const saveNotes = useMutation({
    mutationFn: () => patch(`/api/admin/orders/${id}/notes`, { notes }),
    onSuccess: () => { toast('Notes saved', 'success'); qc.invalidateQueries({ queryKey: ['orders'] }) },
  })
  if (!o) return <Drawer open={!!id} onClose={onClose} title="Loading…" />
  const can = (s) => ({ approve: s === 'ON_HOLD', dispatch: s === 'PLACED', deliver: s === 'DISPATCHED', cancel: ['ON_HOLD', 'PLACED'].includes(s) })
  const allowed = can(o.status)
  return (
    <Drawer open onClose={onClose} title={<span>{o.order_number} <StatusBadge value={o.status} /></span>}>
      <div className="mb-4 text-sm text-slate-600">
        <Link to={`/customers/${o.pharmacy.id}`} className="font-medium text-emerald-700 hover:underline">{o.pharmacy.name}</Link>
        {' · '}{o.pharmacy.phone} · {o.channel} · {formatDateTime(o.placed_at)}
        {' · '}<Link to={`/simulator?phone=${o.pharmacy.phone}`} className="text-emerald-700 hover:underline">open chat →</Link>
      </div>
      {o.hold_reason && <div className="mb-4 rounded-md bg-amber-50 p-3 text-sm text-amber-800">⚠️ On hold: {o.hold_reason}</div>}
      {o.cancel_reason && <div className="mb-4 rounded-md bg-slate-100 p-3 text-sm">Cancelled: {o.cancel_reason}</div>}

      <table className="mb-4 w-full text-sm">
        <thead className="text-left text-xs uppercase text-slate-500"><tr><th>Item</th><th className="text-right">Qty</th><th className="text-right">Price</th><th className="text-right">Disc</th><th className="text-right">GST</th><th className="text-right">Total</th></tr></thead>
        <tbody>
          {o.items.map((i) => (
            <tr key={i.medicine.id} className="border-t border-slate-100">
              <td className="py-1">{i.medicine.name}</td><td className="text-right">{i.quantity}</td>
              <td className="text-right">{formatINR(i.unit_price)}</td><td className="text-right">{Number(i.discount_pct)}%</td>
              <td className="text-right">{Number(i.gst_rate)}%</td><td className="text-right">{formatINR(i.line_total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mb-5 ml-auto w-64 space-y-1 text-sm">
        {[['Subtotal', o.subtotal], ['Discount', -o.discount_amount], ['Taxable', o.taxable_amount], ['GST', o.gst_amount]].map(([k, v]) => (
          <div key={k} className="flex justify-between text-slate-600"><span>{k}</span><span>{formatINR(v)}</span></div>
        ))}
        <div className="flex justify-between border-t pt-1 font-bold"><span>Total</span><span>{formatINR(o.total_amount)}</span></div>
      </div>

      <div className="mb-5 flex flex-wrap items-center gap-2">
        {allowed.approve && <button className="btn-primary" onClick={() => act.mutate({ action: 'approve' })}>✅ Approve</button>}
        {allowed.dispatch && <button className="btn-primary" onClick={() => act.mutate({ action: 'dispatch' })}>🚚 Dispatch</button>}
        {allowed.deliver && <button className="btn-primary" onClick={() => act.mutate({ action: 'deliver' })}>📦 Mark delivered</button>}
        {allowed.cancel && (
          <>
            <input className="input sm:max-w-48" placeholder="Cancel reason" value={reason} onChange={(e) => setReason(e.target.value)} />
            <button className="btn-danger" disabled={reason.trim().length < 3} onClick={() => act.mutate({ action: 'cancel', body: { reason } })}>Cancel order</button>
          </>
        )}
      </div>

      <div className="mb-5">
        <div className="mb-1 text-sm font-semibold">Admin notes</div>
        <textarea className="input h-16" value={notes ?? o.admin_notes ?? ''} onChange={(e) => setNotes(e.target.value)} />
        {notes !== null && <button className="btn-ghost mt-1" onClick={() => saveNotes.mutate()}>Save notes</button>}
      </div>

      <div className="text-sm font-semibold">Timeline</div>
      <ol className="mt-2 space-y-2 border-l-2 border-emerald-200 pl-4 text-sm">
        {o.timeline.map((e, i) => (
          <li key={i}>
            <div className="font-medium">{e.action === 'ORDER_STATUS_CHANGED' ? `${e.details.from} → ${e.details.to}` : e.action.replaceAll('_', ' ')}</div>
            <div className="text-xs text-slate-500">{formatDateTime(e.created_at)} · {e.actor_type}{e.details?.reason ? ` · ${e.details.reason}` : ''}</div>
          </li>
        ))}
      </ol>
    </Drawer>
  )
}

export default function Orders() {
  const [filters, setFilters] = useState({ status: '', q: '', from: '', to: '' })
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState(null)
  const params = Object.fromEntries(Object.entries({ ...filters, limit: LIMIT, offset }).filter(([, v]) => v !== ''))
  const { data } = useQuery({ queryKey: ['orders', 'list', params], queryFn: () => get('/api/admin/orders', params), placeholderData: (p) => p })
  const set = (k) => (e) => { setFilters((f) => ({ ...f, [k]: e.target.value })); setOffset(0) }
  const csv = `${API_URL}/api/admin/orders/export.csv?${new URLSearchParams({ ...params, token: localStorage.getItem('token') || '' })}`

  return (
    <div>
      <PageHeader title="Orders">
        <a className="btn-ghost" href={csv}>⬇ Export CSV</a>
      </PageHeader>
      <Kpis />
      <div className="mb-3 grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
        <select className="input sm:max-w-40" value={filters.status} onChange={set('status')}>
          {STATUSES.map((s) => <option key={s} value={s}>{s ? s.replace('_', ' ') : 'All statuses'}</option>)}
        </select>
        <input className="input col-span-2 sm:max-w-64" placeholder="Search order no., pharmacy, phone" value={filters.q} onChange={set('q')} />
        <input className="input sm:max-w-40" type="date" value={filters.from} onChange={set('from')} title="From" />
        <input className="input sm:max-w-40" type="date" value={filters.to} onChange={set('to')} title="To" />
      </div>
      <DataTable
        rows={data?.items} total={data?.total} limit={LIMIT} offset={offset} onPage={setOffset}
        onRowClick={(r) => setSelected(r.id)}
        columns={[
          { key: 'order_number', label: 'Order', render: (r) => <span className="whitespace-nowrap font-mono text-xs">{r.order_number}</span> },
          { key: 'pharmacy', label: 'Pharmacy', render: (r) => r.pharmacy.name, sort: (r) => r.pharmacy.name },
          { key: 'total_amount', label: 'Total', className: 'text-right', render: (r) => formatINR(r.total_amount), sort: (r) => Number(r.total_amount) },
          { key: 'status', label: 'Status', render: (r) => <StatusBadge value={r.status} /> },
          { key: 'channel', label: 'Channel', render: (r) => <span className="text-xs text-slate-500">{r.channel}</span> },
          { key: 'placed_at', label: 'Placed', render: (r) => formatDateTime(r.placed_at) },
        ]}
      />
      {selected && <OrderDrawer id={selected} onClose={() => setSelected(null)} />}
    </div>
  )
}
