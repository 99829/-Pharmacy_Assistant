import axios from 'axios'

/** The pharmacy app talks only to the pharmacy API (/api/pharmacy/*, /ws/pharmacy). */
export const API_URL = import.meta.env.VITE_API_URL || ''
export const WS_URL = (API_URL || window.location.origin).replace(/^http/, 'ws')
export const ADMIN_URL = import.meta.env.VITE_ADMIN_URL || 'http://localhost:5173'

export const session = {
  token: () => localStorage.getItem('pharmacy_token'),
  pharmacy: () => { try { return JSON.parse(localStorage.getItem('pharmacy')) } catch { return null } },
  save: (token, pharmacy) => { localStorage.setItem('pharmacy_token', token); localStorage.setItem('pharmacy', JSON.stringify(pharmacy)) },
  clear: () => { localStorage.removeItem('pharmacy_token'); localStorage.removeItem('pharmacy') },
}

export const api = axios.create({ baseURL: API_URL })
api.interceptors.request.use((config) => {
  const token = session.token()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})
api.interceptors.response.use(
  (r) => r,
  (error) => {
    if (error.response?.status === 401 && !error.config.url.includes('/login')) {
      session.clear()
      window.location.reload()
    }
    return Promise.reject(error)
  },
)

export const errorMessage = (e) => e?.response?.data?.error?.message || e?.message || 'Something went wrong'

// Backend times are naive UTC: add 'Z' so the browser shows local time.
export const formatTime = (s) => {
  if (!s) return ''
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(s) ? s : `${s}Z`)
  return d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
}
