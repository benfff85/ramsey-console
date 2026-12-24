const nf = new Intl.NumberFormat('en-US')

export const num = (x: number | null | undefined): string => (x == null ? '—' : nf.format(x))

export function hours(cpuS: number | null | undefined): string {
  if (!cpuS) return '0'
  const h = cpuS / 3600
  if (h < 0.1) return '<0.1'
  if (h < 10) return h.toFixed(1)
  return nf.format(Math.round(h))
}

/** A short solve's CPU time: seconds, then minutes, then hours. */
export function cpuTime(s: number | null | undefined): string {
  if (!s) return '—'
  if (s < 1) return '<1 s'
  if (s < 600) return `${Math.round(s)} s`
  if (s < 36000) return `${Math.round(s / 60)} min`
  return `${nf.format(Math.round(s / 3600))} h`
}

export function ago(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return '—'
  const s = Math.max(0, (now - Date.parse(iso)) / 1000)
  if (s < 90) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)} min ago`
  if (s < 86400 * 2) return `${Math.round(s / 3600)} h ago`
  return `${Math.round(s / 86400)} days ago`
}

const dfmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' })
const dtfmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })

export const day = (iso: string | null | undefined): string => (iso ? dfmt.format(new Date(iso)) : '—')
export const dayTime = (iso: string | null | undefined): string => (iso ? dtfmt.format(new Date(iso)) : '—')
export const dayLabel = (d: string): string => dfmt.format(new Date(d + 'T12:00:00Z'))
