import { useEffect, useRef, useState } from 'react'
import { WS_URL } from '../api'

/** Live dashboard events from /ws/admin. Reconnects with backoff (1s, 2s, 4s … max 30s). */
export function useLiveEvents(onEvent) {
  const handler = useRef(onEvent)
  handler.current = onEvent
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    let ws
    let retry = 0
    let timer
    let stopped = false
    const open = () => {
      ws = new WebSocket(`${WS_URL}/ws/admin?token=${localStorage.getItem('token') || ''}`)
      ws.onopen = () => { retry = 0; setConnected(true) }
      ws.onmessage = (m) => handler.current?.(JSON.parse(m.data))
      ws.onclose = () => {
        setConnected(false)
        if (!stopped) timer = setTimeout(open, Math.min(30000, 1000 * 2 ** retry++))
      }
    }
    open()
    return () => { stopped = true; clearTimeout(timer); ws?.close() }
  }, [])
  return connected
}
