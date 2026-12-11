import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'
import { WS_URL, errorMessage, get, post } from '../api'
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

export default function Simulator() {
  const [params, setParams] = useSearchParams()
  const { data: pharmacies = [] } = useQuery({ queryKey: ['sim-pharmacies'], queryFn: () => get('/api/simulator/pharmacies') })
  const phone = params.get('phone') || pharmacies[0]?.phone
  const pharmacy = pharmacies.find((p) => p.phone === phone)
  const [messages, setMessages] = useState([])
  const [state, setState] = useState('IDLE')
  const [text, setText] = useState('')
  const [typing, setTyping] = useState(false)
  const [error, setError] = useState('')
  const [selectedTrace, setSelectedTrace] = useState(null)
  const bottom = useRef(null)

  useEffect(() => {
    if (!phone) return
    setMessages([]); setSelectedTrace(null); setTyping(false)
    get(`/api/simulator/conversations/${phone}/messages`).then((d) => { setMessages(d.messages); setState(d.state) }).catch(() => {})
    const ws = new WebSocket(`${WS_URL}/ws/chat/${phone}`)
    ws.onmessage = (m) => {
      const msg = JSON.parse(m.data)
      setTyping(false)
      setMessages((list) => [...list, msg])
      if (msg.trace) setSelectedTrace(msg)
      get(`/api/simulator/conversations/${phone}/messages`, { limit: 1 }).then((d) => setState(d.state)).catch(() => {})
    }
    return () => ws.close()
  }, [phone])

  useEffect(() => bottom.current?.scrollIntoView({ behavior: 'smooth' }), [messages, typing])

  const send = async (t) => {
    const body = (t ?? text).trim()
    if (!body || !phone) return
    setText(''); setError('')
    setMessages((list) => [...list, { direction: 'IN', text: body, created_at: new Date().toISOString() }])
    setTyping(true)
    try {
      await post('/api/simulator/send', { phone, text: body })
    } catch (e) {
      setTyping(false); setError(errorMessage(e))
    }
  }
  const lastTrace = selectedTrace || [...messages].reverse().find((m) => m.trace)

  return (
    <div className="grid grid-cols-1 gap-4 lg:h-[calc(100vh-3rem)] lg:grid-cols-[1fr_360px]">
      <div className="card flex h-[calc(100dvh-5.5rem)] min-h-0 flex-col overflow-hidden lg:h-auto">
        <div className="flex items-center gap-3 border-b bg-emerald-700 px-4 py-3 text-white">
          <select className="min-w-0 max-w-[60%] truncate rounded bg-emerald-800 px-2 py-1 text-sm" value={phone || ''} onChange={(e) => setParams({ phone: e.target.value })}>
            {pharmacies.map((p) => <option key={p.phone} value={p.phone}>{p.name} ({p.tier}) · {p.phone}</option>)}
          </select>
          {pharmacy && <StatusBadge value={pharmacy.tier} />}
          <span className="ml-auto text-xs opacity-80">state: {state}</span>
        </div>
        <div className="flex-1 space-y-2 overflow-y-auto bg-[#efeae2] p-4">
          {messages.map((m, i) => (
            <div key={m.id ?? `tmp-${i}`} className={`flex ${m.direction === 'IN' ? 'justify-end' : 'justify-start'}`}>
              <div onClick={() => m.trace && setSelectedTrace(m)}
                className={`max-w-[75%] rounded-lg px-3 py-2 text-sm shadow-sm ${m.direction === 'IN' ? 'bg-[#d9fdd3]' : 'bg-white'} ${m.trace ? 'cursor-pointer' : ''}`}>
                <Bubble text={m.text} />
                <div className="mt-1 text-right text-[10px] text-slate-400">{formatTime(m.created_at)}{m.direction === 'IN' ? ' ✓✓' : ''}</div>
              </div>
            </div>
          ))}
          {typing && <div className="w-16 rounded-lg bg-white px-3 py-2 text-sm text-slate-400 shadow-sm">typing…</div>}
          <div ref={bottom} />
        </div>
        <div className="flex flex-wrap gap-1 border-t bg-white px-3 pt-2">
          {CHIPS.map((c) => <button key={c} onClick={() => send(c)} className="rounded-full border border-emerald-300 px-2 py-0.5 text-xs text-emerald-800 hover:bg-emerald-50">{c}</button>)}
        </div>
        {error && <div className="px-3 pt-1 text-xs text-rose-600">{error}</div>}
        <form className="flex gap-2 bg-white p-3" onSubmit={(e) => { e.preventDefault(); send() }}>
          <input className="input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message… (English or Hinglish)" />
          <button className="btn-primary">Send</button>
        </form>
      </div>
      <div className="card max-h-[70vh] min-h-0 overflow-y-auto bg-slate-900 p-4 text-slate-100 lg:max-h-none">
        <div className="mb-3 font-semibold">🔍 Agent Trace</div>
        <Trace message={lastTrace} />
      </div>
    </div>
  )
}
