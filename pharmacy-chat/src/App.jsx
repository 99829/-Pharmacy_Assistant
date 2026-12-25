import { useCallback, useEffect, useRef, useState } from 'react'
import { ADMIN_URL, api, errorMessage, formatTime, session } from './api'
import { useSocket } from './useSocket'

/**
 * PharmaOrder Chat: the pharmacy's app (in real life this would be WhatsApp).
 * Talks only to the pharmacy API and shows only this pharmacy's own conversation.
 */
const CHIPS = ['hi', 'need 20 dolo 650 and 5 azee 500', 'haan', 'make dolo 30', 'where is my order', 'azee hai kya?', 'pan 40 rate?', 'azee side effects?', 'cancel']
const REPLY_TIMEOUT_MS = 90_000 // free server can take ~50 s to wake up

const getJson = (url) => api.get(url).then((r) => r.data)

/** WhatsApp-ish formatting: *bold* and line breaks. */
const Bubble = ({ text }) => (
  <>{text.split('\n').map((line, i) => (
    <div key={i} className="min-h-[1em]">{line.split(/(\*[^*]+\*)/g).map((p, j) => (p.startsWith('*') && p.endsWith('*') ? <b key={j}>{p.slice(1, -1)}</b> : p))}</div>
  ))}</>
)

function Login({ onLogin }) {
  const [phone, setPhone] = useState('')
  const [demo, setDemo] = useState([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { getJson('/api/pharmacy/demo-accounts').then(setDemo).catch(() => {}) }, [])

  const login = async (number) => {
    setBusy(true); setError('')
    try {
      const { data } = await api.post('/api/pharmacy/login', { phone: number })
      session.save(data.access_token, data.pharmacy)
      onLogin(data.pharmacy)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-dvh items-center justify-center bg-gradient-to-br from-emerald-600 to-emerald-800 p-4">
      <div className="card w-full max-w-sm p-6 sm:p-8">
        <div className="text-3xl">💬</div>
        <h1 className="mt-2 text-xl font-bold">PharmaOrder Chat</h1>
        <p className="mb-5 text-sm text-slate-500">Order medicines from your distributor by chat, in English or Hinglish.</p>
        <form onSubmit={(e) => { e.preventDefault(); login(phone) }} className="space-y-3">
          <input className="input" inputMode="tel" autoComplete="tel" placeholder="Your registered WhatsApp number" value={phone} onChange={(e) => setPhone(e.target.value)} />
          {error && <p className="text-sm text-rose-600">{error}</p>}
          <button className="btn-primary w-full" disabled={busy || phone.replace(/\D/g, '').length < 10}>{busy ? 'Opening…' : 'Continue'}</button>
        </form>
        <p className="mt-2 text-xs text-slate-400">Demo: no OTP. A real app would verify your number by OTP.</p>
        {demo.length > 0 && (
          <div className="mt-5 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
            <div className="mb-1 font-semibold">Try as a demo pharmacy</div>
            {demo.map((p) => (
              <button key={p.phone} type="button" disabled={busy} onClick={() => login(p.phone)} className="block w-full py-0.5 text-left hover:text-emerald-700">
                {p.name} <span className="text-slate-400">({p.tier}) · {p.phone}</span>
              </button>
            ))}
          </div>
        )}
        <p className="mt-5 text-center text-xs text-slate-400">
          Free-tier demo: the first message can take up to a minute while the server wakes up.
        </p>
        <p className="mt-2 text-center text-xs text-slate-400">Distributor staff? <a href={ADMIN_URL} className="text-emerald-700 underline">Open the dashboard</a></p>
      </div>
    </div>
  )
}

function Chat({ pharmacy, onLogout }) {
  const [messages, setMessages] = useState([])
  const [text, setText] = useState('')
  const [waiting, setWaiting] = useState(null) // { outs, at } while a reply is pending
  const [error, setError] = useState('')
  const bottom = useRef(null)

  const loadHistory = useCallback(() => getJson('/api/pharmacy/messages').then((d) => { setMessages(d.messages); return d }), [])
  useEffect(() => { loadHistory().catch(() => {}) }, [loadHistory])

  const online = useSocket(`/ws/pharmacy?token=${session.token()}`, {
    onOpen: () => loadHistory().catch(() => {}), // catch up on anything missed while offline
    onMessage: (msg) => { setWaiting(null); setMessages((list) => [...list, msg]) },
  })

  // Safety net: if the socket missed the reply (common on phones), pick it up from history.
  useEffect(() => {
    if (!waiting) return undefined
    const id = setInterval(async () => {
      try {
        const d = await getJson('/api/pharmacy/messages')
        if (d.messages.filter((m) => m.direction === 'OUT').length > waiting.outs) {
          setMessages(d.messages); setWaiting(null)
        } else if (Date.now() - waiting.at > REPLY_TIMEOUT_MS) {
          setWaiting(null); setError('No reply yet. The server may still be waking up; please try again in a moment.')
        }
      } catch { /* keep trying until the timeout */ }
    }, 3000)
    return () => clearInterval(id)
  }, [waiting])

  // braces matter: new Chrome returns a Promise from scrollIntoView, and React would call it as cleanup
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages, waiting])

  const send = async (t) => {
    const body = (t ?? text).trim()
    if (!body || waiting) return
    setText(''); setError('')
    setWaiting({ outs: messages.filter((m) => m.direction === 'OUT').length, at: Date.now() })
    setMessages((list) => [...list, { direction: 'IN', text: body, created_at: new Date().toISOString() }])
    try {
      await api.post('/api/pharmacy/send', { text: body })
    } catch (e) {
      setWaiting(null); setError(errorMessage(e))
    }
  }

  return (
    <div className="mx-auto flex h-dvh max-w-2xl flex-col bg-white sm:border-x">
      <header className="flex items-center gap-3 bg-emerald-700 px-4 py-3 text-white">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white/20">💊</div>
        <div className="min-w-0 flex-1">
          <div className="truncate font-semibold">Distributor Orders</div>
          <div className="flex items-center gap-1 text-xs opacity-90">
            <span className={`h-2 w-2 rounded-full ${online ? 'bg-emerald-300' : 'animate-pulse bg-amber-300'}`} />
            <span className="truncate">{online ? `online · ${pharmacy.name}` : 'connecting…'}</span>
          </div>
        </div>
        <button onClick={onLogout} className="shrink-0 rounded bg-emerald-800 px-2 py-1 text-xs">Log out</button>
      </header>

      <div className="flex-1 space-y-2 overflow-y-auto bg-[#efeae2] p-3 sm:p-4">
        {messages.length === 0 && !waiting && (
          <div className="mx-auto mt-6 max-w-xs rounded-lg bg-white/80 p-3 text-center text-xs text-slate-500 shadow-sm">
            Say <b>hi</b>, or type an order like <i>"need 20 dolo 650"</i>. English or Hinglish both work.
          </div>
        )}
        {messages.map((m, i) => (
          <div key={m.id ?? `tmp-${i}`} className={`flex ${m.direction === 'IN' ? 'justify-end' : 'justify-start'}`}>
            <div className={`max-w-[85%] break-words rounded-lg px-3 py-2 text-sm shadow-sm sm:max-w-[75%] ${m.direction === 'IN' ? 'bg-[#d9fdd3]' : 'bg-white'}`}>
              <Bubble text={m.text} />
              <div className="mt-1 text-right text-[10px] text-slate-400">{formatTime(m.created_at)}{m.direction === 'IN' ? ' ✓✓' : ''}</div>
            </div>
          </div>
        ))}
        {waiting && <div className="w-16 rounded-lg bg-white px-3 py-2 text-sm text-slate-400 shadow-sm">typing…</div>}
        <div ref={bottom} />
      </div>

      {/* one swipeable row of quick replies, so they don't eat the chat on small screens */}
      <div className="flex gap-1 overflow-x-auto border-t bg-white px-3 pt-2 [scrollbar-width:none]">
        {CHIPS.map((c) => <button key={c} onClick={() => send(c)} disabled={!!waiting} className="shrink-0 whitespace-nowrap rounded-full border border-emerald-300 px-2 py-1 text-xs text-emerald-800 hover:bg-emerald-50 disabled:opacity-50">{c}</button>)}
      </div>
      {error && <div className="px-3 pt-1 text-xs text-rose-600">{error}</div>}
      <form className="flex gap-2 bg-white p-3" onSubmit={(e) => { e.preventDefault(); send() }}>
        <input className="input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message…" enterKeyHint="send" />
        <button className="btn-primary shrink-0" disabled={!!waiting || !text.trim()}>Send</button>
      </form>
    </div>
  )
}

export default function App() {
  const [pharmacy, setPharmacy] = useState(() => (session.token() ? session.pharmacy() : null))
  const logout = () => { session.clear(); setPharmacy(null) }
  return pharmacy ? <Chat pharmacy={pharmacy} onLogout={logout} /> : <Login onLogin={setPharmacy} />
}
