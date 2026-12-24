/** closed = full certificate; solved = cube tree checked on a 5% sample; zero = a candidate colouring to verify. */
export type Status = 'zero' | 'closed' | 'solved' | 'refuted' | 'running' | 'queued' | 'parked' | 'tried' | 'not started'
export type Cert = 'full' | 'sample' | 'pending' | 'none'

export interface TreeMini {
  nodes: number
  closed: number
  split: number
  pending: number
  cpu_s: number
  depth: number
  count: number
}

export interface FamilyRow {
  name: string
  n: number | null
  parts: number | null
  cls: string
  status: Status
  cert: Cert
  cpu_s: number
  last_t?: string | null
  closed_t?: string | null
  techniques: string[]
  hosts: string[]
  running: string[]
  claimed?: string[]
  queued: string[]
  group?: number
  orbits?: number[]
  fixed?: number
  mult?: number
  tree?: TreeMini
  /** a restriction's parent, when that family is listed here */
  parent?: string | null
  /** the family a verdict was inherited from, whether or not it is listed here */
  parent_name?: string | null
  /** what decided the verdict: the research ledger, a newer checker line, a tree ledger row, or a restriction */
  cert_source?: 'ledger' | 'checker' | 'tree ledger' | 'restriction' | null
  candidate?: boolean
  /** closed or solved directly (proof, tree) or inherited by restriction */
  via?: 'proof' | 'tree' | 'restriction' | null
}

export interface Candidate {
  t: string | null
  host: string | null
  source: string
  run?: string | null
}

export interface FamilyEvent {
  kind: string
  label: string
  result: string | null
  cpu_s: number | null
  host: string | null
  t: string | null
  start?: string | null
  detail?: string
  evidence?: string
  run?: string
  parent?: string
}

export interface Tree {
  dir: string
  runner: string
  kind: 'tree' | 'triage'
  host: string
  nodes: number
  closed: number
  split: number
  pending: number
  states: Record<string, number>
  cpu_s: number
  measured_cpu_s?: number
  depth: number
  first: string | null
  last: string | null
  sample_checked: boolean
  full_checked: boolean
  open: boolean
  tail: string
  selected?: boolean
  ledger_cert?: 'full' | 'sample' | null
  ledger_cpu_s?: number | null
  cpu_mismatch?: boolean
  from_ledger?: boolean
  full_check_t?: string | null
  estimate_cpu_s?: number          // a triage sample's whole-tree estimate
  estimate_lower_bound?: boolean
}

export interface FamilyDetail extends FamilyRow {
  cert_detail: string
  evidence: string | null
  cpu_parts: Record<string, number>
  check_est_s?: number
  /** where the date comes from: the parent's own date, or the ledger's first acceptance of the deduction */
  closed_t_source?: 'parent' | 'accepted' | null
  candidates: Candidate[]
  conflict?: string | null
  runner_state?: string | null
  runner_msg?: string
  trees: Tree[]
  events: FamilyEvent[]
}

export interface Job {
  label: string
  done?: number
  total?: number
  refuted?: number
  claimed?: number
  detail?: string | null
  trees?: string[]
}

export interface Host {
  id: string
  name: string
  kind: 'home' | 'vast' | string
  cores?: number
  lanes_target?: number
  busy?: number
  online: boolean
  stale?: boolean
  last_seen?: string
  age_s?: number
  source: 'collector' | 'push' | string
  jobs: Job[]
  notes: string[]
  load?: number
  disk_free_gb?: number
  scratch_free_gb?: number
  production_paused?: boolean
  phase?: string
  region?: string
  rate_per_h?: number
  up_h?: number
  m4_equiv?: number
  per_thread?: number
}

export interface ConsoleEvent {
  t: string
  kind: string
  family?: string
  n?: number
  from?: string | null
  to?: string
  cert_from?: string | null
  cert_to?: string
  host?: string | null
  source?: string
  result?: string
  detail?: string
  reported_t?: string | null
  conflict?: string | null
}

export interface PassRow {
  run: string
  cap: number | null
  /** families the pass still had to solve: its list minus those closed by restriction before their turn */
  listed: number
  done: number
  /** listed families closed by restriction before their turn, so never solved */
  skipped?: number
  refuted: number
  candidates?: number
  cpu_h?: number
  hosts?: Record<string, number>
}

export interface Ledger {
  file?: string
  generated?: string | null
  rows?: number
  counts?: Record<string, number>
  open_282?: number
  newer?: { name: string; ledger: string; now: string; cert: string; source: string }[]
}

export interface ToeplitzRow {
  n: number
  L: number
  outcome: string
  cpu_s: number | null
  end: string | null
}

interface ToeplitzArm {
  state: string | null
  stop_reason: string | null
  current: ToeplitzRow | null
  attempts: number
  levels: number
  timeouts: number
  pending_checks: number
  solver_cpu_s: number
  check_cpu_s: number
  budget_s: number | null
  recent: ToeplitzRow[]
}

/** The optional Z1 panel (collector field `toeplitz`, version 1); an older collector sends an empty object. */
export interface Toeplitz {
  v: number
  as_of: string
  stale: boolean
  prefix: ToeplitzArm & { min_checked_L: number | null; next_open_L: number | null }
  reach: ToeplitzArm & { highest_verified_n: number | null; highest_eligible_n: number | null; controls: number }
}

/** The below-282 test: a colouring found, proved to have none, no answer within the time limit, or not tried yet. */
export type BelowOutcome = 'zero' | 'none' | 'timeout' | 'waiting'
export type BelowCount = Record<BelowOutcome, number> & { listed: number }

export interface BelowRow {
  name: string
  n: number
  parts: number
  outcome: BelowOutcome
  cpu_s: number
  host: string | null
  t: string | null
  /** a found colouring was recounted by code that shares nothing with the solver */
  recounted: boolean
}

export interface BelowPage {
  total: number
  rows: BelowRow[]
}

export interface Below282 {
  v: number
  cpu_s: number
  /** families of at most 100 parts: all of them */
  small: BelowCount
  /** families of more than 100 parts: a random sample */
  large: BelowCount
  top: { n: number; name: string; parts: number; t: string | null; host: string | null; recounted: boolean }[]
  /** per size, counts in the order zero, none, timeout, waiting */
  by_n: { n: number; small: number[]; large: number[] }[]
}

/** How many indexed families rest on a proof: [all, at 282 vertices], by the depth of its check. */
export interface OrbitCloses {
  full: [number, number]
  sample: [number, number]
}

export type OrbitState = 'running' | 'checking' | 'pending' | 'full' | 'sampled' | 'witness' | 'rejected' | 'operational' | 'cleared' | 'paused'

/** The case trees on smaller families inside the open ones (collector field `orbit`, version 1). */
export interface Orbit {
  v: number
  as_of: string | null
  trees: {
    name: string
    points: number | null
    parts: number | null
    host: string
    state: OrbitState
    cpu_h: number
    cases: number
    cases_done: number
    last: string | null
    closes: OrbitCloses
  }[]
  total: OrbitCloses
  /** families settled by smaller ones that an earlier test had already refuted */
  earlier: { families: number; closes: OrbitCloses }
  reach: { as_of: string; open_282: number; reach_282: number; trees_left: number } | null
  hold: string[]
  tree_cpu_h: number
  whole_cpu_h: number
  m1_as_of: string | null
}

export interface Summary {
  version: number
  generated: string | null
  collector: { ok?: boolean; error?: string; finished?: string; ms?: number; changed?: number }
  vast: { controller?: string; spend?: string | null; market?: string | null }
  passes: PassRow[]
  toeplitz?: Partial<Toeplitz>
  orbit?: Partial<Orbit>
  below282?: Partial<Below282>
  candidates: (Candidate & { family: string; n: number | null; conflict?: string | null })[]
  ledger: Ledger
  warnings: string[]
  coverage: {
    tree_node_cpu_s?: number
    tree_log_cpu_s?: number
    trees_without_log?: number
    extra_cpu_s?: number
    undated_cpu_s?: number
    measured_cpu_s?: number
  }
  hosts: Host[]
  events: ConsoleEvent[]
}

export interface DayRow {
  day: string
  cpu_by_host: Record<string, number>
  cpu_by_kind: Record<string, number>
}

export interface History {
  daily: DayRow[]
  closures: ({ day: string } & Partial<Record<'full' | 'sample' | 'pending', number>>)[]
  totals?: Partial<Record<'full' | 'sample' | 'pending' | 'undated', number>>
  snapshots: { t: string; byN: Record<string, Record<string, number>> }[]
}
