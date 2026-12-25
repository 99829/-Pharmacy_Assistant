import { useState } from 'react'
import { Navigate, useNavigate } from 'react-router'
import { CHAT_URL, errorMessage } from '../api'
import { useAuth } from '../auth'

const DEMO = [
  ['admin@demo.com', 'Admin@12345', 'Admin'],
  ['staff@demo.com', 'Staff@12345', 'Staff'],
]

export default function Login() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState(DEMO[0][0])
  const [password, setPassword] = useState(DEMO[0][1])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  if (user) return <Navigate to="/" replace />

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await login(email, password)
      navigate('/')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-emerald-50 to-slate-100 p-4">
      <div className="card w-full max-w-sm p-8">
        <h1 className="text-2xl font-bold">💊 PharmaOrder AI</h1>
        <p className="mb-6 text-sm text-slate-500">Distributor dashboard · staff only</p>
        <form onSubmit={submit} className="space-y-3">
          <input className="input" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" autoComplete="username" />
          <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password" autoComplete="current-password" />
          {error && <p className="text-sm text-rose-600">{error}</p>}
          <button className="btn-primary w-full justify-center" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        </form>
        <div className="mt-6 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
          <div className="mb-1 font-semibold">Demo logins (click to fill)</div>
          {DEMO.map(([e, p, role]) => (
            <button key={e} type="button" onClick={() => { setEmail(e); setPassword(p) }} className="block hover:text-emerald-700">
              {role}: {e} / {p}
            </button>
          ))}
        </div>
        <a href={CHAT_URL} className="mt-4 block rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-center text-sm text-emerald-800 hover:bg-emerald-100">
          🏪 Are you a pharmacy? <b>Open the ordering chat →</b>
        </a>
        <p className="mt-3 text-center text-xs text-slate-400">
          Free-tier demo: the first sign-in can take up to a minute while the server wakes up.
        </p>
      </div>
    </div>
  )
}
