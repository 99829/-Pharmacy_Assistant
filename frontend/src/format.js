const inrFmt = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })
const inrShort = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 })

export const formatINR = (v, short = false) => (v == null ? '—' : (short ? inrShort : inrFmt).format(Number(v)))

// Backend times are naive UTC: add 'Z' so the browser shows local time.
const asDate = (s) => new Date(/[zZ]|[+-]\d\d:\d\d$/.test(s) ? s : `${s}Z`)
export const formatDateTime = (s) =>
  s ? asDate(s).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—'
export const formatDate = (s) => (s ? new Date(s).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—')
export const formatTime = (s) => (s ? asDate(s).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' }) : '')
