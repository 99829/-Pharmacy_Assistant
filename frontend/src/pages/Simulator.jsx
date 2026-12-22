import { useQuery } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'
import { errorMessage, get, post } from '../api'
import { useSocket } from '../hooks/useSocket'
import { StatusBadge } from '../components/ui'
import { formatTime } from '../format'

const CHIPS = ['need 20 dolo 650 and 5 azee 500', 'haan', 'make dolo 30', 'where is my order', 'azee hai kya?', 'pan 40 rate?', 'cancel', 'hi']

/** WhatsApp-ish formatting: *bold* and line breaks. */
const Bubble = ({ text }) => (
  <>{text.split('\n').map((line, i) => (
    <div key={i} className="min-h-[1em]">{line.split(/(\*[^*]+\*)/g).map((p, j) => (p.startsWith('*') && p.endsWith('*') ? <b key={j}>{p.slice(1, -1)}</b> : p))}</div>
  ))}</>
)

function Trace({ message }) {
  if (!message) return <p className="text-sm text-slate-400">Send a message to see what the agent did.</p>
  const steps = message.trace?.steps || []
  const tokens = steps.reduce((a, s) => [a[0] + (s.input_tokens || 0), a[1] + (s.output_tokens || 0)], [0, 0])
  return (
    <div className="space-y-2 text-xs">
      <div className="flex justify-between font-medium"><span>Intent: {message.intent}</span><span>{message.latency_ms} ms total</span></div>
      {steps.map((s, i) => {
        const { node, ms, ...rest } = s
        return (
          <div key={i} className="rounded-md bg-slate-800 p-2">
            <div className="flex justify-between font-mono text-emerald-300"><span>{node}</span><span>{ms} ms</span></div>
            {Object.entries(rest).map(([k, v]) => (
              <div key={k} className="break-words font-mono text-slate-300"><span className="text-slate-500">{k}: </span>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</div>
            ))}
          </div>
        )
      })}
      {(tokens[0] > 0) && <div className="text-slate-400">LLM tokens: {tokens[0]} in / {tokens[1]} out</div>}
    </div>
  )
}

const REPLY_TIMEOUT_MS = 90_000 // free server can take ~50 s to wake up

export default function Simulator() {
  const [params, setParams] = useSearchParams()
  const { data: pharmacies = [] } = useQuery({ queryKey: ['sim-pharmacies'], queryFn: () => get('/api/simulator/pharmacies') })
  const phone = params.get('phone') || pharmacies[0]?.phone
  const pharmacy = pharmacies.find((p) => p.phone === phone)
  const [messages, setMessages] = useState([])
  const [state, setState] = useState('IDLE')
  const [text, setText] = useState('')
  const [waiting, setWaiting] = useState(null) // { outs, at } while a reply is pending
  const [error, setError] = useState('')
  const [selectedTrace, setSelectedTrace] = useState(null)
  const [showTrace, setShowTrace] = useState(false) // phones: trace is behind a button
  const bottom = useRef(null)

  const loadHistory = useCallback(async () => {
    if (!phone) return null
    const d = await get(`/api/simulator/conversations/${phone}/messages`)
    setMessages(d.messages)
    setState(d.state)
    return d
  }, [phone])

  useEffect(() => {
    setMessages([]); setSelectedTrace(null); setWaiting(null); setError('')
    loadHistory().catch(() => {})
  }, [loadHistory])

  // Live replies. On every (re)connect, reload history so nothing missed while offline is lost.
  const online = useSocket(phone ? `/ws/chat/${phone}` : null, {
    onOpen: () => loadHistory().catch(() => {}),
    onMessage: (msg) => {
      setWaiting(null)
      setMessages((list) => [...list, msg])
      if (msg.trace) setSelectedTrace(msg)
      get(`/api/simulator/conversations/${phone}/messages`, { limit: 1 }).then((d) => setState(d.state)).catch(() => {})
    },
  })

  // Safety net: if the socket missed the reply (common on phones), pick it up from history.
  useEffect(() => {
    if (!waiting) return undefined
    const id = setInterval(async () => {
      try {
        const d = await get(`/api/simulator/conversations/${phone}/messages`)
        if (d.messages.filter((m) => m.direction === 'OUT').length > waiting.outs) {
          setMessages(d.messages); setState(d.state); setWaiting(null)
          const last = [...d.messages].reverse().find((m) => m.trace)
          if (last) setSelectedTrace(last)
        } else if (Date.now() - waiting.at > REPLY_TIMEOUT_MS) {
          setWaiting(null)
          setError('No reply yet — the free server may still be waking up. Your message is saved; try again in a moment.')
        }
      } catch { /* keep trying until the timeout */ }
    }, 3000)
    return () => clearInterval(id)
  }, [waiting, phone])

  // braces matter: new Chrome returns a Promise from scrollIntoView, and React would call it as cleanup
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages, waiting])

  const send = async (t) => {
    const body = (t ?? text).trim()
    if (!body || !phone || waiting) return
    setText(''); setError('')
    setWaiting({ outs: messages.filter((m) => m.direction === 'OUT').length, at: Date.now() })
    setMessages((list) => [...list, { direction: 'IN', text: body, created_at: new Date().toISOString() }])
    try {
      await post('/api/simulator/send', { phone, text: body })
    } catch (e) {
      setWaiting(null); setError(errorMessage(e))
    }
  }
  const lastTrace = selectedTrace || [...messages].reverse().find((m) => m.trace)

  return (
    <div className="grid grid-cols-1 gap-4 lg:h-[calc(100vh-3rem)] lg:grid-cols-[1fr_360px]">
      <div className={`card flex h-[calc(100dvh-5rem)] min-h-0 flex-col overflow-hidden lg:h-auto ${showTrace ? 'hidden lg:flex' : ''}`}>
        <div className="flex items-center gap-2 border-b bg-emerald-700 px-3 py-2 text-white">
          <select className="min-w-0 flex-1 truncate rounded bg-emerald-800 px-2 py-1 text-sm lg:max-w-[60%] lg:flex-none" value={phone || ''} onChange={(e) => setParams({ phone: e.target.value })}>
            {pharmacies.map((p) => <option key={p.phone} value={p.phone}>{p.name} ({p.tier}) · {p.phone}</option>)}
          </select>
          {pharmacy && <span className="hidden sm:inline"><StatusBadge value={pharmacy.tier} /></span>}
          <span className="ml-auto flex shrink-0 items-center gap-1 text-[11px] opacity-90">
            <span className={`h-2 w-2 rounded-full ${online ? 'bg-emerald-300' : 'animate-pulse bg-amber-300'}`} />
            {online ? state : 'connecting…'}
          </span>
          <button className="shrink-0 rounded bg-emerald-800 px-2 py-1 text-xs lg:hidden" onClick={() => setShowTrace(true)}>🔍 Trace</button>
        </div>
        <div className="flex-1 space-y-2 overflow-y-auto bg-[#efeae2] p-3 sm:p-4">
          {messages.map((m, i) => (
            <div key={m.id ?? `tmp-${i}`} className={`flex ${m.direction === 'IN' ? 'justify-end' : 'justify-start'}`}>
              <div onClick={() => { if (m.trace) { setSelectedTrace(m); setShowTrace(true) } }}
                className={`max-w-[85%] break-words rounded-lg px-3 py-2 text-sm shadow-sm sm:max-w-[75%] ${m.direction === 'IN' ? 'bg-[#d9fdd3]' : 'bg-white'} ${m.trace ? 'cursor-pointer' : ''}`}>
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
          <input className="input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message… (English or Hinglish)" enterKeyHint="send" />
          <button className="btn-primary shrink-0" disabled={!!waiting || !text.trim()}>Send</button>
        </form>
      </div>
      <div className={`card min-h-0 overflow-y-auto bg-slate-900 p-4 text-slate-100 ${showTrace ? 'h-[calc(100dvh-5rem)]' : 'hidden'} lg:block lg:h-auto`}>
        <div className="mb-3 flex items-center justify-between font-semibold">
          <span>🔍 Agent Trace</span>
          <button className="rounded bg-slate-700 px-2 py-1 text-xs lg:hidden" onClick={() => setShowTrace(false)}>← Back to chat</button>
        </div>
        <Trace message={lastTrace} />
      </div>
    </div>
  )
}
