import { createContext, useCallback, useContext, useState } from 'react'

const STATUS_STYLES = {
  PLACED: 'bg-sky-100 text-sky-800',
  ON_HOLD: 'bg-amber-100 text-amber-800',
  DISPATCHED: 'bg-indigo-100 text-indigo-800',
  DELIVERED: 'bg-emerald-100 text-emerald-800',
  CANCELLED: 'bg-slate-200 text-slate-600',
  OK: 'bg-emerald-100 text-emerald-800',
  LOW: 'bg-amber-100 text-amber-800',
  OUT: 'bg-rose-100 text-rose-800',
  EXPIRING: 'bg-orange-100 text-orange-800',
  EXPIRED: 'bg-rose-200 text-rose-900',
  GOLD: 'bg-yellow-100 text-yellow-800',
  SILVER: 'bg-slate-200 text-slate-700',
  STANDARD: 'bg-slate-100 text-slate-600',
}

export function StatusBadge({ value }) {
  if (!value) return null
  return (
    <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${STATUS_STYLES[value] || 'bg-slate-100'}`}>
      {value.replace('_', ' ')}
    </span>
  )
}

export function KpiCard({ label, value, hint, tone = 'slate' }) {
  const tones = { slate: 'text-slate-900', amber: 'text-amber-600', emerald: 'text-emerald-700', rose: 'text-rose-600' }
  return (
    <div className="card p-4">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className={`mt-1 text-2xl font-bold ${tones[tone]}`}>{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  )
}

export function Drawer({ open, onClose, title, children, width = 'max-w-2xl' }) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/30" onClick={onClose}>
      <div className={`h-full w-full ${width} overflow-y-auto bg-white p-4 shadow-xl sm:p-6`} onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button className="btn-ghost" onClick={onClose}>✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}

export function Modal({ open, onClose, title, children }) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4" onClick={onClose}>
      <div className="card max-h-[90dvh] w-full max-w-md overflow-y-auto p-4 sm:p-6" onClick={(e) => e.stopPropagation()}>
        <h2 className="mb-4 text-lg font-semibold">{title}</h2>
        {children}
      </div>
    </div>
  )
}

export function Field({ label, children }) {
  return (
    <label className="mb-3 block text-sm">
      <span className="mb-1 block font-medium text-slate-600">{label}</span>
      {children}
    </label>
  )
}

/** columns: [{key, label, render?, sort?: (row) => value, className?}] */
export function DataTable({ columns, rows, onRowClick, total, limit, offset, onPage, empty = 'Nothing here yet' }) {
  const [sort, setSort] = useState(null)
  let shown = rows || []
  if (sort) {
    const col = columns.find((c) => c.key === sort.key)
    const val = col.sort || ((r) => r[col.key])
    shown = [...shown].sort((a, b) => (val(a) > val(b) ? 1 : val(a) < val(b) ? -1 : 0) * (sort.dir === 'asc' ? 1 : -1))
  }
  const toggle = (key) => setSort((s) => (s?.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' }))
  return (
    <div className="card overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
            <tr>
              {columns.map((c) => (
                <th key={c.key} className={`cursor-pointer select-none px-4 py-2 ${c.className || ''}`} onClick={() => toggle(c.key)}>
                  {c.label}
                  {sort?.key === c.key ? (sort.dir === 'asc' ? ' ▲' : ' ▼') : ''}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, i) => (
              <tr key={row.id ?? i} onClick={() => onRowClick?.(row)} className={`border-t border-slate-100 ${onRowClick ? 'cursor-pointer hover:bg-emerald-50/50' : ''}`}>
                {columns.map((c) => (
                  <td key={c.key} className={`px-4 py-2 ${c.className || ''}`}>{c.render ? c.render(row) : row[c.key]}</td>
                ))}
              </tr>
            ))}
            {!shown.length && (
              <tr><td colSpan={columns.length} className="px-4 py-8 text-center text-slate-400">{empty}</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {onPage && total > limit && (
        <div className="flex items-center justify-between border-t border-slate-100 px-4 py-2 text-sm text-slate-500">
          <span>{offset + 1}–{Math.min(offset + limit, total)} of {total}</span>
          <div className="flex gap-2">
            <button className="btn-ghost" disabled={offset === 0} onClick={() => onPage(Math.max(0, offset - limit))}>‹ Prev</button>
            <button className="btn-ghost" disabled={offset + limit >= total} onClick={() => onPage(offset + limit)}>Next ›</button>
          </div>
        </div>
      )}
    </div>
  )
}

// ---- toasts ---------------------------------------------------------------
const ToastContext = createContext(() => {})
export const useToast = () => useContext(ToastContext)

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])
  const toast = useCallback((text, tone = 'info') => {
    const id = Math.random()
    setToasts((t) => [...t, { id, text, tone }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5000)
  }, [])
  const tones = { info: 'bg-slate-800', success: 'bg-emerald-600', warn: 'bg-amber-500', error: 'bg-rose-600' }
  return (
    <ToastContext.Provider value={toast}>
      {children}
      <div className="fixed inset-x-3 top-16 z-50 flex flex-col gap-2 sm:inset-x-auto sm:top-auto sm:bottom-4 sm:right-4">
        {toasts.map((t) => (
          <div key={t.id} className={`max-w-sm rounded-lg px-4 py-3 text-sm text-white shadow-lg ${tones[t.tone]}`}>{t.text}</div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export const PageHeader = ({ title, children }) => (
  <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
    <h1 className="text-xl font-bold sm:text-2xl">{title}</h1>
    <div className="flex flex-wrap items-center gap-2">{children}</div>
  </div>
)
