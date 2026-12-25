import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { errorMessage, get, patch, post } from '../api'
import { DataTable, Field, KpiCard, Modal, PageHeader, StatusBadge, useToast } from '../components/ui'
import { formatDateTime, formatINR } from '../format'

const COLORS = ['#059669', '#0284c7', '#d97706', '#7c3aed', '#e11d48', '#0d9488', '#64748b', '#ca8a04']

function EditModal({ p, onClose }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [mode, setMode] = useState('edit')
  const [form, setForm] = useState({ tier: p.tier, credit_limit: p.credit_limit, is_active: p.is_active, amount: '', note: '' })
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))
  const save = useMutation({
    mutationFn: () => (mode === 'edit'
      ? patch(`/api/admin/pharmacies/${p.id}`, { tier: form.tier, credit_limit: form.credit_limit, is_active: form.is_active })
      : post(`/api/admin/pharmacies/${p.id}/payments`, { amount: form.amount, note: form.note || null })),
    onSuccess: () => { toast(mode === 'edit' ? 'Saved' : 'Payment recorded', 'success'); qc.invalidateQueries({ queryKey: ['pharmacies'] }); onClose() },
    onError: (e) => toast(errorMessage(e), 'error'),
  })
  return (
    <Modal open onClose={onClose} title={p.name}>
      <div className="mb-4 flex gap-2">
        <button className={mode === 'edit' ? 'btn-primary' : 'btn-ghost'} onClick={() => setMode('edit')}>Edit tier / credit</button>
        <button className={mode === 'pay' ? 'btn-primary' : 'btn-ghost'} onClick={() => setMode('pay')}>Record payment</button>
      </div>
      {mode === 'edit' ? (
        <>
          <Field label="Tier"><select className="input" value={form.tier} onChange={set('tier')}>{['GOLD', 'SILVER', 'STANDARD'].map((t) => <option key={t}>{t}</option>)}</select></Field>
          <Field label="Credit limit ₹"><input className="input" type="number" value={form.credit_limit} onChange={set('credit_limit')} /></Field>
          <label className="mb-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_active} onChange={set('is_active')} /> Active (can order on chat)</label>
        </>
      ) : (
        <>
          <p className="mb-3 text-sm text-slate-500">Outstanding: <b>{formatINR(p.outstanding_balance)}</b></p>
          <Field label="Amount ₹"><input className="input" type="number" value={form.amount} onChange={set('amount')} /></Field>
          <Field label="Note (UPI ref, cheque no.)"><input className="input" value={form.note} onChange={set('note')} /></Field>
        </>
      )}
      <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Close</button><button className="btn-primary" onClick={() => save.mutate()}>Save</button></div>
    </Modal>
  )
}

export default function CustomerDetail() {
  const { id } = useParams()
  const [editing, setEditing] = useState(false)
  const [offset, setOffset] = useState(0)
  const { data: p } = useQuery({ queryKey: ['pharmacies', 'detail', id], queryFn: () => get(`/api/admin/pharmacies/${id}`) })
  const { data: orders } = useQuery({ queryKey: ['orders', 'pharmacy', id, offset], queryFn: () => get(`/api/admin/pharmacies/${id}/orders`, { limit: 10, offset }), placeholderData: (x) => x })
  const { data: chat } = useQuery({ queryKey: ['chat', p?.phone], queryFn: () => get(`/api/simulator/conversations/${p.phone}/messages`, { limit: 20 }), enabled: !!p })
  if (!p) return <div className="text-slate-400">Loading…</div>
  const aov = p.order_count ? Number(p.lifetime_value) / p.order_count : 0
  return (
    <div>
      <PageHeader title={<span>{p.name} <StatusBadge value={p.tier} /></span>}>
        <Link className="btn-ghost" to={`/simulator?phone=${p.phone}`}>💬 Open chat</Link>
        <button className="btn-primary" onClick={() => setEditing(true)}>Edit / payment</button>
      </PageHeader>
      <p className="-mt-3 mb-5 text-sm text-slate-500">{p.phone} · {p.zone}{!p.is_active && ' · INACTIVE'}</p>
      <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <KpiCard label="Lifetime value" value={formatINR(p.lifetime_value, true)} tone="emerald" />
        <KpiCard label="Orders" value={p.order_count} hint={`Avg ${formatINR(aov, true)} per order`} />
        <KpiCard label="Outstanding" value={formatINR(p.outstanding_balance, true)} hint={`Credit limit ${formatINR(p.credit_limit, true)}`}
          tone={Number(p.outstanding_balance) > Number(p.credit_limit) * 0.8 ? 'amber' : 'slate'} />
        <KpiCard label="Last order" value={<span className="text-base">{formatDateTime(p.last_order_at)}</span>} />
      </div>
      <div className="mb-5 grid gap-4 lg:grid-cols-2">
        <div className="card p-4">
          <div className="mb-2 font-semibold">Top medicines</div>
          <table className="w-full text-sm"><tbody>
            {p.top_medicines.map((m) => (
              <tr key={m.medicine_id} className="border-t border-slate-100"><td className="py-1">{m.name}</td><td className="text-right">{m.quantity} packs</td><td className="text-right">{formatINR(m.revenue, true)}</td></tr>
            ))}
          </tbody></table>
        </div>
        <div className="card p-4">
          <div className="mb-2 font-semibold">Category mix</div>
          <div className="flex items-center">
            <ResponsiveContainer width="50%" height={180}>
              <PieChart><Pie data={p.category_mix.map((c) => ({ ...c, revenue: Number(c.revenue) }))} dataKey="revenue" nameKey="category" innerRadius={40} outerRadius={75}>
                {p.category_mix.map((c, i) => <Cell key={c.category} fill={COLORS[i % COLORS.length]} />)}
              </Pie><Tooltip formatter={(v) => formatINR(v, true)} /></PieChart>
            </ResponsiveContainer>
            <ul className="text-xs">{p.category_mix.map((c, i) => (
              <li key={c.category} className="mb-1 flex items-center gap-2"><span className="h-2 w-2 rounded-full" style={{ background: COLORS[i % COLORS.length] }} />{c.category.replace('_', ' ')} · {Number(c.share_pct)}%</li>
            ))}</ul>
          </div>
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <div>
          <div className="mb-2 font-semibold">Order history</div>
          <DataTable rows={orders?.items} total={orders?.total} limit={10} offset={offset} onPage={setOffset}
            columns={[
              { key: 'order_number', label: 'Order', render: (r) => <span className="font-mono text-xs">{r.order_number}</span> },
              { key: 'total_amount', label: 'Total', className: 'text-right', render: (r) => formatINR(r.total_amount) },
              { key: 'status', label: 'Status', render: (r) => <StatusBadge value={r.status} /> },
              { key: 'placed_at', label: 'Placed', render: (r) => formatDateTime(r.placed_at) },
            ]} />
        </div>
        <div className="card max-h-[420px] overflow-y-auto p-4">
          <div className="mb-2 font-semibold">Recent chat</div>
          {!chat?.messages?.length && <p className="text-sm text-slate-400">No chat yet.</p>}
          {chat?.messages?.map((m) => (
            <div key={m.id} className={`mb-2 rounded-md p-2 text-xs ${m.direction === 'IN' ? 'ml-6 bg-emerald-50' : 'mr-6 bg-slate-100'}`}>
              <div className="whitespace-pre-wrap">{m.text}</div><div className="mt-1 text-[10px] text-slate-400">{formatDateTime(m.created_at)}</div>
            </div>
          ))}
        </div>
      </div>
      {editing && <EditModal p={p} onClose={() => setEditing(false)} />}
    </div>
  )
}
