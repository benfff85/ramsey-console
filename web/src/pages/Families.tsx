import { useEffect, useMemo, useState } from 'react'
import type { FamilyRow } from '../types'
import { Glyph } from '../components/Glyph'
import { CERT_LABEL, CERT_OPTIONS, ORDERS, STATES, STATE_LABEL, STATUS_OPTIONS, TECH_LABEL, orderOf, stateOf, stillSearching, HOST_LABEL } from '../model'
import { familyHref, go, replace } from '../api'
import { useWidth } from '../components/useWidth'
import { ago, hours, num } from '../format'

type SortKey = 'status' | 'name' | 'n' | 'parts' | 'cpu' | 'last'
const SORTS: [SortKey, string][] = [
  ['status', 'Status'],
  ['last', 'Last worked'],
  ['cpu', 'CPU-hours'],
  ['n', 'Vertices'],
  ['parts', 'Parts'],
  ['name', 'Name'],
]
const PAGE = 150

export function Families({ rows, params }: { rows: FamilyRow[]; params: URLSearchParams }) {
  const n = params.get('n') ?? ''
  const status = params.get('status') ?? ''
  const cert = params.get('cert') ?? ''
  const q = params.get('q') ?? ''
  const sort = (params.get('sort') as SortKey) || 'status'
  const desc = params.get('dir') === 'desc'
  const [shown, setShown] = useState(PAGE)
  // the search box is controlled and kept in step with the address: typing replaces the route (no history entry per
  // key), and Back/Forward or a link with ?q= puts its text back in the box
  const [text, setText] = useState(q)
  useEffect(() => setText(q), [q])
  const [boxRef, width] = useWidth<HTMLDivElement>(window.innerWidth)
  const narrow = width > 0 && width < 640
  const [sheet, setSheet] = useState(false)

  const href = (k: string, v: string) => {
    const p = new URLSearchParams(params)
    if (v) p.set(k, v)
    else p.delete(k)
    return `/families${p.toString() ? '?' + p.toString() : ''}`
  }
  const set = (k: string, v: string) => {
    setShown(PAGE)
    go(href(k, v))
  }
  const active = [n, status, cert].filter(Boolean).length

  const list = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const out = rows.filter(
      (r) =>
        (!n || orderOf(r) === n) &&
        (!status || (status === 'searching' ? stillSearching(r) : r.status === status)) &&
        (!cert || r.cert === cert) &&
        (!needle || r.name.toLowerCase().includes(needle)),
    )
    const rank = (r: FamilyRow) => STATES.indexOf(stateOf(r))
    const cmp: Record<SortKey, (a: FamilyRow, b: FamilyRow) => number> = {
      status: (a, b) => rank(a) - rank(b),
      name: (a, b) => a.name.localeCompare(b.name),
      n: (a, b) => (a.n ?? 0) - (b.n ?? 0),
      parts: (a, b) => (a.parts ?? 0) - (b.parts ?? 0),
      cpu: (a, b) => b.cpu_s - a.cpu_s,
      last: (a, b) => (b.last_t ?? '').localeCompare(a.last_t ?? ''),
    }
    out.sort((a, b) => (desc ? -1 : 1) * cmp[sort](a, b) || a.name.localeCompare(b.name))
    return out
  }, [rows, n, status, cert, q, sort, desc])

  const head = (k: SortKey, label: string) => (
    <button onClick={() => (sort === k ? set('dir', desc ? '' : 'desc') : set('sort', k === 'status' ? '' : k))} aria-label={`Sort by ${label}`}>
      {label}
      {sort === k ? (desc ? ' ↑' : ' ↓') : ''}
    </button>
  )

  return (
    <section className="section" style={{ paddingTop: 'var(--s6)' }}>
      <header>
        <h2>Families</h2>
        <p>Every family at 282–286 vertices, plus the others the project has closed. Tap one for its history.</p>
      </header>
      <div className="filters" ref={boxRef}>
        <div className="controls">
          <input
            type="search"
            placeholder="Find a family by name"
            value={text}
            aria-label="Find a family by name"
            onChange={(e) => {
              setText(e.target.value)
              setShown(PAGE)
              replace(href('q', e.target.value.trim()))
            }}
          />
          <select value={sort} onChange={(e) => set('sort', e.target.value === 'status' ? '' : e.target.value)} aria-label="Sort by">
            {SORTS.map(([k, l]) => (
              <option key={k} value={k}>
                Sort: {l}
              </option>
            ))}
          </select>
          {narrow && (
            <button className="btn sheet-toggle" aria-expanded={sheet} aria-controls="filter-sheet" onClick={() => setSheet(!sheet)}>
              Filters{active ? ` (${active})` : ''}
            </button>
          )}
        </div>
        <div id="filter-sheet" className="filter-groups" hidden={narrow && !sheet}>
        <div className="chips" role="group" aria-label="Vertices">
          <button className="chip" aria-pressed={!n} onClick={() => set('n', '')}>
            All vertices
          </button>
          {ORDERS.map((o) => (
            <button key={o} className="chip" aria-pressed={n === o} onClick={() => set('n', n === o ? '' : o)}>
              {o === 'other' ? 'Other' : o}
            </button>
          ))}
        </div>
        <div className="chips" role="group" aria-label="Status">
          <button className="chip" aria-pressed={!status} onClick={() => set('status', '')}>
            Any status
          </button>
          {STATUS_OPTIONS.map(([v, l]) => (
            <button key={v} className="chip" aria-pressed={status === v} onClick={() => set('status', status === v ? '' : v)}>
              {l}
            </button>
          ))}
        </div>
        <div className="chips" role="group" aria-label="Certification">
          <button className="chip" aria-pressed={!cert} onClick={() => set('cert', '')}>
            Any certification
          </button>
          {CERT_OPTIONS.map(([v, l]) => (
            <button key={v} className="chip" aria-pressed={cert === v} onClick={() => set('cert', cert === v ? '' : v)}>
              {l}
            </button>
          ))}
        </div>
        {narrow && active > 0 && (
          <button className="btn" onClick={() => go('/families' + (q ? `?q=${encodeURIComponent(q)}` : ''))}>
            Clear filters
          </button>
        )}
        </div>
      </div>
      <p className="count num">
        {list.length === rows.length ? `${num(rows.length)} families` : `${num(list.length)} of ${num(rows.length)} families`}
      </p>
      {list.length === 0 ? (
        <p className="empty">No family matches these filters. Clear one to see more.</p>
      ) : (
        <div className="list" role="table" aria-label="Families">
          <div className="list-head" role="row">
            <span />
            {head('name', 'Family')}
            {head('n', 'Vertices')}
            {head('status', 'Status')}
            <span>Certified</span>
            <span>Techniques</span>
            {head('cpu', 'CPU-h')}
            {head('last', 'Last worked')}
          </div>
          {list.slice(0, shown).map((r) => (
            <Row key={r.name} r={r} />
          ))}
        </div>
      )}
      {shown < list.length && (
        <button className="btn more" onClick={() => setShown(shown + PAGE)}>
          Show {num(Math.min(PAGE, list.length - shown))} more
        </button>
      )}
    </section>
  )
}

function Row({ r }: { r: FamilyRow }) {
  const s = stateOf(r)
  const where = r.running.length
    ? ` on ${r.running.map(HOST_LABEL).join(', ')}`
    : r.claimed?.length
      ? `, claimed by ${r.claimed.map(HOST_LABEL).join(', ')}`
      : r.queued.length
        ? ` in ${r.queued.join(', ')}`
        : ''
  return (
    <a className="frow" href={familyHref(r.name)} role="row">
      <span className="g">
        <Glyph state={s} />
      </span>
      <span className="name">{r.name}</span>
      <span className="c-n num">{r.n ?? '—'}</span>
      <span className="c-st">
        {STATE_LABEL[s]}
        {where && <span className="faint">{where}</span>}
      </span>
      <span className="c-cert">{CERT_LABEL[r.cert] ?? r.cert}</span>
      <span className="c-tech techs">
        {r.techniques
          .filter((t) => t !== 'screen' && t !== 'check')
          .map((t) => (
            <span className="tech" key={t}>
              {TECH_LABEL[t] ?? t}
            </span>
          ))}
      </span>
      <span className="c-cpu num">{hours(r.cpu_s)}</span>
      <span className="c-last">{ago(r.last_t)}</span>
      <span className="right num">{hours(r.cpu_s)} CPU-h</span>
      <span className="sub">
        {STATE_LABEL[s]}
        {where}. {r.n ? `${r.n} vertices, ` : ''}
        {r.parts ? `${r.parts} parts. ` : ''}
        {r.last_t ? `Worked ${ago(r.last_t)}.` : ''}
      </span>
    </a>
  )
}
