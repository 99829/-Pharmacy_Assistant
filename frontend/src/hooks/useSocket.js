import { useEffect, useRef, useState } from 'react'
import { WS_URL } from '../api'

/**
 * A WebSocket that heals itself. Phones drop sockets all the time (screen lock, app switch,
 * network change, free server waking up), so:
 *  - reconnect with backoff (1s, 2s, 4s … max 15s)
 *  - reconnect at once when the tab becomes visible again or the network comes back
 *  - call onOpen on every (re)connect, so the page can reload anything it missed
 */
export function useSocket(path, { onMessage, onOpen } = {}) {
  const handlers = useRef({ onMessage, onOpen })
  handlers.current = { onMessage, onOpen }
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    if (!path) return undefined
    let ws
    let retry = 0
    let timer
    let stopped = false

    const open = () => {
      clearTimeout(timer)
      ws = new WebSocket(`${WS_URL}${path}`)
      ws.onopen = () => { retry = 0; setConnected(true); handlers.current.onOpen?.() }
      ws.onmessage = (m) => handlers.current.onMessage?.(JSON.parse(m.data))
      ws.onclose = () => {
        setConnected(false)
        if (!stopped) timer = setTimeout(open, Math.min(15000, 1000 * 2 ** retry++))
      }
    }
    const wake = () => {
      const alive = ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)
      if (document.visibilityState === 'visible' && !alive) { retry = 0; open() }
    }

    open()
    document.addEventListener('visibilitychange', wake)
    window.addEventListener('online', wake)
    return () => {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', wake)
      window.removeEventListener('online', wake)
      ws?.close()
    }
  }, [path])

  return connected
}
