import { useMemo } from 'react'
import type { FamilyRow, Summary, ConsoleEvent, PassRow } from '../types'
import { Field } from '../components/Field'
import { HostCard } from '../components/HostCard'
import { Glyph } from '../components/Glyph'
import { STATES, STATE_LABEL, STATE_HELP, stateOf, stillSearching, HOST_LABEL, type State } from '../model'
import { familyHref } from '../api'
import { num, ago } from '../format'

const STATE_LINK: Record<State, string> = {
  zero: '#/families?status=zero',
  certified: '#/families?status=closed',
  sample: '#/families?status=solved',
  pending: '#/families?status=refuted',
  running: '#/families?status=running',
  queued: '#/families?status=queued',
  parked: '#/families?status=parked',
  tried: '#/families?status=tried',
  unstarted: '#/families?status=not+started',
}

const DOCS = 'https://github.com/benfff85/ramsey-docs'
const DOC_LINKS: [string, string][] = [
  ['Overview', DOCS],
  ['Status by order', `${DOCS}/blob/main/STATUS.md`],
  ['Primer', `${DOCS}/blob/main/docs/PRIMER.md`],
  ['Results and evidence', `${DOCS}/blob/main/RESULTS.md`],
]

const DAY = 86_400_000
const LEDGER_STALE_MS = DAY

type Counts = Record<State, number>

function countStates(rows: FamilyRow[]): Counts {
  const c = Object.fromEntries(STATES.map((s) => [s, 0])) as Counts
  for (const r of rows) c[stateOf(r)]++
  return c
}

export function Overview({ rows, summary }: { rows: FamilyRow[]; summary?: Summary }) {
  const now = Date.now()
  const { all, w282, recent } = useMemo(() => {
    const w282 = rows.filter((r) => r.cls === 'wave 3' && r.n === 282)
    const recent = (ms: number) => {
      const since = new Date(Date.now() - ms).toISOString()
      const hit = rows.filter((r) => r.closed_t && r.closed_t >= since)
      return {
        certified: hit.filter((r) => r.status === 'closed').length,
        direct: hit.filter((r) => r.status === 'closed' && (r.via === 'proof' || r.via === 'tree')).length,
        solved: hit.filter((r) => r.status === 'solved').length,
        refuted: hit.filter((r) => r.status === 'refuted').length,
      }
    }
    return { all: countStates(rows), w282: { rows: w282, c: countStates(w282) }, recent: { day: recent(DAY), week: recent(7 * DAY) } }
  }, [rows])
  const c = w282.c
  const searching = w282.rows.filter(stillSearching).length
  const ledger = summary?.ledger
  const ledgerAge = ledger?.generated ? now - Date.parse(ledger.generated) : null
  const inherited = rows.filter((r) => r.status === 'closed' && r.via === 'restriction').length
  const direct = rows.filter((r) => r.status === 'closed' && (r.via === 'proof' || r.via === 'tree')).length
  const unknown = all.certified - inherited - direct
  const live = summary?.hosts.filter((h) => h.online) ?? []
  return (
    <>
      <section className="hero">
        <p className="aim">
          The search looks for a red/blue colouring of the 282-vertex complete graph with no one-colour K8, which would
          prove R(8,8) ≥ 283. Each family is a symmetric slice of that search, and closing one rules the slice out.{' '}
          <span className="doclinks">
            {DOC_LINKS.map(([l, href], i) => (
              <span key={l}>
                {i > 0 && ' · '}
                <a href={href} target="_blank" rel="noreferrer">
                  {l}
                </a>
              </span>
            ))}
          </span>
        </p>
        <h1 className="headline">
          <span className="big num">{num(c.certified)}</span>
          <span className="of">of {num(w282.rows.length)} wave-3 families at 282 vertices certified</span>
        </h1>
        <ul className="w282">
          <li>
            <a href="#/families?n=282&status=solved">
              <b className="num">{num(c.sample)}</b> solved on a 5% sample
            </a>
          </li>
          <li>
            <a href="#/families?n=282&status=refuted">
              <b className="num">{num(c.pending)}</b> refuted, proof check pending
            </a>
          </li>
          <li>
            <a href="#/families?n=282&status=searching">
              <b className="num">{num(searching)}</b> still searching
            </a>
          </li>
          {ledger?.open_282 != null && (
            <li className="muted">
              The research ledger lists <b className="num">{num(ledger.open_282)}</b> open at 282
              {ledger.generated ? ` (written ${ago(ledger.generated)})` : ''}
            </li>
          )}
        </ul>
        <p className="hero-sub">
          Across all {num(rows.length)} families: {num(all.certified)} certified ({num(direct)} directly,{' '}
          {num(inherited)} by restriction from a certified family{unknown > 0 && `, ${num(unknown)} awaiting attribution`}), {num(all.sample)} solved on a 5% sample,{' '}
          {num(all.pending)} refuted with the check pending, {num(all.running)} running and {num(all.queued)} queued.{' '}
          {all.zero ? (
            <b>{num(all.zero)} reported a candidate colouring; see the notice above.</b>
          ) : (
            'No solver has reported a candidate colouring.'
          )}
        </p>
        {ledgerAge != null && (ledgerAge > LEDGER_STALE_MS || (ledger?.newer?.length ?? 0) > 0) && (
          <p className="note stale">
            {ledgerAge > LEDGER_STALE_MS ? `The research ledger was last written ${ago(ledger!.generated)}. ` : ''}
            {ledger?.newer?.length
              ? `${num(ledger.newer.length)} ${ledger.newer.length === 1 ? 'family has' : 'families have'} a checker verdict newer than the ledger: ${ledger.newer
                  .slice(0, 4)
                  .map((x) => x.name)
                  .join(', ')}${ledger.newer.length > 4 ? '…' : ''}. The next bookkeeping pass adds them.`
              : ''}
          </p>
        )}
        <ul className="legend">
          {STATES.filter((s) => s !== 'zero' || all.zero > 0).map((s) => (
            <li key={s}>
              <a href={STATE_LINK[s]} title={STATE_HELP[s]}>
                <Glyph state={s} size={14} />
                {STATE_LABEL[s]} <b>{num(all[s])}</b>
              </a>
            </li>
          ))}
        </ul>
        <Field rows={rows} />
      </section>

      <section className="section">
        <header>
          <h2>Recent verdicts</h2>
          <p>By the date each verdict was reached</p>
        </header>
        <div className="recent">
          {([['Last 24 hours', recent.day], ['Last 7 days', recent.week]] as const).map(([label, r]) => (
            <div key={label} className="panel">
              <h3>{label}</h3>
              <p className="num">
                <b>{num(r.certified)}</b> certified ({num(r.direct)} directly), <b>{num(r.solved)}</b> solved on a sample,{' '}
                <b>{num(r.refuted)}</b> refuted and waiting for the check
              </p>
            </div>
          ))}
        </div>
        <Passes passes={summary?.passes ?? []} />
      </section>

      <section className="section">
        <header>
          <h2>Machines at work</h2>
          <p>{live.length ? `${live.length} online` : 'None online'}</p>
        </header>
        <div className="hosts">
          {(summary?.hosts ?? []).filter((h) => h.online).map((h) => (
            <HostCard key={h.id} h={h} compact />
          ))}
        </div>
      </section>

      <section className="section">
        <header>
          <h2>Recent changes</h2>
          <p>Status changes the collector has seen since the console started</p>
        </header>
        <Feed events={summary?.events ?? []} />
      </section>
    </>
  )
}

/** Whole-family passes: what each cost per refutation it found directly. */
function Passes({ passes }: { passes: PassRow[] }) {
  const rows = passes.filter((p) => p.done > 0 || p.listed > 0)
  if (!rows.length) return null
  return (
    <details className="table" style={{ marginTop: 'var(--s4)' }}>
      <summary>Whole-family passes: CPU-hours per direct refutation</summary>
      <table>
        <thead>
          <tr>
            <th>Pass</th>
            <th>Cap</th>
            <th>Done</th>
            <th>Refuted</th>
            <th>CPU-h</th>
            <th>CPU-h per refutation</th>
            <th>Machines</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.run}>
              <td>{p.run}</td>
              <td>{p.cap ? `${num(p.cap)} s` : '—'}</td>
              <td>{p.listed ? `${num(p.done)} of ${num(p.listed)}` : num(p.done)}</td>
              <td>{num(p.refuted)}</td>
              <td>{p.cpu_h != null ? num(Math.round(p.cpu_h)) : '—'}</td>
              <td>{p.cpu_h != null && p.refuted ? (p.cpu_h / p.refuted).toFixed(1) : '—'}</td>
              <td>{Object.keys(p.hosts ?? {}).map(HOST_LABEL).join(', ') || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="note">
        Solver CPU of each pass on the machines that ran it, divided by the families that pass refuted itself. Families
        closed later by restriction are not counted.
      </p>
    </details>
  )
}

const VERB: Record<string, string> = {
  closed: 'was certified',
  solved: 'was solved on a 5% sample',
  refuted: 'was refuted',
  running: 'started running',
  parked: 'parked',
  tried: 'ran out of time',
  queued: 'was queued',
  zero: 'reported a candidate colouring',
  'not started': 'reset',
}

export function Feed({ events }: { events: ConsoleEvent[] }) {
  if (!events.length) return <p className="empty">Nothing has changed yet. Changes appear here within five minutes of happening.</p>
  return (
    <ul className="feed">
      {events.map((e, i) => {
        const s =
          e.kind === 'candidate'
            ? 'zero'
            : stateOf({ status: (e.to ?? 'not started') as FamilyRow['status'], cert: (e.cert_to ?? 'none') as FamilyRow['cert'] })
        const what = e.kind === 'status' ? VERB[e.to ?? ''] ?? e.to : e.result ?? e.kind
        return (
          <li key={i} className={e.kind === 'candidate' ? 'cand' : undefined}>
            <Glyph state={s} size={14} />
            <span>
              {e.family ? <a href={familyHref(e.family)}>{e.family}</a> : <b>{HOST_LABEL(e.host)}</b>} {what}
              {e.host && e.family ? <span className="muted"> on {HOST_LABEL(e.host)}</span> : null}
              {e.detail ? <span className="muted">. {e.detail}</span> : null}
              {e.conflict ? <span className="muted">. Conflicts with: {e.conflict}</span> : null}
            </span>
            <span className="when">{ago(e.t)}</span>
          </li>
        )
      })}
    </ul>
  )
}

