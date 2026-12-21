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
}

export interface FamilyDetail extends FamilyRow {
  cert_detail: string
  evidence: string | null
  cpu_parts: Record<string, number>
  check_est_s?: number
  closed_t_source?: 'parent'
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
  listed: number
  done: number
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

export interface Summary {
  version: number
  generated: string | null
  collector: { ok?: boolean; error?: string; finished?: string; ms?: number; changed?: number }
  vast: { controller?: string; spend?: string | null; market?: string | null }
  passes: PassRow[]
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
