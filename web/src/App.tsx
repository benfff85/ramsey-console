import { useEffect } from 'react'
import type { FamilyRow, Summary } from './types'
import { familyHref, useLive, useResource, useRoute } from './api'
import { Overview } from './pages/Overview'
import { Families } from './pages/Families'
import { Family } from './pages/Family'
import { Machines } from './pages/Machines'
import { History } from './pages/History'
import { Below } from './pages/Below'
import { ago } from './format'

const TABS: { path: string; label: string; icon: React.ReactNode }[] = [
  {
    path: '/',
    label: 'Overview',
    icon: (
      <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        <rect x="3" y="3" width="5" height="5" rx="1" />
        <rect x="9.5" y="3" width="5" height="5" rx="1" />
        <rect x="16" y="3" width="5" height="5" rx="1" />
        <rect x="3" y="9.5" width="5" height="5" rx="1" />
        <rect x="9.5" y="9.5" width="5" height="5" rx="1" opacity=".45" />
        <rect x="3" y="16" width="5" height="5" rx="1" opacity=".45" />
      </svg>
    ),
  },
  {
    path: '/families',
    label: 'Families',
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
        <path d="M8 6h13M8 12h13M8 18h13" />
        <circle cx="3.5" cy="6" r="1.2" fill="currentColor" />
        <circle cx="3.5" cy="12" r="1.2" fill="currentColor" />
        <circle cx="3.5" cy="18" r="1.2" fill="currentColor" />
      </svg>
    ),
  },
  {
    path: '/below',
    label: 'Below 282',
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M3 4h18" />
        <path d="M12 8v12M7 15l5 5 5-5" />
      </svg>
    ),
  },
  {
    path: '/machines',
    label: 'Machines',
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <rect x="3" y="4" width="18" height="12" rx="2" />
        <path d="M8 20h8M12 16v4" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    path: '/history',
    label: 'History',
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M3 20h18" />
        <path d="M5 16l4-5 4 3 6-8" />
      </svg>
    ),
  },
]

export function App() {
  const route = useRoute()
  const live = useLive()
  const summary = useResource<Summary>('/api/summary')
  const families = useResource<{ version: number; rows: FamilyRow[] }>('/api/families')
  const top = route.path.startsWith('/f/') ? '/families' : route.path

  useEffect(() => {
    window.scrollTo(0, 0)
  }, [route.path])

  const rows = families.data?.rows ?? []
  const c = summary.data?.collector
  let page: React.ReactNode
  if (route.path.startsWith('/f/')) {
    page = <Family name={decodeURIComponent(route.path.slice(3))} />
  } else if (route.path === '/families') {
    page = rows.length ? <Families rows={rows} params={route.params} /> : <Loading what="families" error={families.error} />
  } else if (route.path === '/below') {
    page = summary.data ? <Below b={summary.data.below282} params={route.params} /> : <Loading what="the test" error={summary.error} />
  } else if (route.path === '/machines') {
    page = <Machines summary={summary.data} />
  } else if (route.path === '/history') {
    page = <History summary={summary.data} />
  } else {
    page = rows.length ? <Overview rows={rows} summary={summary.data} /> : <Loading what="families" error={families.error} />
  }

  return (
    <>
      <header className="top">
        <div className="top-in">
          <a className="brand" href="#/">
            <b>R(8,8)</b>
            <span>family search</span>
          </a>
          <nav className="nav" aria-label="Sections">
            {TABS.map((t) => (
              <a key={t.path} href={`#${t.path}`} aria-current={top === t.path ? 'page' : undefined}>
                {t.label}
              </a>
            ))}
          </nav>
          <span className="livebox" title={c?.error ? `Last collection failed: ${c.error}` : 'Updates arrive live'}>
            <span className={`dot${live.connected && c?.ok !== false ? '' : ' off'}`} />
            {c?.ok === false ? 'Collector failing' : c?.finished ? `Updated ${ago(c.finished)}` : 'Connecting'}
          </span>
        </div>
      </header>
      <main>
        <CandidateBanner names={candidateNames(summary.data, rows)} />
        {c?.ok === false && (
          <p className="err">
            The last collection failed ({c.error}). The page shows the previous snapshot.
          </p>
        )}
        {page}
        <p className="note build">Console build {__BUILD__}</p>
      </main>
      <nav className="tabbar" aria-label="Sections">
        {TABS.map((t) => (
          <a key={t.path} href={`#${t.path}`} aria-current={top === t.path ? 'page' : undefined}>
            {t.icon}
            {t.label}
          </a>
        ))}
      </nav>
    </>
  )
}

/** Families with a reported candidate colouring, from the summary or, failing that, the list rows. */
function candidateNames(s: Summary | undefined, rows: FamilyRow[]): string[] {
  const names = new Set<string>((s?.candidates ?? []).map((c) => c.family))
  for (const r of rows) if (r.candidate || r.status === 'zero') names.add(r.name)
  return [...names].sort()
}

/** Shown on every page while any candidate exists. It announces nothing: a candidate must be verified first. */
function CandidateBanner({ names }: { names: string[] }) {
  if (!names.length) return null
  return (
    <div className="alarm" role="alert">
      <b>Candidate colouring found — independent verification required.</b>{' '}
      <span>
        {names.length === 1 ? 'Family ' : `${names.length} families: `}
        {names.map((n, i) => (
          <span key={n}>
            {i > 0 && ', '}
            <a href={familyHref(n)}>{n}</a>
          </span>
        ))}
        . No result counts until the colouring passes an independent check.
      </span>
    </div>
  )
}

function Loading({ what, error }: { what: string; error?: string }) {
  if (error) return <p className="err">The {what} could not be loaded: {error} The page retries when new data arrives.</p>
  return <p className="empty" style={{ paddingTop: 'var(--s6)' }}>Loading {what}…</p>
}
