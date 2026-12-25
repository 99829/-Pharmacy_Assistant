import { useEffect, useRef } from 'react'
import { formatTime } from '../format'

/** WhatsApp-ish formatting: *bold* and line breaks. */
export const Bubble = ({ text }) => (
  <>{text.split('\n').map((line, i) => (
    <div key={i} className="min-h-[1em]">{line.split(/(\*[^*]+\*)/g).map((p, j) => (p.startsWith('*') && p.endsWith('*') ? <b key={j}>{p.slice(1, -1)}</b> : p))}</div>
  ))}</>
)

/**
 * The chat area. `mine` is the side that sends: 'IN' for the pharmacy app (its own messages on the right),
 * same for staff (pharmacy on the right, bot on the left) so both views read the same way.
 */
export function ChatMessages({ messages, waiting, onSelect, empty }) {
  const bottom = useRef(null)
  // braces matter: new Chrome returns a Promise from scrollIntoView, and React would call it as cleanup
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages, waiting])
  return (
    <div className="flex-1 space-y-2 overflow-y-auto bg-[#efeae2] p-3 sm:p-4">
      {messages.length === 0 && !waiting && empty}
      {messages.map((m, i) => (
        <div key={m.id ?? `tmp-${i}`} className={`flex ${m.direction === 'IN' ? 'justify-end' : 'justify-start'}`}>
          <div onClick={() => onSelect && m.trace && onSelect(m)}
            className={`max-w-[85%] break-words rounded-lg px-3 py-2 text-sm shadow-sm sm:max-w-[75%] ${m.direction === 'IN' ? 'bg-[#d9fdd3]' : 'bg-white'} ${onSelect && m.trace ? 'cursor-pointer' : ''}`}>
            <Bubble text={m.text} />
            <div className="mt-1 text-right text-[10px] text-slate-400">{formatTime(m.created_at)}{m.direction === 'IN' ? ' ✓✓' : ''}</div>
          </div>
        </div>
      ))}
      {waiting && <div className="w-16 rounded-lg bg-white px-3 py-2 text-sm text-slate-400 shadow-sm">typing…</div>}
      <div ref={bottom} />
    </div>
  )
}

/** Staff-only: what the agent did for one reply (nodes, timings, intent, tokens). */
export function Trace({ message }) {
  if (!message) return <p className="text-sm text-slate-400">Pick a bot reply to see what the agent did.</p>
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
