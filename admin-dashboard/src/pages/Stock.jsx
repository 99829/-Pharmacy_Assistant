import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { errorMessage, get, patch, post } from '../api'
import { DataTable, Drawer, Field, KpiCard, Modal, PageHeader, StatusBadge, useToast } from '../components/ui'
import { formatDate, formatDateTime, formatINR } from '../format'

const CATEGORIES = ['FEVER_PAIN', 'ANTIBIOTIC', 'COUGH_COLD', 'GASTRO', 'ALLERGY', 'DIABETES', 'CARDIAC', 'VITAMINS']
const FORMS = ['TABLET', 'CAPSULE', 'SYRUP', 'SUSPENSION', 'INJECTION', 'DROPS', 'CREAM', 'SACHET', 'INHALER']
const LIMIT = 30

function useSave(fn, done, msg) {
  const qc = useQueryClient()
  const toast = useToast()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => { toast(msg, 'success'); qc.invalidateQueries({ queryKey: ['medicines'] }); done() },
    onError: (e) => toast(errorMessage(e), 'error'),
  })
}

function StockModal({ med, mode, onClose }) {
  const [form, setForm] = useState({ packs: '', change: '', note: '', expiry_date: '' })
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const save = useSave(
    () => (mode === 'restock'
      ? post(`/api/admin/medicines/${med.id}/restock`, { packs: Number(form.packs), note: form.note || null, expiry_date: form.expiry_date || null })
      : post(`/api/admin/medicines/${med.id}/adjust`, { change: Number(form.change), note: form.note })),
    onClose, mode === 'restock' ? 'Stock added' : 'Stock adjusted')
  return (
    <Modal open onClose={onClose} title={`${mode === 'restock' ? 'Restock' : 'Adjust'} · ${med.name}`}>
      <p className="mb-3 text-sm text-slate-500">Current stock: <b>{med.stock}</b> packs</p>
      {mode === 'restock' ? (
        <>
          <Field label="Packs received"><input className="input" type="number" min="1" value={form.packs} onChange={set('packs')} /></Field>
          <Field label="New batch expiry (optional)"><input className="input" type="date" value={form.expiry_date} onChange={set('expiry_date')} /></Field>
        </>
      ) : (
        <Field label="Change (+ or −)"><input className="input" type="number" value={form.change} onChange={set('change')} placeholder="-3" /></Field>
      )}
      <Field label={mode === 'restock' ? 'Note (invoice no.)' : 'Reason (required)'}><input className="input" value={form.note} onChange={set('note')} /></Field>
      <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Close</button><button className="btn-primary" disabled={save.isPending} onClick={() => save.mutate()}>Save</button></div>
    </Modal>
  )
}

function MedicineModal({ med, onClose }) {
  const editing = !!med
  const [form, setForm] = useState(med ? { unit_price: med.unit_price, mrp: med.mrp || '', gst_rate: med.gst_rate, reorder_level: med.reorder_level, is_active: med.is_active, aliases: '' }
    : { sku: '', name: '', generic_name: '', strength: '', form: 'TABLET', pack_size: '', category: 'FEVER_PAIN', unit_price: '', mrp: '', gst_rate: '5', reorder_level: '100', aliases: '' })
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))
  const aliases = form.aliases.split(',').map((a) => a.trim()).filter(Boolean)
  const save = useSave(() => {
    if (editing) {
      const { aliases: _, ...rest } = form
      return patch(`/api/admin/medicines/${med.id}`, { ...rest, mrp: rest.mrp || null, reorder_level: Number(rest.reorder_level), add_aliases: aliases })
    }
    const { aliases: _, ...rest } = form
    return post('/api/admin/medicines', { ...rest, mrp: rest.mrp || null, strength: rest.strength || null, pack_size: rest.pack_size || null, reorder_level: Number(rest.reorder_level), aliases })
  }, onClose, editing ? 'Medicine updated' : 'Medicine added (stock 0, restock it next)')
  const input = (k, label, type = 'text') => <Field label={label}><input className="input" type={type} value={form[k]} onChange={set(k)} /></Field>
  return (
    <Modal open onClose={onClose} title={editing ? `Edit · ${med.name}` : 'Add medicine'}>
      <div className="grid max-h-[65vh] grid-cols-1 gap-x-3 overflow-y-auto sm:grid-cols-2">
        {!editing && <>{input('sku', 'SKU (e.g. CET10-10)')}{input('name', 'Name')}{input('generic_name', 'Generic name')}{input('strength', 'Strength')}
          <Field label="Form"><select className="input" value={form.form} onChange={set('form')}>{FORMS.map((f) => <option key={f}>{f}</option>)}</select></Field>
          <Field label="Category"><select className="input" value={form.category} onChange={set('category')}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></Field>
          {input('pack_size', 'Pack size')}</>}
        {input('unit_price', 'Price to retailer ₹', 'number')}{input('mrp', 'MRP ₹', 'number')}{input('gst_rate', 'GST %', 'number')}{input('reorder_level', 'Reorder level', 'number')}
        <div className="col-span-2">{input('aliases', editing ? 'Add aliases (comma separated)' : 'Aliases / brand names (comma separated)')}</div>
        {editing && <label className="col-span-2 mb-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_active} onChange={set('is_active')} /> Active (orderable)</label>}
      </div>
      <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Close</button><button className="btn-primary" disabled={save.isPending} onClick={() => save.mutate()}>Save</button></div>
    </Modal>
  )
}

function MedicineDrawer({ id, onClose }) {
  const { data: m } = useQuery({ queryKey: ['medicines', 'detail', id], queryFn: () => get(`/api/admin/medicines/${id}`) })
  return (
    <Drawer open onClose={onClose} title={m ? <span>{m.name} <StatusBadge value={m.status} /></span> : 'Loading…'}>
      {m && (
        <div className="space-y-4 text-sm">
          <div className="grid grid-cols-2 gap-2 text-slate-600">
            <div>SKU: <b>{m.sku}</b></div><div>Category: {m.category}</div>
            <div>Stock: <b>{m.stock}</b> (reorder at {m.reorder_level})</div><div>Expiry: {formatDate(m.expiry_date)}</div>
            <div>Price: {formatINR(m.unit_price)} · MRP {formatINR(m.mrp)}</div><div>GST {Number(m.gst_rate)}% · {m.pack_size}</div>
          </div>
          <div><b>Composition:</b> {m.ingredients.map((i) => `${i.name} ${i.strength}`).join(' + ') || '—'}</div>
          <div><b>Aliases:</b> {m.aliases.join(', ')}</div>
          <div>
            <div className="mb-1 font-semibold">Stock movements (latest 50)</div>
            <table className="w-full"><tbody>
              {m.movements.map((mv) => (
                <tr key={mv.id} className="border-t border-slate-100">
                  <td className="py-1 text-xs text-slate-500">{formatDateTime(mv.created_at)}</td>
                  <td className={`text-right font-mono ${mv.change > 0 ? 'text-emerald-700' : 'text-rose-600'}`}>{mv.change > 0 ? '+' : ''}{mv.change}</td>
                  <td className="pl-3 text-xs">{mv.reason.replaceAll('_', ' ')}{mv.note ? ` · ${mv.note}` : ''}</td>
                </tr>
              ))}
            </tbody></table>
          </div>
        </div>
      )}
    </Drawer>
  )
}

export default function Stock() {
  const [filters, setFilters] = useState({ category: '', status: '', q: '' })
  const [offset, setOffset] = useState(0)
  const [modal, setModal] = useState(null) // {kind, med}
  const [detail, setDetail] = useState(null)
  const params = Object.fromEntries(Object.entries({ ...filters, limit: LIMIT, offset }).filter(([, v]) => v !== ''))
  const { data } = useQuery({ queryKey: ['medicines', 'list', params], queryFn: () => get('/api/admin/medicines', params), placeholderData: (p) => p })
  const { data: alerts = [] } = useQuery({ queryKey: ['medicines', 'alerts'], queryFn: () => get('/api/admin/stock/alerts') })
  const count = (s) => alerts.filter((a) => a.issues.includes(s)).length
  const set = (k) => (e) => { setFilters((f) => ({ ...f, [k]: e.target.value })); setOffset(0) }
  const stop = (fn) => (e) => { e.stopPropagation(); fn() }

  return (
    <div>
      <PageHeader title="Stock"><button className="btn-primary" onClick={() => setModal({ kind: 'new' })}>+ Add medicine</button></PageHeader>
      <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <KpiCard label="Out of stock" value={count('OUT')} tone={count('OUT') ? 'rose' : 'slate'} />
        <KpiCard label="Low stock" value={count('LOW')} tone={count('LOW') ? 'amber' : 'slate'} />
        <KpiCard label="Expiring ≤ 30 days" value={count('EXPIRING')} tone={count('EXPIRING') ? 'amber' : 'slate'} />
        <KpiCard label="Expired" value={count('EXPIRED')} tone={count('EXPIRED') ? 'rose' : 'slate'} />
      </div>
      <div className="mb-3 grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
        <input className="input col-span-2 sm:max-w-64" placeholder="Search name, SKU, generic" value={filters.q} onChange={set('q')} />
        <select className="input sm:max-w-44" value={filters.category} onChange={set('category')}><option value="">All categories</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select>
        <select className="input sm:max-w-40" value={filters.status} onChange={set('status')}><option value="">All statuses</option>{['OK', 'LOW', 'OUT', 'EXPIRING', 'EXPIRED'].map((s) => <option key={s}>{s}</option>)}</select>
      </div>
      <DataTable rows={data?.items} total={data?.total} limit={LIMIT} offset={offset} onPage={setOffset} onRowClick={(r) => setDetail(r.id)}
        columns={[
          { key: 'name', label: 'Medicine', render: (r) => <div><div className="font-medium">{r.name}</div><div className="text-xs text-slate-400">{r.sku} · {r.category}</div></div> },
          { key: 'stock', label: 'Stock', className: 'text-right', render: (r) => <span>{r.stock} <span className="text-xs text-slate-400">/ {r.reorder_level}</span></span> },
          { key: 'status', label: 'Status', render: (r) => <StatusBadge value={r.status} /> },
          { key: 'unit_price', label: 'Price', className: 'text-right', render: (r) => formatINR(r.unit_price), sort: (r) => Number(r.unit_price) },
          { key: 'expiry_date', label: 'Expiry', render: (r) => formatDate(r.expiry_date) },
          { key: 'actions', label: '', render: (r) => (
            <div className="flex justify-end gap-1">
              <button className="btn-ghost" onClick={stop(() => setModal({ kind: 'restock', med: r }))}>+ Restock</button>
              <button className="btn-ghost" onClick={stop(() => setModal({ kind: 'adjust', med: r }))}>± Adjust</button>
              <button className="btn-ghost" onClick={stop(() => setModal({ kind: 'edit', med: r }))}>Edit</button>
            </div>) },
        ]}
      />
      {modal?.kind === 'restock' && <StockModal med={modal.med} mode="restock" onClose={() => setModal(null)} />}
      {modal?.kind === 'adjust' && <StockModal med={modal.med} mode="adjust" onClose={() => setModal(null)} />}
      {modal?.kind === 'edit' && <MedicineModal med={modal.med} onClose={() => setModal(null)} />}
      {modal?.kind === 'new' && <MedicineModal onClose={() => setModal(null)} />}
      {detail && <MedicineDrawer id={detail} onClose={() => setDetail(null)} />}
    </div>
  )
}
