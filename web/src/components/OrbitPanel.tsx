import type { Orbit, OrbitCloses, OrbitState } from '../types'
import { HOST_LABEL } from '../model'
import { ago, num } from '../format'

const STATE: Record<OrbitState, string> = {
  running: 'Running',
  checking: 'Checking every proof',
  pending: 'Refuted, proof check pending',
  full: 'Empty, every proof checked',
  sampled: 'Empty, 5% of proofs checked',
  witness: 'Has a colouring, rules nothing out',
  rejected: 'On hold: a proof was rejected',
  operational: 'Check interrupted, will be retried',
  cleared: 'Being checked again',
  paused: 'Set aside, progress saved',
}

const pair = (c: OrbitCloses) => ({ all: c.full[0] + c.sample[0], at282: c.full[1] + c.sample[1] })

/** The case trees on smaller families inside the open ones. Their names are not indexed families, so nothing here links to a family page. */
export function OrbitPanel({ o }: { o?: Partial<Orbit> }) {
  if (!o || o.v !== 1 || !o.trees || !o.total || !o.earlier) return null
  const total = pair(o.total)
  const now = o.trees.filter((t) => t.state === 'running')
  return (
    <section className="section">
      <header>
        <h2>Smaller families inside the open ones</h2>
        <p>{now.length ? `${now.length} running` : 'None running'}{o.as_of ? `, read ${ago(o.as_of)}` : ''}</p>
      </header>
      <p className="lede" style={{ marginTop: 0, marginBottom: 'var(--s4)' }}>
        A family turns several circles of points at once. If it had a colouring, deleting a circle would leave a colouring of a smaller
        family. So a smaller family proved empty rules out every family that contains it. The reverse does not hold: a colouring of the
        smaller one says nothing about the larger.
      </p>
      {!!o.hold?.length && (
        <p className="note stale">A checker rejected a proof ({o.hold.join(', ')}). No new tree starts until it is understood.</p>
      )}
      <div className="recent" style={{ marginBottom: 'var(--s4)' }}>
        <div className="panel">
          <h3>At 282 vertices</h3>
          <p className="num">
            <b>{num(total.at282)}</b> settled this way: {num(o.total.full[1])} with every proof checked, {num(o.total.sample[1])} on a 5% sample
          </p>
        </div>
        <div className="panel">
          <h3>At 282 to 286 vertices</h3>
          <p className="num">
            <b>{num(total.all)}</b> settled this way: {num(o.total.full[0])} with every proof checked, {num(o.total.sample[0])} on a 5% sample
          </p>
        </div>
        {o.reach && (
          <div className="panel">
            <h3>Still in reach</h3>
            <p className="num">
              <b>{num(o.reach.reach_282)}</b> of the {num(o.reach.open_282)} open at 282, if all {num(o.reach.trees_left)} smaller families left on the
              list prove empty
            </p>
          </div>
        )}
      </div>
      <div className="list" role="table" aria-label="Smaller families">
        <div className="orow list-head" role="row">
          <span role="columnheader">Smaller family</span>
          <span role="columnheader">Points</span>
          <span role="columnheader">State</span>
          <span role="columnheader">Settled at 282</span>
          <span role="columnheader">Settled in all</span>
          <span role="columnheader">CPU-hours</span>
        </div>
        {o.trees.map((t) => {
          const c = pair(t.closes)
          const done = t.state === 'full' || t.state === 'sampled' || c.all > 0       // a sampled tree keeps its results while all its proofs are checked
          return (
            <div className="orow" role="row" key={t.name}>
              <span className="name" role="cell">
                {t.name}
              </span>
              <span className="num" role="cell" data-label="points">
                {t.points ?? '—'}
              </span>
              <span role="cell">
                {STATE[t.state] ?? t.state}
                {t.state === 'running' && (
                  <span className="faint num">
                    {' '}
                    on {HOST_LABEL(t.host)}, {num(t.cases_done)} of {num(t.cases)} cases
                  </span>
                )}
              </span>
              <span className="num" role="cell" data-label="at 282">
                {done ? num(c.at282) : '—'}
              </span>
              <span className="num" role="cell" data-label="in all">
                {done ? num(c.all) : '—'}
              </span>
              <span className="num" role="cell" data-label="CPU-h">
                {t.cpu_h.toFixed(1)}
              </span>
            </div>
          )
        })}
      </div>
      <p className="note" style={{ marginTop: 'var(--s3)' }}>
        {num(o.earlier.families)} more smaller families came from the test below 282 and settled {num(pair(o.earlier.closes).all)},{' '}
        {num(pair(o.earlier.closes).at282)} of them at 282. Trees have used {num(Math.round(o.tree_cpu_h ?? 0))} CPU-hours of solving, including
        those that ruled nothing out; attempts to solve smaller families whole used {num(Math.round(o.whole_cpu_h ?? 0))} and settled only those earlier
        ones. Proof checking is not included.
      </p>
    </section>
  )
}
