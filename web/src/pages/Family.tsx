import type { FamilyDetail, ConsoleEvent } from '../types'
import { familyHref, useResource } from '../api'
import { Glyph } from '../components/Glyph'
import { HStack, Legend } from '../components/Charts'
import { CERT_LABEL, HOST_LABEL, STATE_HELP, STATE_LABEL, STATUS_VERB, readName, stateOf } from '../model'
import { ago, day, dayTime, hours, num } from '../format'

const CPU_GROUPS: { key: string; label: string; color: string; parts: string[] }[] = [
  { key: 'tree', label: 'Cube trees', color: 'var(--c1)', parts: ['tree', 'triage'] },
  { key: 'pass', label: 'Whole-family passes', color: 'var(--c2)', parts: ['pass', 'run'] },
  { key: 'screen', label: 'Screens', color: 'var(--c3)', parts: ['screen', 'sweep'] },
]

const sentence = (x: string) => x.charAt(0).toUpperCase() + x.slice(1)

const CLOSED_LABEL: Record<string, string> = { closed: 'Certified', solved: 'Certified (5% sample)', refuted: 'Refuted', zero: 'Reported' }

export function Family({ name }: { name: string }) {
  const { data, error } = useResource<{ family: FamilyDetail; pushed: ConsoleEvent[] }>(`/api/families/${encodeURIComponent(name)}`)
  if (error && !data) return <p className="err">{error === 'Not found.' ? `No family is called ${name}.` : error}</p>
  if (!data) return <p className="empty" style={{ paddingTop: 'var(--s6)' }}>Loading {name}…</p>
  const f = data.family
  const s = stateOf(f)
  const cpu = CPU_GROUPS.map((g) => ({ ...g, value: g.parts.reduce((a, p) => a + (f.cpu_parts[p] ?? 0), 0) })).filter((g) => g.value > 0)
  const trees = f.trees.filter((t) => t.kind === 'tree')
  const triage = f.trees.filter((t) => t.kind === 'triage')
  const runningOn = f.running.map(HOST_LABEL).join(', ')
  // the tree being worked on now: the latest one on a machine that is running this family
  const live = trees
    .filter((t) => f.running.includes(t.host))
    .reduce<(typeof trees)[number] | null>((a, t) => (!a || (t.last ?? '') > (a.last ?? '') ? t : a), null)
  // what was tried and what changed, oldest first: the collector's steps and the console's own status log
  const timeline = [
    ...f.events.map((e) => ({ t: e.t ?? e.start ?? '', kind: 'step' as const, e })),
    ...data.pushed.map((e) => ({ t: e.t, kind: 'pushed' as const, e })),
  ].sort((a, b) => (a.t < b.t ? -1 : a.t > b.t ? 1 : 0))
  const third = !trees.length ? 'Hit the time cap' : triage.length ? 'Pending (triage: hit the time cap)' : 'Pending'
  return (
    <>
      <a className="back" href="#/families">
        All families
      </a>
      <h1 className="fam-title">{f.name}</h1>
      <p className="reading">
        {readName(f)}
        {f.parts ? ` The solver picks a colour for each of its ${num(f.parts)} parts.` : ''}
      </p>
      <div className="badges">
        <span className="badge">
          <Glyph state={s} />
          {STATE_LABEL[s]}
          {f.running.length > 0 && ` on ${runningOn}`}
        </span>
        <span className="badge">
          {f.status === 'zero' && f.cert !== 'none' ? `${CERT_LABEL[f.cert] ?? f.cert} on record, in conflict` : CERT_LABEL[f.cert] ?? f.cert}
        </span>
        {f.claimed && f.claimed.length > 0 && <span className="badge">Claimed by {f.claimed.map(HOST_LABEL).join(', ')}</span>}
        {f.queued.length > 0 && <span className="badge">Listed in {f.queued.join(', ')}</span>}
      </div>
      <p className="reading">
        {f.cert_detail || (s === 'running' && runningOn ? `A solver on the ${runningOn} is working on it right now.` : STATE_HELP[s])}
        {f.parent ? (
          <>
            {' '}
            Parent: <a href={familyHref(f.parent)}>{f.parent}</a>.
          </>
        ) : f.parent_name ? (
          ` ${f.parent_name} is a smaller family inside this one, outside the families listed here. This family contains it, so it cannot have a colouring either.`
        ) : null}
      </p>
      {f.candidates?.length > 0 && (
        <div className="alarm" role="alert">
          <b>Candidate colouring reported — independent verification required.</b>
          <ul>
            {f.candidates.map((c, i) => (
              <li key={i}>
                {c.t ? dayTime(c.t) : 'undated'}
                {c.host ? `, ${HOST_LABEL(c.host)}` : ''}
                {c.run ? `, ${c.run}` : ''}: <span className="evidence-inline">{c.source}</span>
              </li>
            ))}
          </ul>
          {f.conflict && <p>The records disagree: this family is {f.conflict}. Review both before trusting either.</p>}
        </div>
      )}

      <section className="section" style={{ paddingTop: 'var(--s5)' }}>
        <dl className="facts panel">
          <div>
            <dt>Vertices</dt>
            <dd>{f.n ?? '—'}</dd>
          </div>
          <div>
            <dt>Parts</dt>
            <dd>{num(f.parts)}</dd>
          </div>
          <div>
            <dt>CPU-hours</dt>
            <dd>{hours(f.cpu_s)}</dd>
          </div>
          <div>
            <dt>Last worked</dt>
            <dd>{f.running.length ? 'Now' : f.last_t ? day(f.last_t) : '—'}</dd>
          </div>
          <div>
            <dt>{CLOSED_LABEL[f.status] ?? 'Closed'}</dt>
            <dd>
              {f.closed_t ? day(f.closed_t) : '—'}
              {f.closed_t_source === 'parent' && <span className="faint"> (parent)</span>}
              {f.closed_t_source === 'accepted' && <span className="faint"> (accepted)</span>}
            </dd>
          </div>
          <div>
            <dt>Machines</dt>
            <dd style={{ fontWeight: 500, fontSize: 14 }}>{f.hosts.map(HOST_LABEL).join(', ') || '—'}</dd>
          </div>
        </dl>
      </section>

      {cpu.length > 0 && (
        <section className="section" style={{ paddingTop: 'var(--s5)' }}>
          <header>
            <h3>Where the compute went</h3>
            <p className="num">{hours(f.cpu_s)} CPU-hours in all</p>
          </header>
          <Legend series={cpu.map((c) => ({ key: c.key, label: `${c.label} ${hours(c.value)} h`, color: c.color }))} />
          <HStack parts={cpu.map((c) => ({ key: c.key, value: c.value, color: c.color, label: c.label }))} height={14} />
          <p className="note" style={{ marginTop: 8 }}>
            Measured solver CPU from the run records; a retried cube counts every attempt.
            {f.check_est_s
              ? ` Checking its proofs took roughly ${hours(f.check_est_s)} CPU-hours more (an estimate from the solve time, not included above).`
              : ''}
          </p>
        </section>
      )}

      <div className="grid2 section" style={{ paddingTop: 'var(--s5)' }}>
        <section>
          <header style={{ marginBottom: 'var(--s3)' }}>
            <h3>What was tried</h3>
          </header>
          <ol className="timeline panel">
            {timeline.map((x, i) =>
              x.kind === 'step' ? (
                <li key={i}>
                  <span className="when">{x.e.t ? dayTime(x.e.t) : 'undated'}</span>
                  <span className="what">
                    <b>{x.e.label}</b>
                    {x.e.result && (
                      <> — {live && x.e.kind === 'tree' && x.e.host === live.host && x.e.t === live.last ? 'running now' : x.e.result}</>
                    )}
                    <div className="meta">
                      {[x.e.cpu_s ? `${hours(x.e.cpu_s)} CPU-h` : null, x.e.host ? HOST_LABEL(x.e.host) : null, x.e.detail ?? null, x.e.run ?? null]
                        .filter(Boolean)
                        .join('. ')}
                    </div>
                  </span>
                </li>
              ) : (
                <li key={i}>
                  <span className="when">{dayTime(x.e.t)}</span>
                  <span className="what">
                    <b>{x.e.kind === 'status' ? sentence(STATUS_VERB[x.e.to ?? ''] ?? `became ${x.e.to}`) : x.e.kind}</b>
                    {x.e.kind !== 'status' && x.e.result && <> — {x.e.result}</>}
                    <div className="meta">{[HOST_LABEL(x.e.host), x.e.detail].filter(Boolean).join('. ')}</div>
                  </span>
                </li>
              ),
            )}
          </ol>
        </section>
        <section>
          <header style={{ marginBottom: 'var(--s3)' }}>
            <h3>{trees.length ? (trees.length === 1 ? 'Cube tree' : `${trees.length} cube trees`) : 'Cube trees'}</h3>
          </header>
          {trees.length + triage.length === 0 ? (
            <p className="panel note">No cube tree was used. This family was handled as a whole.</p>
          ) : (
            <div className="trees panel">
              <Legend
                series={[
                  { key: 'c', label: 'Closed cubes', color: 'var(--st-sample)' },
                  { key: 's', label: 'Split further', color: 'var(--st-tried)' },
                  { key: 'p', label: third, color: 'var(--st-parked)' },
                ]}
              />
              {[...trees, ...triage].map((t) => (
                <div className="tree" key={t.dir}>
                  <h4>
                    <span>
                      {t.kind === 'triage'
                        ? 'Triage tree'
                        : t.ledger_cert === 'full'
                          ? 'Certified tree'
                          : t.ledger_cert === 'sample'
                            ? 'Certified tree (5% sample)'
                            : trees.length > 1 && !t.selected
                              ? 'Earlier attempt'
                              : 'Cube tree'}{' '}
                      {t.runner !== t.kind ? <span className="faint">({t.runner})</span> : null}
                    </span>
                    <span className="num muted">{hours(t.measured_cpu_s ?? t.cpu_s)} CPU-h</span>
                  </h4>
                  <HStack
                    parts={[
                      { key: 'c', value: t.closed, color: 'var(--st-sample)', label: 'Closed' },
                      { key: 's', value: t.split, color: 'var(--st-tried)', label: 'Split' },
                      { key: 'p', value: t.pending, color: 'var(--st-parked)', label: t.kind === 'triage' ? 'Hit the time cap' : 'Pending' },
                    ]}
                  />
                  <div className="meta num">
                    {t.kind === 'triage' ? (
                      <>
                        {num(t.nodes)} sampled cubes at depth {t.depth}: {num(t.closed)} closed, {num(t.pending)} hit the time cap.
                        {t.estimate_cpu_s
                          ? ` The whole tree needs ${t.estimate_lower_bound ? 'at least' : 'about'} ${hours(t.estimate_cpu_s)} CPU-hours.`
                          : ''}{' '}
                      </>
                    ) : (
                      <>
                        {num(t.nodes)} cubes: {num(t.closed)} closed, {num(t.split)} split, {num(t.pending)} pending. Depth {t.depth}.{' '}
                      </>
                    )}
                    {HOST_LABEL(t.host)},{' '}
                    {t === live
                      ? `started ${day(t.first ?? t.last ?? '')}, running now`
                      : t.first
                        ? `${day(t.first)} to ${day(t.last)}`
                        : `last ${ago(t.last)}`}
                    .
                    {t.full_checked ? ' Every leaf proof checked.' : t.sample_checked ? ' 5% of leaf proofs checked.' : ''}
                    {t.open ? ' Left open.' : ''}
                    {t.measured_cpu_s != null && t.measured_cpu_s > t.cpu_s && (
                      <> Includes {num(Math.round(t.measured_cpu_s - t.cpu_s))} CPU-seconds from attempts beyond the saved tree total.</>
                    )}
                    {t.cpu_mismatch ? ` Its nodes add up to ${hours(t.cpu_s)} CPU-h, the ledger says ${hours(t.ledger_cpu_s ?? 0)}.` : ''}
                  </div>
                </div>
              ))}
            </div>
          )}
          {f.evidence && <p className="evidence">Evidence: {f.evidence}</p>}
          {f.runner_msg && <p className="evidence">Runner: {f.runner_msg}</p>}
        </section>
      </div>
    </>
  )
}
