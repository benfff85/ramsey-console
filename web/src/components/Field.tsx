import { useMemo, useState } from 'react'
import type { FamilyRow } from '../types'
import { STATES, STATE_LABEL, stateOf, orderOf, HOST_LABEL, type State } from '../model'
import { familyHref, go } from '../api'
import { num, hours } from '../format'
import { useWidth } from './useWidth'

const ORDER_TITLE: Record<string, string> = {
  '282': '282 vertices',
  '283': '283 vertices',
  '284': '284 vertices',
  '285': '285 vertices',
  '286': '286 vertices',
  other: 'Other families',
}

/**
 * The family field: one square per family, a row per vertex count, sorted from certified to not started so each
 * row reads as a fine-grained stacked bar. Tap a square to open that family.
 */
export function Field({ rows }: { rows: FamilyRow[] }) {
  const groups = useMemo(() => {
    const g = new Map<string, { r: FamilyRow; s: State }[]>()
    for (const r of rows) {
      const k = orderOf(r)
      if (!g.has(k)) g.set(k, [])
      g.get(k)!.push({ r, s: stateOf(r) })
    }
    const rank = (s: State) => STATES.indexOf(s)
    for (const list of g.values()) list.sort((a, b) => rank(a.s) - rank(b.s) || a.r.name.localeCompare(b.r.name))
    return ['282', '283', '284', '285', '286', 'other'].filter((k) => g.has(k)).map((k) => [k, g.get(k)!] as const)
  }, [rows])

  return (
    <div className="field">
      {groups.map(([k, list]) => (
        <FieldRow key={k} order={k} list={list} />
      ))}
    </div>
  )
}

function FieldRow({ order, list }: { order: string; list: { r: FamilyRow; s: State }[] }) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [tip, setTip] = useState<{ x: number; y: number; i: number } | null>(null)
  const cell = width < 520 ? 8 : 10
  const gap = 2
  const cols = Math.max(10, Math.floor((width + gap) / (cell + gap)))
  const rowsN = Math.ceil(list.length / cols)
  const h = rowsN * (cell + gap) - gap
  const certified = list.filter((x) => x.s === 'certified').length
  const solved = list.filter((x) => x.s === 'sample').length
  const at = (e: React.PointerEvent<SVGSVGElement> | React.MouseEvent<SVGSVGElement>) => {
    const box = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
    const x = e.clientX - box.left
    const y = e.clientY - box.top
    const c = Math.floor(x / (cell + gap))
    const r = Math.floor(y / (cell + gap))
    const i = r * cols + c
    return c < cols && i >= 0 && i < list.length ? { i, x, y } : null
  }
  const hit = tip ? list[tip.i] : null
  return (
    <section className="field-row" aria-label={ORDER_TITLE[order]}>
      <div className="field-head">
        <h3>
          <a href={`#/families?n=${order}`}>{ORDER_TITLE[order]}</a>
        </h3>
        <span className="num">
          {num(certified)} certified{solved ? `, ${num(solved)} on a 5% sample` : ''} of {num(list.length)}.{' '}
          <a href={`#/families?n=${order}`}>List them</a>
        </span>
      </div>
      <div ref={ref} style={{ position: 'relative' }}>
        <svg
          height={h}
          viewBox={`0 0 ${cols * (cell + gap) - gap} ${h}`}
          preserveAspectRatio="xMinYMin meet"
          onPointerMove={(e) => {
            const p = at(e)
            setTip(p ? { x: p.x, y: p.y, i: p.i } : null)
          }}
          onPointerLeave={() => setTip(null)}
          onClick={(e) => {
            const p = at(e)
            if (p) go(familyHref(list[p.i].r.name).slice(1))
          }}
          role="img"
          aria-label={`${ORDER_TITLE[order]}: ${STATES.map((s) => `${list.filter((x) => x.s === s).length} ${STATE_LABEL[s].toLowerCase()}`).join(', ')}`}
        >
          {list.map(({ r, s }, i) => (
            <rect
              key={r.name}
              className={s === 'running' ? 'run' : undefined}
              x={(i % cols) * (cell + gap)}
              y={Math.floor(i / cols) * (cell + gap)}
              width={cell}
              height={cell}
              rx={1.5}
              fill={`var(--st-${s})`}
              stroke={s === 'unstarted' ? 'var(--rule-strong)' : s === 'queued' ? 'var(--st-running)' : undefined}
              strokeWidth={s === 'unstarted' ? 0.8 : s === 'queued' ? 1.4 : undefined}
            />
          ))}
        </svg>
        {hit && tip && (
          <div className="tip" style={{ left: Math.min(Math.max(tip.x, 110), width - 110), top: tip.y - 4 }}>
            <b>{hit.r.name}</b>
            <br />
            {STATE_LABEL[hit.s]}
            {hit.r.running.length > 0 && ` on ${hit.r.running.map(HOST_LABEL).join(', ')}`}
            {hit.s === 'queued' && hit.r.claimed?.length ? `, claimed by ${hit.r.claimed.map(HOST_LABEL).join(', ')}` : ''}
            <br />
            <span className="num">{hours(hit.r.cpu_s)} CPU-h</span>
          </div>
        )}
      </div>
    </section>
  )
}
