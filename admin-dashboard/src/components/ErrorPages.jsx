import { Component } from 'react'
import { Link } from 'react-router'

function Friendly({ emoji, title, text, action }) {
  return (
    <div className="flex min-h-[60vh] items-center justify-center p-6">
      <div className="card max-w-md p-8 text-center">
        <div className="text-4xl">{emoji}</div>
        <h1 className="mt-3 text-xl font-bold">{title}</h1>
        <p className="mt-2 text-sm text-slate-500">{text}</p>
        <div className="mt-5">{action}</div>
      </div>
    </div>
  )
}

/** Catches render crashes so a bug shows a friendly card instead of a blank page. */
export class ErrorBoundary extends Component {
  state = { error: null }
  static getDerivedStateFromError(error) { return { error } }
  componentDidCatch(error, info) { console.error(error, info) }
  render() {
    if (!this.state.error) return this.props.children
    return (
      <Friendly emoji="😵" title="Something went wrong"
        text="This page hit an unexpected error. Reloading usually fixes it."
        action={<button className="btn-primary" onClick={() => window.location.reload()}>Reload</button>} />
    )
  }
}

export function NotFound() {
  return (
    <Friendly emoji="🧭" title="Page not found" text="That page doesn't exist."
      action={<Link className="btn-primary" to="/">Back to orders</Link>} />
  )
}
