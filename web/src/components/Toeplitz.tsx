import type { Toeplitz as TZ, ToeplitzRow } from '../types'
import { num, hours, ago, dayTime } from '../format'

/** What each public stop reason means (the collector sends only these words; anything else shows as-is). */
const REASON: Record<string, string> = {
  'two-timeouts': 'Stopped: two levels in a row ran out of time',
  'two-without-witness': 'Stopped: two sizes in a row without a colouring',
  'unsat-covers-above': 'Stopped: a checked refutation rules out every larger size',
  budget: 'Stopped: its CPU budget is used',
  end: 'Finished its schedule',
  review: 'Held for review',
  'check-rejected': 'Held: a certificate was rejected',
  'check-error': 'Held: a proof check could not run',
  check: 'Checking a proof',
  interrupted: 'Held after an interruption',
  error: 'Held after a solver error',
  'orphan-live': 'Held: an earlier solve is still running',
  'unknown-result': 'Held: an unreadable result',
  guard: 'Paused by a safety guard',
  solving: 'Solving',
  'launch-limit': 'Idle',
}

const reason = (r: string | null | undefined, stale?: boolean) =>
  stale && (r === 'solving' || r === 'check') ? 'No recent report from its runner' : r ? REASON[r] ?? r : '—'

function Facts({ items }: { items: [string, string][] }) {
  return (
    <dl className="facts">
      {items.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  )
}

function Recent({ rows, label }: { rows: ToeplitzRow[]; label: (r: ToeplitzRow) => string }) {
  if (!rows.length) return <p className="note">No finished cases yet.</p>
  return (
    <ul className="tz-recent">
      {rows.map((r) => (
        <li key={`${r.n}-${r.L}`}>
          <span className="num">{label(r)}</span>
          <span>{r.outcome}</span>
          <span className="num muted">{r.cpu_s != null ? `${hours(r.cpu_s)} h` : '—'}</span>
          <span className="muted">{dayTime(r.end)}</span>
        </li>
      ))}
    </ul>
  )
}

const used = (s: number, budget: number | null) => `${hours(s)} of ${budget != null ? hours(budget) : '—'} h`

/** The Z1 distance-colouring search: two experiments with different goals, shown only for a v1 snapshot. */
export function Toeplitz({ t }: { t?: Partial<TZ> }) {
  if (!t || t.v !== 1 || !t.prefix || !t.reach) return null
  const p = t.prefix
  const r = t.reach
  const checks = (p.check_cpu_s ?? 0) + (r.check_cpu_s ?? 0)
  return (
    <section className="section">
      <header>
        <h2>Toeplitz search</h2>
        <p>{t.stale ? `Stale, read ${ago(t.as_of)}` : `Updated ${ago(t.as_of)}`}</p>
      </header>
      <p className="lede" style={{ marginTop: 0, marginBottom: 'var(--s4)' }}>
        Here every edge takes the colour of its distance |u − v|, so a colouring is one list of colours. Two separate
        experiments run on it: one asks how much of Paley's list a 282-vertex colouring can keep, the other how large
        a colouring with nothing fixed can grow.
      </p>
      {t.stale && (
        <p className="note stale">
          These numbers may be out of date: a runner has stopped reporting, or the last read of its records failed.
          Nothing is shown as running.
        </p>
      )}
      <div className="tz">
        <div className="panel">
          <h3>Paley's first distances at 282 vertices</h3>
          <Facts
            items={[
              ['Now', p.current ? `L = ${p.current.L}` : '—'],
              ['Smallest checked L', num(p.min_checked_L)],
              ['Next open L', num(p.next_open_L)],
              ['Timeouts', num(p.timeouts)],
              ['Checks pending', num(p.pending_checks)],
              ['Solver hours', used(p.solver_cpu_s ?? 0, p.budget_s ?? null)],
            ]}
          />
          <p className="note">
            {p.min_checked_L != null
              ? `At 282 vertices, no K8-free distance colouring matches the first ${p.min_checked_L} Paley distances. Every longer matching prefix is covered too.`
              : 'No level has a checked refutation yet.'}
            {p.min_checked_L != null && p.next_open_L == null ? ' No shorter level is scheduled.' : ''}
          </p>
          <p className="note">{reason(p.stop_reason, t.stale)}</p>
          <Recent rows={p.recent ?? []} label={(x) => `L = ${x.L}`} />
        </div>
        <div className="panel">
          <h3>How far a free distance colouring reaches</h3>
          <Facts
            items={[
              ['Now', r.current ? `n = ${r.current.n}` : '—'],
              ['Highest verified n', num(r.highest_verified_n)],
              ['Highest new n (cleared)', num(r.highest_eligible_n)],
              ['Paley controls', num(r.controls)],
              ['Timeouts', num(r.timeouts)],
              ['Solver hours', used(r.solver_cpu_s ?? 0, r.budget_s ?? null)],
            ]}
          />
          <p className="note">
            Highest verified n counts the known Paley colourings, which every size up to 281 has; a new size counts only
            after review.
          </p>
          <p className="note">{reason(r.stop_reason, t.stale)}</p>
          <Recent rows={r.recent ?? []} label={(x) => `n = ${x.n}`} />
        </div>
      </div>
      <p className="note" style={{ marginTop: 'var(--s3)' }}>
        Proof checking used {hours(checks)} CPU-hours, kept apart from the solver hours above and from the history
        charts.
      </p>
    </section>
  )
}
