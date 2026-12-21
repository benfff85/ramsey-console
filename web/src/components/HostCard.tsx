import type { Host } from '../types'
import { ago, num } from '../format'

export function HostCard({ h, compact = false }: { h: Host; compact?: boolean }) {
  const lanes = h.lanes_target ?? h.cores ?? 0
  const known = h.busy != null
  const busy = Math.min(h.busy ?? 0, lanes)
  const where =
    h.kind === 'vast'
      ? `Rented${h.region ? ` in ${regionName(h.region)}` : ''}${h.rate_per_h ? `, $${h.rate_per_h.toFixed(3)}/h` : ''}`
      : 'Home'
  const state = h.phase === 'ended' ? 'Ended' : h.online ? 'Online' : h.stale ? 'No report' : 'Offline'
  return (
    <article className={`host${h.online ? '' : ' off'}`}>
      <div className="host-head">
        <h3>{h.name}</h3>
        <span className="host-meta">
          <span className={`dot${h.online ? '' : ' off'}`} style={{ display: 'inline-block', marginRight: 6 }} />
          {state}
          {h.last_seen && !h.online ? `, ${ago(h.last_seen)}` : ''}
        </span>
      </div>
      <div className="host-meta">
        {where}
        {h.source === 'push' ? '. Reports itself.' : ''}
      </div>
      {lanes > 0 && (
        <div>
          <div className="lanes" style={{ ['--n' as string]: lanes }} role="img" aria-label={`${busy} of ${lanes} lanes busy`}>
            {Array.from({ length: lanes }, (_, i) => (
              <i key={i} className={i < busy ? 'on' : undefined} />
            ))}
          </div>
          <div className="host-meta" style={{ marginTop: 4 }}>
            {known ? (
              <>
                <span className="num">
                  {busy} of {lanes}
                </span>{' '}
                solver lanes busy
              </>
            ) : (
              'Lane use not read this time'
            )}
          </div>
        </div>
      )}
      {h.jobs.map((j, i) => (
        <div className="job" key={i}>
          <div className="row">
            <span>{j.label}</span>
            {j.total ? (
              <span className="num muted">
                {num(j.done ?? 0)} / {num(j.total)}
              </span>
            ) : j.claimed ? (
              <span className="num muted">{num(j.claimed)} assigned</span>
            ) : null}
          </div>
          {j.total ? (
            <div className="bar">
              <i style={{ width: `${(100 * (j.done ?? 0)) / j.total}%`, background: 'var(--st-sample)' }} />
            </div>
          ) : null}
          {j.detail ? (
            <span className="faint" style={{ fontSize: 12.5 }}>
              {j.detail}
            </span>
          ) : null}
          {j.refuted != null && j.total ? (
            <span className="faint" style={{ fontSize: 12.5 }}>
              {num(j.refuted)} refuted so far
            </span>
          ) : null}
          {j.trees && <span className="faint" style={{ fontSize: 12.5 }}>{j.trees.join(', ')}</span>}
        </div>
      ))}
      {!compact && (
        <dl className="facts">
          {h.load != null && (
            <div>
              <dt>Load</dt>
              <dd>{h.load.toFixed(1)}</dd>
            </div>
          )}
          {h.m4_equiv != null && (
            <div>
              <dt>M4-equivalent cores</dt>
              <dd>{h.kind === 'vast' ? `≈ ${h.m4_equiv}` : h.m4_equiv}</dd>
            </div>
          )}
          {h.up_h != null && (
            <div>
              <dt>Up</dt>
              <dd>{h.up_h.toFixed(1)} h</dd>
            </div>
          )}
          {h.disk_free_gb != null && (
            <div>
              <dt>Disk free</dt>
              <dd>{num(h.disk_free_gb)} GB</dd>
            </div>
          )}
          {h.scratch_free_gb != null && (
            <div>
              <dt>Scratch free</dt>
              <dd>{num(h.scratch_free_gb)} GB</dd>
            </div>
          )}
        </dl>
      )}
      {!compact && h.notes.length > 0 && <div className="note">{h.notes.join(' ')}</div>}
    </article>
  )
}

function regionName(code: string) {
  try {
    return new Intl.DisplayNames(['en'], { type: 'region' }).of(code) ?? code
  } catch {
    return code
  }
}
