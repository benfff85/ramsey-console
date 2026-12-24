import { useMemo, useState } from 'react'
import type { History as H, Summary } from '../types'
import { useResource } from '../api'
import { Legend, StackedArea, StackedBars, type Series } from '../components/Charts'
import { dayLabel, num } from '../format'

const CLOSE_SERIES: Series[] = [
  { key: 'full', label: 'Certified (every proof checked)', color: 'var(--st-certified)' },
  { key: 'sample', label: 'Certified (5% sample)', color: 'var(--st-sample)' },
  { key: 'pending', label: 'Refuted, check pending', color: 'var(--st-pending)' },
]

const HOST_SERIES: Series[] = [
  { key: 'm4', label: 'M4 Max', color: 'var(--c1)' },
  { key: 'm1', label: 'M1', color: 'var(--c2)' },
  { key: 'gb10', label: 'Rented GB10s', color: 'var(--c3)' },
]

const KIND_SERIES: Series[] = [
  { key: 'tree', label: 'Cube trees', color: 'var(--c1)' },
  { key: 'pass', label: 'Whole-family passes', color: 'var(--c2)' },
  { key: 'triage', label: 'Triage trees', color: 'var(--c3)' },
  { key: 'screen', label: 'Screens', color: 'var(--c4)' },
  { key: 'toeplitz', label: 'Toeplitz search', color: 'var(--c5)' },
  { key: 'below', label: 'Test below 282', color: 'var(--c6)' },
  { key: 'orbit', label: 'Smaller families', color: 'var(--c7)' },
]

function TreeCoverage({ summary }: { summary?: Summary }) {
  const c = summary?.coverage
  const warnings = summary?.warnings ?? []
  if (c?.measured_cpu_s == null && !warnings.length) return null
  const hours = (seconds: number) => (seconds / 3600).toLocaleString('en-US', { maximumFractionDigits: 2 })
  return (
    <div className="panel note" style={{ marginBottom: 'var(--s4)', overflowWrap: 'anywhere' }}>
      {c?.measured_cpu_s != null && (
        <>
          <b>Tree CPU coverage</b>
          <p className="num">
            {hours(c.measured_cpu_s)} CPU-hours recorded across all trees and triage runs.
            {' '}{hours(c.tree_log_cpu_s ?? 0)} have dates and appear in the chart.
            {!!c.undated_cpu_s && <> Another {num(Math.round(c.undated_cpu_s))} CPU-seconds lack dates and count only in family totals.</>}
          </p>
          <p>
            Repeated log entries count once. Attempts beyond the saved tree totals account for{' '}
            {hours(c.extra_cpu_s ?? 0)} CPU-hours of the recorded total.
            {!!c.trees_without_log && <> {num(c.trees_without_log)} trees have no run log.</>}
          </p>
        </>
      )}
      {warnings.length > 0 && (
        <details className="table">
          <summary>Coverage warnings ({warnings.length})</summary>
          <ul>{warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>
        </details>
      )}
    </div>
  )
}

export function History({ summary }: { summary?: Summary }) {
  const { data, error } = useResource<H>('/api/history')
  const [by, setBy] = useState<'host' | 'kind'>('host')

  const cumulative = useMemo(() => {
    if (!data) return []
    const run = { full: 0, sample: 0, pending: 0 }
    return data.closures.map((c) => {
      run.full += c.full ?? 0
      run.sample += c.sample ?? 0
      run.pending += c.pending ?? 0
      return { day: c.day, ...run }
    })
  }, [data])

  const cpu = useMemo(() => {
    if (!data) return []
    return data.daily
      .filter((d) => d.day >= '2026-12-01')
      .map((d) => {
        const src = by === 'host' ? d.cpu_by_host : d.cpu_by_kind
        const row: Record<string, number | string> = { day: d.day }
        for (const [k, v] of Object.entries(src)) {
          const key = by === 'host' ? (k.startsWith('gb10') || k === 'vast' ? 'gb10' : k) : k
          row[key] = (Number(row[key]) || 0) + v / 3600
        }
        return row
      })
  }, [data, by])

  if (error && !data) return <p className="err">{error}</p>
  if (!data) return <p className="empty" style={{ paddingTop: 'var(--s6)' }}>Loading history…</p>
  const last = cumulative[cumulative.length - 1]
  const tot = data.totals ?? last ?? { full: 0, sample: 0, pending: 0 }
  const undated = data.totals?.undated ?? 0
  const series = by === 'host' ? HOST_SERIES : KIND_SERIES
  return (
    <>
      <section className="section" style={{ paddingTop: 'var(--s6)' }}>
        <header>
          <h2>Verdicts over time</h2>
          <p className="num">
            {`${num(tot.full ?? 0)} certified, ${num(tot.sample ?? 0)} certified on a 5% sample`}
            {tot.pending ? `, ${num(tot.pending)} refuted with the check pending` : ''}
          </p>
        </header>
        <p className="lede" style={{ marginTop: 0, marginBottom: 'var(--s4)' }}>
          Each family counts from the day it was refuted, its proof was checked, or a proof of another family was first accepted for it, coloured by how well that proof is
          checked today. Families closed before December carry their checking date.
          {undated ? ` ${num(undated)} with no known date are counted in the totals above but not drawn.` : ''}
        </p>
        <div className="panel">
          <Legend series={CLOSE_SERIES} />
          <StackedArea data={cumulative} series={CLOSE_SERIES} xLabel={dayLabel} unit="families" />
          <details className="table">
            <summary>Show the numbers</summary>
            <table>
              <thead>
                <tr>
                  <th>Day</th>
                  {CLOSE_SERIES.map((s) => (
                    <th key={s.key}>{s.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {cumulative.map((r) => (
                  <tr key={r.day}>
                    <td>{dayLabel(r.day)}</td>
                    <td>{num(r.full)}</td>
                    <td>{num(r.sample)}</td>
                    <td>{num(r.pending)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </div>
      </section>

      <section className="section">
        <header>
          <h2>Compute per day</h2>
          <div className="seg" role="group" aria-label="Split compute by">
            <button aria-pressed={by === 'host'} onClick={() => setBy('host')}>
              By machine
            </button>
            <button aria-pressed={by === 'kind'} onClick={() => setBy('kind')}>
              By technique
            </button>
          </div>
        </header>
        <p className="lede" style={{ marginTop: 0, marginBottom: 'var(--s4)' }}>
          Solver CPU-hours from the screens, cube-tree logs, whole-family pass records, the Toeplitz search, the test below 282
          and the smaller families inside the open ones. A proof that settles many families is counted once.
          Proof checking is not included.
          Tree work merged home from rented boxes counts under the M4.
        </p>
        <TreeCoverage summary={summary} />
        <div className="panel">
          <Legend series={series.filter((s) => cpu.some((r) => Number(r[s.key]) > 0))} />
          <StackedBars data={cpu} xKey="day" series={series} xLabel={dayLabel} unit="CPU-h" />
          <details className="table">
            <summary>Show the numbers</summary>
            <table>
              <thead>
                <tr>
                  <th>Day</th>
                  {series.map((s) => (
                    <th key={s.key}>{s.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {cpu.map((r) => (
                  <tr key={String(r.day)}>
                    <td>{dayLabel(String(r.day))}</td>
                    {series.map((s) => (
                      <td key={s.key}>{num(Math.round(Number(r[s.key]) || 0))}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </div>
      </section>
    </>
  )
}
