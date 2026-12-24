import { useState } from 'react'
import { useWidth } from './useWidth'
import { num } from '../format'

export interface Series {
  key: string
  label: string
  color: string
}

function niceMax(v: number): number {
  if (v <= 0) return 1
  const p = Math.pow(10, Math.floor(Math.log10(v)))
  const m = v / p
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10) * p
}

const ticks = (max: number, n = 4) => Array.from({ length: n + 1 }, (_, i) => (max * i) / n)
const short = (v: number) => (v >= 10000 ? `${Math.round(v / 1000)}k` : v >= 1000 ? `${(v / 1000).toFixed(1)}k` : num(Math.round(v)))

export function Legend({ series }: { series: Series[] }) {
  return (
    <ul className="chart-legend">
      {series.map((s) => (
        <li key={s.key}>
          <span className="sw" style={{ background: s.color }} />
          {s.label}
        </li>
      ))}
    </ul>
  )
}

/** Stacked bars, one per category on the x axis; per-bar hover tooltip. 2px surface gaps between segments. */
export function StackedBars({
  data,
  xKey,
  series,
  xLabel,
  unit,
  height = 220,
  fmt,
}: {
  data: Record<string, number | string>[]
  xKey: string
  series: Series[]
  xLabel: (x: string) => string
  unit: string
  height?: number
  /** how to write a value on the axis and in the tooltip (default: whole numbers) */
  fmt?: (v: number) => string
}) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const write = fmt ?? ((v: number) => num(Math.round(v)))
  const padL = 40
  const padB = 22
  const plotW = Math.max(100, width - padL)
  const plotH = height - padB
  const totals = data.map((d) => series.reduce((a, s) => a + (Number(d[s.key]) || 0), 0))
  const max = niceMax(Math.max(...totals, 0))
  const step = plotW / Math.max(1, data.length)
  const bw = Math.max(3, Math.min(28, step * 0.68))
  const y = (v: number) => plotH - (v / max) * plotH
  const every = Math.max(1, Math.ceil(data.length / Math.max(2, Math.floor(plotW / 64))))
  const h = hover != null ? data[hover] : null
  return (
    <div className="chart" ref={ref}>
      <svg height={height} onPointerLeave={() => setHover(null)}>
        <g className="grid">
          {ticks(max).map((t) => (
            <line key={t} x1={padL} x2={padL + plotW} y1={y(t)} y2={y(t)} />
          ))}
        </g>
        <g className="axis">
          {ticks(max).map((t) => (
            <text key={t} x={padL - 6} y={y(t) + 4} textAnchor="end">
              {fmt ? fmt(t) : short(t)}
            </text>
          ))}
          {data.map((d, i) =>
            i % every === 0 ? (
              <text key={i} x={padL + step * i + step / 2} y={height - 5} textAnchor="middle">
                {xLabel(String(d[xKey]))}
              </text>
            ) : null,
          )}
        </g>
        {data.map((d, i) => {
          let acc = 0
          const x = padL + step * i + (step - bw) / 2
          const segs = series
            .map((s) => ({ s, v: Number(d[s.key]) || 0 }))
            .filter((p) => p.v > 0)
          return (
            <g key={i} opacity={hover == null || hover === i ? 1 : 0.55}>
              {segs.map(({ s, v }, j) => {
                const y0 = y(acc)
                acc += v
                const y1 = y(acc)
                const top = j === segs.length - 1
                const hgt = Math.max(0, y0 - y1 - (top ? 0 : 2))
                return top ? (
                  <path
                    key={s.key}
                    d={roundTop(x, y1, bw, hgt, Math.min(4, bw / 2, hgt))}
                    fill={s.color}
                  />
                ) : (
                  <rect key={s.key} x={x} y={y1 + 2} width={bw} height={Math.max(0, hgt)} fill={s.color} />
                )
              })}
              <rect
                x={padL + step * i}
                y={0}
                width={step}
                height={plotH}
                fill="transparent"
                onPointerEnter={() => setHover(i)}
                onPointerDown={() => setHover(i)}
              />
            </g>
          )
        })}
        <line className="baseline" x1={padL} x2={padL + plotW} y1={plotH} y2={plotH} />
      </svg>
      {h && hover != null && (
        <div className="tip" style={{ left: Math.min(Math.max(padL + step * hover + step / 2, 100), width - 100), top: y(totals[hover]) }}>
          <b>{xLabel(String(h[xKey]))}</b>
          {series
            .filter((s) => Number(h[s.key]) > 0)
            .map((s) => (
              <div key={s.key}>
                <span className="sw" style={{ background: s.color, marginRight: 6 }} />
                {s.label}: <span className="num">{write(Number(h[s.key]))}</span> {unit}
              </div>
            ))}
          {series.length > 1 && (
            <div className="num">
              Total {write(totals[hover])} {unit}
            </div>
          )}
          {typeof h.note === 'string' && <div className="num">{h.note}</div>}
        </div>
      )}
    </div>
  )
}

function roundTop(x: number, y: number, w: number, h: number, r: number) {
  if (h <= 0) return ''
  r = Math.max(0, r)
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`
}

/** Stacked area over time with a crosshair tooltip (cumulative series). */
export function StackedArea({
  data,
  series,
  xLabel,
  unit,
  height = 240,
}: {
  data: Record<string, number | string>[]
  series: Series[]
  xLabel: (x: string) => string
  unit: string
  height?: number
}) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const padL = 44
  const padB = 22
  const padR = 8
  const plotW = Math.max(100, width - padL - padR)
  const plotH = height - padB
  const n = data.length
  const totals = data.map((d) => series.reduce((a, s) => a + (Number(d[s.key]) || 0), 0))
  const max = niceMax(Math.max(...totals, 0))
  const x = (i: number) => padL + (n <= 1 ? plotW / 2 : (plotW * i) / (n - 1))
  const y = (v: number) => plotH - (v / max) * plotH
  const stacks: number[][] = []
  data.forEach((d, i) => {
    let acc = 0
    stacks[i] = series.map((s) => (acc += Number(d[s.key]) || 0))
  })
  const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(plotW / 70))))
  const h = hover != null ? data[hover] : null
  return (
    <div className="chart" ref={ref}>
      <svg
        height={height}
        onPointerMove={(e) => {
          const bx = e.currentTarget.getBoundingClientRect()
          const px = e.clientX - bx.left
          const i = Math.round(((px - padL) / plotW) * (n - 1))
          setHover(i >= 0 && i < n ? i : null)
        }}
        onPointerLeave={() => setHover(null)}
      >
        <g className="grid">
          {ticks(max).map((t) => (
            <line key={t} x1={padL} x2={padL + plotW} y1={y(t)} y2={y(t)} />
          ))}
        </g>
        <g className="axis">
          {ticks(max).map((t) => (
            <text key={t} x={padL - 6} y={y(t) + 4} textAnchor="end">
              {short(t)}
            </text>
          ))}
          {data.map((d, i) =>
            i % every === 0 ? (
              <text key={i} x={x(i)} y={height - 5} textAnchor="middle">
                {xLabel(String(d.day))}
              </text>
            ) : null,
          )}
        </g>
        {series.map((s, k) => {
          const top = data.map((_, i) => `${x(i)},${y(stacks[i][k])}`)
          const bottom = data.map((_, i) => `${x(i)},${y(k ? stacks[i][k - 1] : 0)}`).reverse()
          return (
            <g key={s.key}>
              <polygon points={[...top, ...bottom].join(' ')} fill={s.color} opacity={0.9} />
              <polyline points={top.join(' ')} fill="none" stroke="var(--surface)" strokeWidth={1.5} />
            </g>
          )
        })}
        <line className="baseline" x1={padL} x2={padL + plotW} y1={plotH} y2={plotH} />
        {hover != null && <line className="cross" x1={x(hover)} x2={x(hover)} y1={0} y2={plotH} />}
      </svg>
      {h && hover != null && (
        <div className="tip" style={{ left: Math.min(Math.max(x(hover), 100), width - 100), top: y(totals[hover]) }}>
          <b>{xLabel(String(h.day))}</b>
          {[...series].reverse().map((s) => (
            <div key={s.key}>
              <span className="sw" style={{ background: s.color, marginRight: 6 }} />
              {s.label}: <span className="num">{num(Number(h[s.key]) || 0)}</span>
            </div>
          ))}
          <div className="num">
            Total {num(totals[hover])} {unit}
          </div>
        </div>
      )}
    </div>
  )
}

/** One horizontal stacked bar (a part-of-whole), with 2px gaps. */
export function HStack({ parts, height = 10 }: { parts: { key: string; value: number; color: string; label: string }[]; height?: number }) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1
  return (
    <div className="bar" style={{ height }} role="img" aria-label={parts.map((p) => `${p.label} ${num(Math.round(p.value))}`).join(', ')}>
      {parts
        .filter((p) => p.value > 0)
        .map((p) => (
          <i key={p.key} title={`${p.label}: ${num(Math.round(p.value))}`} style={{ width: `${(100 * p.value) / total}%`, background: p.color }} />
        ))}
    </div>
  )
}
