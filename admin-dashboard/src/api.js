import axios from 'axios'

export const API_URL = import.meta.env.VITE_API_URL || ''
export const WS_URL = (API_URL || window.location.origin).replace(/^http/, 'ws')
// The pharmacy chat is a separate app with its own URL.
export const CHAT_URL = import.meta.env.VITE_CHAT_URL || 'http://localhost:5174'

export const api = axios.create({ baseURL: API_URL })

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

api.interceptors.response.use(
  (r) => r,
  (error) => {
    if (error.response?.status === 401 && !error.config.url.includes('/auth/login')) {
      localStorage.removeItem('token')
      window.location.assign('/login')
    }
    return Promise.reject(error)
  },
)

/** The backend's error shape: {error: {code, message, details}} */
export const errorMessage = (e) =>
  e?.response?.data?.error?.message || e?.message || 'Something went wrong'

export const get = (url, params) => api.get(url, { params }).then((r) => r.data)
export const post = (url, body) => api.post(url, body).then((r) => r.data)
export const patch = (url, body) => api.patch(url, body).then((r) => r.data)
export const put = (url, body) => api.put(url, body).then((r) => r.data)

