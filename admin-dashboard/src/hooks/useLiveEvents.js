import { useSocket } from './useSocket'

/** Live dashboard events from /ws/admin (self-healing socket, see useSocket). */
export function useLiveEvents(onEvent) {
  const token = localStorage.getItem('token') || ''
  return useSocket(`/ws/admin?token=${token}`, { onMessage: onEvent })
}
