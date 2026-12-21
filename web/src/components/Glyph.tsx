import type { State } from '../model'
import { STATE_LABEL } from '../model'

/** A status mark that carries meaning by shape as well as colour (check, half-check, hourglass, pulse, pause…). */
export function Glyph({ state, size = 16 }: { state: State; size?: number }) {
  const c = `var(--st-${state})`
  const ink = state === 'unstarted' ? 'var(--ink-3)' : '#fff'
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" role="img" aria-label={STATE_LABEL[state]} style={{ flex: 'none' }}>
      {state === 'unstarted' || state === 'queued' ? (
        <rect x="1.5" y="1.5" width="13" height="13" rx="3" fill="none" stroke={state === 'queued' ? 'var(--st-running)' : 'var(--ink-3)'} strokeWidth="1.6" />
      ) : (
        <rect x="1" y="1" width="14" height="14" rx="3.5" fill={c} />
      )}
      {state === 'certified' && <path d="M4.2 8.3l2.4 2.4 5.2-5.4" fill="none" stroke={ink} strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" />}
      {state === 'sample' && <path d="M4.2 8.3l2.4 2.4 5.2-5.4" fill="none" stroke={ink} strokeWidth="1.7" strokeLinecap="round" strokeDasharray="2 1.6" />}
      {state === 'pending' && <path d="M5 4h6M5 12h6M5.6 4.2c0 2.4 4.8 2.6 4.8 3.8s-4.8 1.4-4.8 3.8" fill="none" stroke="var(--ink)" strokeWidth="1.4" strokeLinecap="round" />}
      {state === 'running' && <path d="M6 4.6v6.8L11.4 8z" fill={ink} />}
      {state === 'queued' && <path d="M8 4.8V8l2.2 1.6" fill="none" stroke="var(--st-running)" strokeWidth="1.6" strokeLinecap="round" />}
      {state === 'parked' && <path d="M6 5v6M10 5v6" stroke="var(--ink)" strokeWidth="1.8" strokeLinecap="round" />}
      {state === 'tried' && <path d="M4.5 8h7" stroke={ink} strokeWidth="1.8" strokeLinecap="round" />}
      {state === 'zero' && <path d="M8 3.5v5.2M8 11.6v.4" stroke={ink} strokeWidth="2" strokeLinecap="round" />}
    </svg>
  )
}
