import type { FamilyRow } from './types'

/** What a family's cell shows. Closed (every proof checked) and solved (certified on a 5% sample) are different verdicts, never merged. */
export type State = 'certified' | 'sample' | 'pending' | 'running' | 'queued' | 'parked' | 'tried' | 'unstarted' | 'zero'

export const STATES: State[] = ['zero', 'certified', 'sample', 'pending', 'running', 'queued', 'parked', 'tried', 'unstarted']

export const STATE_LABEL: Record<State, string> = {
  zero: 'Candidate colouring',
  certified: 'Certified',
  sample: 'Certified (5% sample)',
  pending: 'Refuted, check pending',
  running: 'Solving directly',
  queued: 'Queued',
  parked: 'Parked tree',
  tried: 'Tried, still open',
  unstarted: 'Not started',
}

export const STATE_HELP: Record<State, string> = {
  zero: 'A solver reported a colouring with no one-colour K8. It means nothing until it is verified independently.',
  certified: 'Closed: refuted, and every proof was checked by an independent checker (or it follows from a family that was).',
  sample: 'Solved by a cube tree that covers the whole family; a random 5% of its leaf proofs were checked.',
  pending: 'The solver refuted it; the proof check has not finished.',
  running: 'A solver is working on it right now.',
  queued: 'Lined up in a whole-family pass, or claimed in a rented box’s current batch.',
  parked: 'A cube tree was started and saved; it waits for more time.',
  tried: 'Whole-family passes or a triage tree ran without a verdict.',
  unstarted: 'Only the 30-second first-pass screen has run.',
}

export function stateOf(r: Pick<FamilyRow, 'status' | 'cert'>): State {
  switch (r.status) {
    case 'zero':
      return 'zero'
    case 'closed':
      return 'certified'
    case 'solved':
      return 'sample'
    case 'refuted':
      return 'pending'
    case 'running':
      return 'running'
    case 'queued':
      return 'queued'
    case 'parked':
      return 'parked'
    case 'tried':
      return 'tried'
    default:
      return 'unstarted'
  }
}

export function stillSearching(r: FamilyRow): boolean {
  return ['running', 'queued', 'parked', 'tried', 'unstarted'].includes(stateOf(r))
}

export const STATUS_OPTIONS: [string, string][] = [
  ['searching', 'Still searching'],
  ['zero', 'Candidate colouring'],
  ['closed', 'Closed (certified)'],
  ['solved', 'Certified (5% sample)'],
  ['refuted', 'Refuted, check pending'],
  ['running', 'Running'],
  ['queued', 'Queued'],
  ['parked', 'Parked'],
  ['tried', 'Tried'],
  ['not started', 'Not started'],
]

export const CERT_OPTIONS: [string, string][] = [
  ['full', 'Full check'],
  ['sample', '5% sample'],
  ['pending', 'Check pending'],
  ['none', 'None'],
]

export const CERT_LABEL: Record<string, string> = {
  full: 'Full check',
  sample: '5% sample',
  pending: 'Check pending',
  none: 'Not certified',
}

export const ORDERS = ['282', '283', '284', '285', '286', 'other'] as const

export function orderOf(r: FamilyRow): string {
  return r.cls === 'wave 3' && r.n ? String(r.n) : 'other'
}

/** A plain reading of a wave-3 name such as y336_168-112_f2_a113. */
export function readName(r: FamilyRow): string {
  if (r.orbits && r.group) {
    const orb = r.orbits.length === 1 ? `one orbit of ${r.orbits[0]}` : `orbits of ${listJoin(r.orbits.map(String))}`
    const fixed = r.fixed ? `, plus ${r.fixed} fixed point${r.fixed > 1 ? 's' : ''}` : ''
    const mult = r.mult && r.mult !== 1 ? `; multiplier ×${r.mult}` : '; no multiplier'
    return `${r.n} vertices. The cyclic group of order ${r.group} rotates ${orb}${fixed}${mult}.`
  }
  if (r.name.startsWith('c')) return `${r.n ?? ''} vertices. A Cayley family.`.trim()
  if (r.name.startsWith('g')) return `${r.n ?? ''} vertices. A coset family.`.trim()
  if (r.name.startsWith('z')) return `A circulant family on Z_${r.n ?? '?'}.`
  return `A ${r.cls} family.`
}

function listJoin(xs: string[]): string {
  return xs.length <= 2 ? xs.join(' and ') : xs.slice(0, -1).join(', ') + ' and ' + xs[xs.length - 1]
}

/** What a status change did to a family, as the feeds phrase it ("y… started running on M1"). */
export const STATUS_VERB: Record<string, string> = {
  closed: 'was certified',
  solved: 'was certified on a 5% sample',
  refuted: 'was refuted',
  running: 'started running',
  parked: 'parked',
  tried: 'ran out of time',
  queued: 'was queued',
  zero: 'reported a candidate colouring',
  'not started': 'reset',
}

export const HOST_LABEL = (id: string | null | undefined): string => {
  if (!id) return ''
  if (id === 'm4') return 'M4 Max'
  if (id === 'm1') return 'M1'
  if (id === 'gb10') return 'GB10'
  if (id === 'vast') return 'Vast'
  if (id.startsWith('gb10-')) return 'GB10 ' + id.slice(-4)
  return id
}

export const TECH_LABEL: Record<string, string> = {
  screen: 'Screen',
  sweep: 'Zero sweep',
  'pass 300 s': 'Pass 300 s',
  'pass 1200 s': 'Pass 1,200 s',
  'pass 3600 s': 'Pass 3,600 s',
  'cube tree': 'Cube tree',
  triage: 'Triage',
  restriction: 'Restriction',
  check: 'Proof check',
  run: 'Long run',
}
