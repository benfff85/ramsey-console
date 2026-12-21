import { useEffect, useRef, useState, useSyncExternalStore } from 'react'

/* ---------------------------------------------------------------- live data version
 * The server bumps a version on every collection, heartbeat or pushed event and announces it on /api/stream.
 * Components refetch when it moves; fetch(cache: 'no-cache') revalidates with the ETag, so an unchanged
 * resource costs a 304. iOS suspends background tabs, so the page also re-checks when it becomes visible. */

type LiveState = { version: number; connected: boolean }
let live: LiveState = { version: 0, connected: false }
const listeners = new Set<() => void>()

function update(next: Partial<LiveState>) {
  const merged = { ...live, ...next }
  if (merged.version !== live.version || merged.connected !== live.connected) {
    live = merged
    listeners.forEach((l) => l())
  }
}

async function checkVersion() {
  try {
    const r = await fetch('/api/health', { cache: 'no-store' })
    if (r.ok) update({ version: (await r.json()).version })
  } catch {
    /* offline: the stream's reconnect will catch up */
  }
}

let started = false
export function startLive() {
  if (started) return
  started = true
  const open = () => {
    const es = new EventSource('/api/stream')
    es.addEventListener('version', (e) => update({ version: Number((e as MessageEvent).data), connected: true }))
    es.onopen = () => update({ connected: true })
    es.onerror = () => update({ connected: false })
    return es
  }
  let es = open()
  setInterval(checkVersion, 60_000)
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      checkVersion()
      if (es.readyState === EventSource.CLOSED) es = open()
    }
  })
  checkVersion()
}

export function useLive(): LiveState {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb)
      return () => listeners.delete(cb)
    },
    () => live,
  )
}

export function useResource<T>(url: string | null): { data?: T; error?: string; loading: boolean } {
  const { version } = useLive()
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean; url?: string }>({ loading: true })
  const seq = useRef(0)
  useEffect(() => {
    if (!url) return
    const my = ++seq.current
    setState((s) => ({ ...s, loading: true, data: s.url === url ? s.data : undefined, url }))
    fetch(url, { cache: 'no-cache' })
      .then(async (r) => {
        if (!r.ok) throw new Error(r.status === 404 ? 'Not found.' : `The server answered ${r.status}.`)
        return (await r.json()) as T
      })
      .then((data) => my === seq.current && setState({ data, loading: false, url }))
      .catch((e: Error) => my === seq.current && setState((s) => ({ ...s, error: e.message, loading: false })))
  }, [url, version])
  return state
}

/* ---------------------------------------------------------------- hash routes
 * #/            overview        #/families?n=282&status=running     #/f/NAME     #/machines     #/history */

function parse(): { path: string; params: URLSearchParams } {
  const h = window.location.hash.replace(/^#/, '') || '/'
  const [path, q] = h.split('?')
  return { path: path || '/', params: new URLSearchParams(q || '') }
}

let route = parse()
const routeListeners = new Set<() => void>()
window.addEventListener('hashchange', () => {
  route = parse()
  routeListeners.forEach((l) => l())
})

export function useRoute() {
  return useSyncExternalStore(
    (cb) => {
      routeListeners.add(cb)
      return () => routeListeners.delete(cb)
    },
    () => route,
  )
}

export function go(path: string) {
  window.location.hash = path
}

/** Change the route without a history entry (typing in a search box), and tell the page. */
export function replace(path: string) {
  history.replaceState(history.state, '', '#' + path)
  route = parse()
  routeListeners.forEach((l) => l())
}

export function familyHref(name: string) {
  return `#/f/${encodeURIComponent(name)}`
}
