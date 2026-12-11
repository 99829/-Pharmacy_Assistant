import { useQueryClient } from '@tanstack/react-query'
import { NavLink, Outlet } from 'react-router'
import { useAuth } from './auth'
import { useToast } from './components/ui'
import { formatINR } from './format'
import { useLiveEvents } from './hooks/useLiveEvents'

const NAV = [
  ['/', '📦', 'Orders'],
  ['/simulator', '💬', 'Chat Simulator'],
  ['/stock', '💊', 'Stock'],
  ['/customers', '🏪', 'Customers'],
  ['/knowledge', '📚', 'Knowledge Base'],
  ['/settings', '⚙️', 'Settings'],
]

export default function Layout() {
  const { user, logout } = useAuth()
  const toast = useToast()
  const qc = useQueryClient()

  // One live connection for the whole dashboard: refresh data + toast on events.
  const live = useLiveEvents((e) => {
    if (e.type.startsWith('order.')) qc.invalidateQueries({ queryKey: ['orders'] })
    if (e.type.startsWith('order.') || e.type === 'stock.low') qc.invalidateQueries({ queryKey: ['medicines'] })
    if (e.type === 'order.created' && e.status !== 'ON_HOLD') toast(`🛒 New order ${e.order_number} from ${e.pharmacy_name} · ${formatINR(e.total)}`, 'success')
    if (e.type === 'order.flagged') toast(`⚠️ ${e.order_number} needs review: ${e.hold_reason}`, 'warn')
    if (e.type === 'stock.low') toast(`📉 Low stock: ${e.name} (${e.stock} left)`, 'warn')
  })

  return (
    <div className="flex min-h-screen">
      <aside className="flex w-56 shrink-0 flex-col bg-slate-900 text-slate-200">
        <div className="px-5 py-5 text-lg font-bold text-white">💊 PharmaOrder AI</div>
        <nav className="flex-1 space-y-1 px-3">
          {NAV.map(([to, icon, label]) => (
            <NavLink key={to} to={to} end={to === '/'}
              className={({ isActive }) => `block rounded-md px-3 py-2 text-sm ${isActive ? 'bg-emerald-600 text-white' : 'hover:bg-slate-800'}`}>
              {icon} {label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-slate-800 p-4 text-xs">
          <div className="mb-1 flex items-center gap-2">
            <span className={`h-2 w-2 rounded-full ${live ? 'bg-emerald-400' : 'bg-slate-500'}`} />
            {live ? 'Live' : 'Connecting…'}
          </div>
          <div className="font-medium text-white">{user?.name}</div>
          <div className="text-slate-400">{user?.role}</div>
          <button onClick={logout} className="mt-2 text-slate-300 underline hover:text-white">Log out</button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-6"><Outlet /></main>
    </div>
  )
}
