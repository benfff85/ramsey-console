import type { Summary } from '../types'
import { HostCard } from '../components/HostCard'
import { ago, num } from '../format'

export function Machines({ summary }: { summary?: Summary }) {
  if (!summary) return <p className="empty" style={{ paddingTop: 'var(--s6)' }}>Loading machines…</p>
  const home = summary.hosts.filter((h) => h.kind !== 'vast')
  const rented = summary.hosts.filter((h) => h.kind === 'vast' && h.online)
  const ended = summary.hosts.filter((h) => h.kind === 'vast' && !h.online)
  const homeUp = home.filter((h) => h.online).length
  const passes = summary.passes.filter((p) => p.listed > p.done)
  return (
    <>
      <section className="section" style={{ paddingTop: 'var(--s6)' }}>
        <header>
          <h2>At home</h2>
          <p>
            {num(homeUp)} of {num(home.length)} online. Updated {ago(summary.collector.finished)}.
          </p>
        </header>
        <div className="hosts">
          {home.map((h) => (
            <HostCard key={h.id} h={h} />
          ))}
        </div>
      </section>

      <section className="section">
        <header>
          <h2>Rented boxes</h2>
          <p>
            {rented.length ? `${num(rented.length)} running. ` : 'None running. '}Cheap GB10s on Vast.ai, rented only below
            $0.03/h.
          </p>
        </header>
        {rented.length > 0 && (
          <div className="hosts" style={{ marginBottom: 'var(--s4)' }}>
            {rented.map((h) => (
              <HostCard key={h.id} h={h} />
            ))}
          </div>
        )}
        <div className="panel note">
          The rental controller is {summary.vast.controller ?? 'unknown'}.{' '}
          {summary.vast.spend ? `It has ${summary.vast.spend.replace(/^spent/, 'spent')}.` : ''} Results from rented boxes
          count only after their proofs are checked at home.
        </div>
      </section>

      {passes.length > 0 && (
        <section className="section">
          <header>
            <h2>Whole-family passes in progress</h2>
          </header>
          <div className="hosts">
            {passes.map((p) => (
              <article className="host" key={p.run}>
                <div className="host-head">
                  <h3>{p.run}</h3>
                  <span className="host-meta num">{num(p.cap)} CPU-s each</span>
                </div>
                <div className="job">
                  <div className="row">
                    <span>
                      {num(p.done)} of {num(p.listed)} families
                    </span>
                    <span className="num muted">{num(p.refuted)} refuted</span>
                  </div>
                  <div className="bar">
                    <i style={{ width: `${(100 * p.done) / p.listed}%`, background: 'var(--st-sample)' }} />
                  </div>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      {ended.length > 0 && (
        <section className="section">
          <header>
            <h2>Ended rentals</h2>
            <p>Rented boxes released or outbid in the last day</p>
          </header>
          <div className="hosts">
            {ended.map((h) => (
              <HostCard key={h.id} h={h} compact />
            ))}
          </div>
        </section>
      )}

      <section className="section">
        <header>
          <h2>Reporting in</h2>
        </header>
        <p className="note">
          Every five minutes the console reads the results on the M4 and asks the M1 and the rental controller what they
          are running. A machine can also report for itself: it posts a heartbeat to <code>/api/hosts/ID/heartbeat</code>{' '}
          and its own report wins while it is fresh. Writes need the console's token, so the public page stays read-only.
        </p>
      </section>
    </>
  )
}
