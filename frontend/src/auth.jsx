import { createContext, useContext, useEffect, useState } from 'react'
import { Navigate } from 'react-router'
import { get, post } from './api'

const AuthContext = createContext(null)
export const useAuth = () => useContext(AuthContext)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(!!localStorage.getItem('token'))

  useEffect(() => {
    if (!localStorage.getItem('token')) return
    get('/api/auth/me').then(setUser).catch(() => localStorage.removeItem('token')).finally(() => setLoading(false))
  }, [])

  const login = async (email, password) => {
    const data = await post('/api/auth/login', { email, password })
    localStorage.setItem('token', data.access_token)
    setUser(data.user)
  }
  const logout = () => {
    localStorage.removeItem('token')
    setUser(null)
  }
  return <AuthContext.Provider value={{ user, loading, login, logout }}>{children}</AuthContext.Provider>
}

export function RequireAuth({ children }) {
  const { user, loading } = useAuth()
  if (loading) return <div className="p-10 text-slate-400">Loading…</div>
  return user ? children : <Navigate to="/login" replace />
}
