import { useEffect, useMemo, useState } from 'react'
import type { Below282, BelowOutcome, BelowPage, BelowRow } from '../types'
import { StackedBars, Legend, type Series } from '../components/Charts'
import { HOST_LABEL } from '../model'
import { go, replace, useResource } from '../api'
import { ago, cpuTime, num } from '../format'

const OUTCOMES: BelowOutcome[] = ['zero', 'none', 'timeout', 'waiting']
export const BELOW_LABEL: Record<BelowOutcome, string> = {
  zero: 'Colouring found',
  none: 'Refuted by solver',
  timeout: 'No answer in time',
  waiting: 'Waiting',
}
const SERIES: Series[] = [
  { key: 'zero', label: BELOW_LABEL.zero, color: 'var(--c3)' },
  { key: 'none', label: BELOW_LABEL.none, color: 'var(--st-certified)' },
  { key: 'timeout', label: BELOW_LABEL.timeout, color: 'var(--st-tried)' },
  { key: 'waiting', label: BELOW_LABEL.waiting, color: 'var(--st-unstarted)' },
]
const SORTS: [string, string][] = [
  ['n', 'Vertices'],
  ['last', 'Last worked'],
  ['parts', 'Parts'],
  ['cpu', 'CPU time'],
  ['name', 'Name'],
]
const SHARE: Series[] = [{ key: 'share', label: 'Families with a colouring', color: 'var(--c3)' }]
const percent = (v: number) => `${v === 0 || v >= 10 ? Math.round(v) : v >= 1 ? v.toFixed(1) : v.toFixed(2)}%`
const BIN = 5
const PAGE = 100
const MOST = 500
const settled = (c: Record<BelowOutcome, number>) => c.zero + c.none + c.timeout

/** The largest colouring found, in one sentence; shared with the Overview. */
export function BelowLead({ b }: { b: Below282 }) {
  const top = b.top[0]
  return top ? (
    <>
      The largest colouring found so far has <b className="num">{top.n}</b> vertices ({top.name}
      {top.recounted ? ', recounted independently' : ', recount pending'}).
    </>
  ) : (
    <>No colouring has been found yet.</>
  )
}

export function Below({ b, params }: { b?: Partial<Below282>; params: URLSearchParams }) {
  // the chart and the list below it follow the same filter, kept in the address
  const size: 'small' | 'large' = params.get('size') === 'large' ? 'large' : 'small'
  const setSize = (v: 'small' | 'large') => {
    const p = new URLSearchParams(params)
    if (v === 'large') p.set('size', v)
    else p.delete('size')
    go(`/below${p.toString() ? '?' + p.toString() : ''}`)
  }
  const data = useMemo(() => {
    const bins = new Map<number, Record<string, number | string>>()
    for (const r of b?.by_n ?? []) {
      const lo = Math.floor(r.n / BIN) * BIN
      const row = bins.get(lo) ?? { bin: String(lo), zero: 0, none: 0, timeout: 0, waiting: 0 }
      OUTCOMES.forEach((o, i) => (row[o] = Number(row[o]) + r[size][i]))
      bins.set(lo, row)
    }
    return [...bins.entries()]
      .sort((x, y) => x[0] - y[0])
      .map(([, r]): Record<string, number | string> => {
        const known = Number(r.zero) + Number(r.none)
        return { ...r, share: known ? (100 * Number(r.zero)) / known : 0, note: `${num(Number(r.zero))} of ${num(known)} settled families` }
      })
  }, [b, size])

  if (!b || b.v !== 1 || !b.small || !b.large || !b.top) {
    return <p className="empty" style={{ paddingTop: 'var(--s6)' }}>The test below 282 vertices has not started.</p>
  }
  const full = b as Below282
  const c = full[size]
  const label = (x: string) => `${x}–${Math.min(Number(x) + BIN - 1, 281)}`
  return (
    <>
      <section className="section" style={{ paddingTop: 'var(--s6)' }}>
        <header>
          <h2>Below 282 vertices</h2>
          <p className="num">
            {num(settled(full.small) + settled(full.large))} of {num(full.small.listed + full.large.listed)} families tried
          </p>
        </header>
        <p className="lede" style={{ marginTop: 0 }}>
          The main search needs a colouring on 282 vertices. This test asks whether the same kinds of families have any at
          smaller sizes, and where they stop. <BelowLead b={full} />
        </p>
        <div className="seg" role="group" aria-label="Family size" style={{ margin: 'var(--s4) 0' }}>
          <button aria-pressed={size === 'small'} onClick={() => setSize('small')}>
            Up to 100 parts
          </button>
          <button aria-pressed={size === 'large'} onClick={() => setSize('large')}>
            More than 100 parts
          </button>
        </div>
        <p className="note" style={{ marginBottom: 'var(--s3)' }}>
          {size === 'small'
            ? 'Every family of this kind from 140 to 281 vertices. At this size the solver usually gives an answer, but not always: a family with no answer may still have a colouring.'
            : 'A random sample from 180 to 281 vertices. Read “no answer in time” with care: in control runs the solver also missed known colourings in families of 120 parts or more.'}
        </p>
        <div className="panel" style={{ marginBottom: 'var(--s4)' }}>
          <h3 className="chart-title">Share of settled families that have a colouring, by number of vertices</h3>
          <StackedBars data={data} xKey="bin" series={SHARE} xLabel={label} unit="" fmt={percent} height={200} />
        </div>
        <div className="panel">
          <h3 className="chart-title">Every family by outcome</h3>
          <Legend series={SERIES} />
          <StackedBars data={data} xKey="bin" series={SERIES} xLabel={label} unit="families" />
          <p className="note num" style={{ marginTop: 'var(--s3)' }}>
            {num(c.zero)} with a colouring, {num(c.none)} refuted by the solver, {num(c.timeout)} without an answer and {num(c.waiting)} waiting.
            “Refuted by solver” is the solver’s own result. A random 5% of these families had their proof checked, and passed.
            {size === 'large' && ' The published sample of 3,644 families also counts 102 of at most 100 parts, which are shown with the smaller ones here.'}
          </p>
          <details className="table">
            <summary>Show the numbers</summary>
            <table>
              <thead>
                <tr>
                  <th>Vertices</th>
                  {SERIES.map((s) => (
                    <th key={s.key}>{s.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.map((r) => (
                  <tr key={r.bin}>
                    <td>{label(String(r.bin))}</td>
                    {OUTCOMES.map((o) => (
                      <td key={o}>{num(Number(r[o]))}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </div>
      </section>
      <BelowList params={params} />
    </>
  )
}

function BelowList({ params }: { params: URLSearchParams }) {
  const q = params.get('q') ?? ''
  const outcome = params.get('outcome') ?? ''
  const sort = params.get('sort') ?? 'n'
  const [text, setText] = useState(q)
  const [limit, setLimit] = useState(PAGE)
  useEffect(() => setText(q), [q])
  const href = (k: string, v: string) => {
    const p = new URLSearchParams(params)
    if (v) p.set(k, v)
    else p.delete(k)
    return `/below${p.toString() ? '?' + p.toString() : ''}`
  }
  const set = (k: string, v: string) => {
    setLimit(PAGE)
    go(href(k, v))
  }
  const size = params.get('size') === 'large' ? 'large' : 'small'
  const url = new URLSearchParams({ size, outcome, q, sort, limit: String(limit) })
  const { data, error } = useResource<BelowPage>(`/api/below282?${url}`)
  const rows = data?.rows ?? []
  const more = data ? Math.min(data.total, MOST) - rows.length : 0
  return (
    <section className="section">
      <header>
        <h2>Its families</h2>
        <p className="num">
          {data ? `${num(data.total)} ${data.total === 1 ? 'family' : 'families'} ${size === 'large' ? 'of more than 100 parts' : 'of up to 100 parts'}` : ''}
        </p>
      </header>
      <div className="filters">
        <div className="controls">
          <input
            type="search"
            placeholder="Find a family by name"
            aria-label="Find a family by name"
            value={text}
            onChange={(e) => {
              setText(e.target.value)
              setLimit(PAGE)
              replace(href('q', e.target.value.trim()))
            }}
          />
          <select value={sort} onChange={(e) => set('sort', e.target.value === 'n' ? '' : e.target.value)} aria-label="Sort by">
            {SORTS.map(([k, l]) => (
              <option key={k} value={k}>
                Sort: {l}
              </option>
            ))}
          </select>
        </div>
        <div className="chips" role="group" aria-label="Outcome">
          <button className="chip" aria-pressed={!outcome} onClick={() => set('outcome', '')}>
            Any outcome
          </button>
          {OUTCOMES.map((o) => (
            <button key={o} className="chip" aria-pressed={outcome === o} onClick={() => set('outcome', outcome === o ? '' : o)}>
              {BELOW_LABEL[o]}
            </button>
          ))}
        </div>
      </div>
      {error && !data ? (
        <p className="err">{error}</p>
      ) : !data ? (
        <p className="empty">Loading families…</p>
      ) : rows.length === 0 ? (
        <p className="empty">No family matches these filters. Clear one to see more.</p>
      ) : (
        <div className="list" role="table" aria-label="Families below 282 vertices">
          <div className="brow list-head" role="row">
            <span role="columnheader">Family</span>
            <span role="columnheader">Vertices</span>
            <span role="columnheader">Parts</span>
            <span role="columnheader">Outcome</span>
            <span role="columnheader">CPU time</span>
            <span role="columnheader">Last worked</span>
          </div>
          {rows.map((r) => (
            <Row key={r.name} r={r} />
          ))}
        </div>
      )}
      {more > 0 && (
        <button className="btn more" onClick={() => setLimit(Math.min(limit + PAGE, MOST))}>
          Show {num(Math.min(PAGE, more))} more
        </button>
      )}
      {more <= 0 && data && data.total > MOST && (
        <p className="note" style={{ marginTop: 'var(--s3)' }}>
          Showing the first {MOST}. Search by name or choose an outcome to see others.
        </p>
      )}
    </section>
  )
}

function Row({ r }: { r: BelowRow }) {
  const color = SERIES.find((s) => s.key === r.outcome)!.color
  return (
    <div className="brow" role="row">
      <span className="name" role="cell">
        {r.name}
      </span>
      <span className="num" role="cell" data-label="vertices">
        {r.n}
      </span>
      <span className="num" role="cell" data-label="parts">
        {r.parts}
      </span>
      <span role="cell">
        <span className="sw" style={{ background: color, marginRight: 6 }} />
        {BELOW_LABEL[r.outcome]}
        {r.outcome === 'zero' && <span className="faint">{r.recounted ? ', recounted' : ', recount pending'}</span>}
      </span>
      <span className="num" role="cell" data-label={r.cpu_s ? 'CPU' : undefined}>
        {cpuTime(r.cpu_s)}
      </span>
      <span className="muted" role="cell">
        {r.t ? `${ago(r.t)} on ${r.host ? HOST_LABEL(r.host) : 'an unknown machine'}` : '—'}
      </span>
    </div>
  )
}
