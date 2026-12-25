import { useQuery } from '@tanstack/react-query'
import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'
import { CHAT_URL, get } from '../api'
import { ChatMessages, Trace } from '../components/chat'
import { StatusBadge } from '../components/ui'
import { useSocket } from '../hooks/useSocket'

/**
 * Staff view: watch any pharmacy's chat with the bot live, with the agent's trace.
 * Read-only on purpose: pharmacies chat from their own app (/chat); staff monitor.
 */
export default function Conversations() {
  const [params, setParams] = useSearchParams()
  const { data: pharmacies = [] } = useQuery({ queryKey: ['conv-pharmacies'], queryFn: () => get('/api/admin/conversations/pharmacies') })
  const phone = params.get('phone') || pharmacies[0]?.phone
  const pharmacy = pharmacies.find((p) => p.phone === phone)
  const [messages, setMessages] = useState([])
  const [state, setState] = useState('IDLE')
  const [selected, setSelected] = useState(null)
  const [showTrace, setShowTrace] = useState(false) // phones: trace is behind a button

  const loadHistory = useCallback(async () => {
    if (!phone) return
    const d = await get(`/api/admin/conversations/${phone}/messages`)
    setMessages(d.messages); setState(d.state)
  }, [phone])

  useEffect(() => { setMessages([]); setSelected(null); loadHistory().catch(() => {}) }, [loadHistory])

  const token = localStorage.getItem('token') || ''
  const online = useSocket(phone ? `/ws/admin/chat/${phone}?token=${token}` : null, {
    onOpen: () => loadHistory().catch(() => {}),
    onMessage: (msg) => {
      setMessages((list) => (msg.id && list.some((m) => m.id === msg.id) ? list : [...list, msg]))
      if (msg.trace) { setSelected(msg); loadHistory().catch(() => {}) } // reply done: refresh state
    },
  })

  const waiting = messages.length > 0 && messages[messages.length - 1].direction === 'IN'
  const trace = selected || [...messages].reverse().find((m) => m.trace)
  const pick = (m) => { setSelected(m); setShowTrace(true) }

  return (
    <div className="grid grid-cols-1 gap-4 lg:h-[calc(100vh-3rem)] lg:grid-cols-[1fr_360px]">
      <div className={`card flex h-[calc(100dvh-5rem)] min-h-0 flex-col overflow-hidden lg:h-auto ${showTrace ? 'hidden lg:flex' : ''}`}>
        <div className="flex items-center gap-2 border-b bg-slate-800 px-3 py-2 text-white">
          <select className="min-w-0 flex-1 truncate rounded bg-slate-700 px-2 py-1 text-sm lg:max-w-[55%] lg:flex-none" value={phone || ''} onChange={(e) => setParams({ phone: e.target.value })}>
            {pharmacies.map((p) => <option key={p.phone} value={p.phone}>{p.name} ({p.tier}) · {p.phone}</option>)}
          </select>
          {pharmacy && <span className="hidden sm:inline"><StatusBadge value={pharmacy.tier} /></span>}
          <span className="ml-auto flex shrink-0 items-center gap-1 text-[11px] opacity-90">
            <span className={`h-2 w-2 rounded-full ${online ? 'bg-emerald-300' : 'animate-pulse bg-amber-300'}`} />
            {online ? state : 'connecting…'}
          </span>
          <button className="shrink-0 rounded bg-slate-700 px-2 py-1 text-xs lg:hidden" onClick={() => setShowTrace(true)}>🔍 Trace</button>
        </div>
        <ChatMessages messages={messages} waiting={waiting} onSelect={pick}
          empty={<p className="mt-6 text-center text-sm text-slate-500">No messages from this pharmacy yet.</p>} />
        <div className="flex flex-wrap items-center justify-between gap-2 border-t bg-slate-50 px-3 py-2 text-xs text-slate-500">
          <span>👀 Live view. Pharmacies chat from their own app.</span>
          <a href={CHAT_URL} target="_blank" rel="noreferrer" className="btn-ghost text-xs">Open pharmacy app ↗</a>
        </div>
      </div>
      <div className={`card min-h-0 overflow-y-auto bg-slate-900 p-4 text-slate-100 ${showTrace ? 'h-[calc(100dvh-5rem)]' : 'hidden'} lg:block lg:h-auto`}>
        <div className="mb-3 flex items-center justify-between font-semibold">
          <span>🔍 Agent Trace</span>
          <button className="rounded bg-slate-700 px-2 py-1 text-xs lg:hidden" onClick={() => setShowTrace(false)}>← Back to chat</button>
        </div>
        <Trace message={trace} />
      </div>
    </div>
  )
}
