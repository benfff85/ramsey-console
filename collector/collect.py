#!/usr/bin/env python3
"""collect.py: a read-only snapshot of the R(8,8) family search, printed as one JSON document.

The console's Java backend runs this every few minutes and loads the result into its SQLite database.

Proof status starts from the research ledger's family index (results/ledger/family-index.tsv, one row per family,
written by results/ledger/family_index.py at each bookkeeping pass). Newer, attributable checker verdicts are laid over
it (a CERTIFIED line in a .check file, a cube-tree ledger row), and so is live activity (passes, trees, machines).
A solver result alone never makes a family closed, and a closed family is never downgraded.

  closed    full certificate: a checked whole-family proof, every leaf of a cube tree, or restriction from a closed
            family (with the ledger's scope, e.g. "within ties")
  solved    a cube tree whose leaves were checked on a random 5% sample: solved, not certified
  refuted   the solver refuted it; the proof check is pending
  zero      a CANDIDATE colouring: a solver reported a witness. It outranks every other state, a certificate included,
            and needs independent verification. Nothing here announces a bound.

The index is required: if it is missing or malformed the collector exits 2 and the console keeps its last snapshot.
Parsed files are cached by (size, mtime). Nothing here writes to results/. Evidence paths are relative to
single-flip-check/; no absolute path, user name or Vast ssh endpoint is ever printed, because the site is public.
"""
import collections
import concurrent.futures
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

SF = os.environ.get('RAMSEY_SF', os.path.expanduser('~/IdeaProjects/ramsey/single-flip-check'))
R = os.path.join(SF, 'results')
A3 = os.path.join(R, 'cube-tree', 'a3')
LG = os.path.join(R, 'ledger')
INDEX = os.path.join(LG, 'family-index.tsv')
GQ = os.path.join(R, 'gb10q-20261218')
NVME = os.environ.get('CONSOLE_SCRATCH', '')   # scratch volume whose free space is shown (empty = none)
CACHE = os.environ.get('CONSOLE_CACHE', os.path.expanduser('~/.ramsey-console/collector-cache'))
M1_HOST = os.environ.get('CONSOLE_M1_HOST', '')  # ssh host of the M1 (empty = not probed)
PROBES = os.environ.get('CONSOLE_NO_PROBES') != '1'      # tests switch off ps, ssh and disk probes
# Free text copied from logs (a tree log's last line, a runner message) passes through these local patterns, one
# regular expression per line, before it is served: the site is public. The file is not in git.
SCRUB_FILE = os.environ.get('CONSOLE_SCRUB_FILE', os.path.expanduser('~/.ramsey-console/scrub.txt'))
NOW = time.time()

GB10_M4EQ = 15.6    # sustained 1-hour benchmark, 2026-12-17, same solver build on the GB10 and the M4
PARSER = 3          # bump when a read_* function changes, so cached parses are redone
MODEL = '2'         # the status vocabulary; the store relabels quietly when it changes (2: "solved" = 5% sample)
INDEX_FIELDS = ('family', 'dots', 'parts', 'class', 'status', 'certification', 'runner', 'evidence', 'meaning')
INDEX_MIN_ROWS = int(os.environ.get('CONSOLE_INDEX_MIN_ROWS', '2880'))   # fewer rows = a truncated index

WAVE = re.compile(r'y\d+_[\d-]+(?:_f\d+)?_a\d+')
TREE_PREFIX = re.compile(r'^(y?tree\w*?)-(.+)$')
CUBE = re.compile(r'^(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)Z cube (\d+) d(\d+) (\w+) (\S+) cpu ([\d.]+)')
STAMP = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)')
ZERO_EVENT = re.compile(r'(?:^|[\s|])ZERO(?: in |\s+\S+\s+seed\b|-\d+\.txt|\b)')   # \b: never ZEROS
NO_ZERO = re.compile(r'\b0 zeros?\b|\bno zeros?\b|zeros?[=:] ?0\b', re.I)
RESTRICTION = re.compile(r'^restriction of (\S+)')

PASS_LABEL = {300: 'whole-family pass 300 s', 1200: 'whole-family pass 1,200 s', 3600: 'whole-family pass 3,600 s'}


def iso(t):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t)) if t else None


def rel(p):
    return os.path.relpath(p, SF) if p else None


def mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return None


def tsv(p):
    if not os.path.exists(p):
        return []
    with open(p, errors='replace') as f:
        rows = [l.rstrip('\n').split('\t') for l in f]
    return rows[1:]


def load_scrub(p):
    try:
        with open(p) as f:
            pats = [l.strip() for l in f if l.strip() and not l.startswith('#')]
    except OSError:
        return None
    return re.compile('|'.join(f'(?:{x})' for x in pats)) if pats else None


SCRUB = load_scrub(SCRUB_FILE)


def public(text):
    """Free text as the public site may show it."""
    return SCRUB.sub('…', text) if SCRUB and text else text


def is_solver(line):
    """A solver process itself: not its /usr/bin/time wrapper, nor a cube_tree.py naming it with --bin."""
    w = line.split()
    return bool(w) and os.path.basename(w[0]).startswith('perm_sat_up')


def parse_name(name):
    m = re.fullmatch(r'y(\d+)_([\d-]+)(?:_f(\d+))?_a(\d+)', name)
    if not m:
        return {}
    return {'group': int(m.group(1)), 'orbits': [int(x) for x in m.group(2).split('-')],
            'fixed': int(m.group(3) or 0), 'mult': int(m.group(4))}


def host_label(h):
    """Pass records name their host 'm4', 'm1' or 'gb10 IID mMACHINE'."""
    h = (h or 'm4').strip()
    if h.startswith('gb10'):
        w = h.split()
        return f'gb10-{w[1]}' if len(w) > 1 else 'gb10'
    return h.lower()


# ---------------------------------------------------------------- pure rules (unit-tested)
def node_cpu(n):
    """Solver CPU of one cube-tree node, every attempt counted once.

    cube_tree.py --retry-seeds: when an attempt times out and is retried, its CPU is added to retry_cpu while "cpu"
    still holds it until the retry finishes and overwrites it. So while the node waits for or runs its retry, "cpu"
    is already inside retry_cpu; once the retry has finished, cpu + retry_cpu is the total."""
    cpu, retry = n.get('cpu') or 0, n.get('retry_cpu') or 0
    if retry and n.get('state') in ('pending', 'running'):
        return retry
    return cpu + retry


def line_reports_zero(line):
    """A positive solver report of a witness in a log line (a cube line in state zero, "| ZERO in cube 17", a runner's
    "ZERO in ytree6 ...", hunt's "... ZERO NAME seed ...", "ZERO-17.txt"), anywhere in the line. "0 zeros",
    "no zero", "zeros: 0" and the word ZEROS (a file name) are not reports."""
    m = CUBE.match(line)
    if m and m.group(5) == 'zero':
        return True
    if NO_ZERO.search(line) and 'ZERO in' not in line:
        return False
    return bool(ZERO_EVENT.search(line))


def pass_outcome(d):
    """A whole-family pass or sweep record: 'candidate' when it carries a witness (whatever its status says),
    'refuted' when the solve completed UNSAT, else the record's own status (timeout, ...)."""
    if d.get('zeros'):
        return 'candidate'
    if d.get('status') == 'complete':
        return 'refuted'
    return d.get('status') or 'unknown'


def pass_cap(zh, run):
    """A pass with no result yet: its cap from the hunt's zq.json when that names it."""
    try:
        with open(os.path.join(zh, 'zq.json')) as f:
            q = json.load(f)
        return int(q['cap']) if q.get('dir') == run else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read_index(p):
    """family-index.tsv by header -> {name: row}. None when absent, missing columns, or truncated."""
    try:
        with open(p, newline='', encoding='utf-8') as f:
            rd = csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE)
            if not rd.fieldnames or len(set(rd.fieldnames)) != len(rd.fieldnames) or not set(INDEX_FIELDS).issubset(rd.fieldnames):
                return None
            rows = {}
            for r in rd:
                if (None in r or None in r.values() or not r['family'].strip() or r['family'] in rows
                        or r['status'] not in ('closed', 'solved', 'open') or not r['certification'].strip()
                        or not r['class'].strip() or not r['meaning'].strip()):
                    return None
                rows[r['family']] = r
    except (OSError, UnicodeError, csv.Error):
        return None
    return rows if len(rows) >= INDEX_MIN_ROWS else None


def commas(text):
    """16384 leaf proofs -> 16,384 leaf proofs (the ledger writes bare numbers)."""
    return re.sub(r'\b\d{4,}\b', lambda m: f'{int(m.group()):,}', text)


def index_verdict(row, names):
    """The console's reading of one family-index row: (status, cert, detail, parent or None).
    names: the families the console shows, so a restriction parent is linked only when it exists."""
    st, c = row['status'], row['certification']
    if st == 'closed':
        m = RESTRICTION.match(c)
        if m:
            par = m.group(1)
            return 'closed', 'full', f'certified by restriction from {par} (inherits its certificate)', \
                (par if par in names else None)
        if c.startswith('tree-full'):
            return 'closed', 'full', 'cube tree: ' + commas(c.split(':', 1)[1].strip()), None
        scope = ' (within ties)' if 'within ties' in c else ''
        return 'closed', 'full', 'whole-family proof checked by an independent checker' + scope, None
    if st == 'solved':
        return 'solved', 'sample', 'cube tree: ' + commas(c.split(':', 1)[1].strip() if ':' in c else c), None
    return None, 'none', '', None


def via_of(status, detail):
    """How a closed or solved family got its verdict: directly (a whole-family proof or a cube tree) or inherited
    by restriction from another family."""
    if status not in ('closed', 'solved'):
        return None
    d = detail or ''
    if d.startswith(('certified by restriction', 'restriction of')):
        return 'restriction'
    return 'tree' if d.startswith('cube tree') else 'proof'


# ---------------------------------------------------------------- cache
class Cache:
    """Parsed-file cache, sharded so a run rewrites only the shards that changed (the .check walk alone covers
    ~200k files; one big file rewritten every few minutes would be gigabytes a day of SSD writes)."""

    def __init__(self, folder, salt=''):
        self.folder = folder
        self.salt = salt
        self.shards = {}
        self.seen = collections.defaultdict(set)
        self.dirty = set()

    def _shard(self, kind, key):
        parts = key.split('/')
        sid = kind + '-' + re.sub(r'[^A-Za-z0-9_.-]', '_', '_'.join(parts[1:3]) if kind == 'check' else kind)
        if sid not in self.shards:
            try:
                with open(os.path.join(self.folder, sid + '.json')) as f:
                    d = json.load(f)
                self.shards[sid] = d['files'] if d.get('salt') == self.salt else {}
            except (OSError, ValueError, KeyError):
                self.shards[sid] = {}
        return sid

    def get(self, kind, p, fn, dependencies=()):
        try:
            st = os.stat(p)
            stamp = st.st_mtime_ns
            if dependencies:
                stamp = [stamp, [[rel(x), os.path.getsize(x), os.stat(x).st_mtime_ns] for x in dependencies]]
        except OSError:
            return None
        key = rel(p)
        sid = self._shard(kind, key)
        self.seen[sid].add(key)
        hit = self.shards[sid].get(key)
        if hit and hit[0] == st.st_size and hit[1] == stamp:
            return hit[2]
        try:
            val = fn(p)
        except Exception as e:          # a half-written file: try again next run
            print(f'collect: {key}: {e!r}', file=sys.stderr)
            return hit[2] if hit else None
        self.shards[sid][key] = [st.st_size, stamp, val]
        self.dirty.add(sid)
        return val

    def save(self):
        os.makedirs(self.folder, exist_ok=True)
        for sid, files in self.shards.items():
            for k in [k for k in files if k not in self.seen[sid]]:     # forget files that are gone
                del files[k]
                self.dirty.add(sid)
            if sid in self.dirty:
                tmp = os.path.join(self.folder, sid + '.json.tmp')
                with open(tmp, 'w') as f:
                    json.dump({'salt': self.salt, 'files': files}, f, separators=(',', ':'))
                os.replace(tmp, os.path.join(self.folder, sid + '.json'))


KNOWN = set()


def read_check(p):
    """Every family a .check file certifies, with the scope of its line ("CERTIFIED: name, ..." or
    "CERTIFIED within ties: ...")."""
    out = []
    with open(p, errors='replace') as f:
        for line in f:
            if line.startswith('CERTIFIED'):
                body = line.split(':', 1)[1] if ':' in line else ''
                nm = body.split(',')[0].strip()
                if nm in KNOWN and nm not in [o[0] for o in out]:
                    out.append([nm, 'within ties' if 'within ties' in line[:40] else ''])
    return out


def read_nodes(p, per_cube=None):
    with open(p) as f:
        d = json.load(f)
    st = collections.Counter()
    cpu, depth, zeros = 0.0, 0, []
    for n in d.get('nodes', []):
        s = n.get('state', '?')
        st[s] += 1
        seconds = node_cpu(n)
        cpu += seconds
        if per_cube is not None:
            per_cube[n['id']] = round(seconds * 100)
        if s == 'closed':
            depth = max(depth, len(n.get('assign') or []))
        elif s == 'zero':
            zeros.append(n.get('id'))
    return {'states': dict(st), 'cpu': round(cpu, 2), 'depth': depth, 'nodes': sum(st.values()), 'zeros': zeros}


def read_tree(nodes, logs):
    """Merge mirrored logs by attempt, never by adding file totals. Compare CPU per cube in centiseconds.
    A reopened cube can have earlier attempts absent from its checkpoint. A checkpoint can also retain
    work missing from the logs. Keep both differences instead of cancelling them across cubes."""
    saved = {}
    summary = read_nodes(nodes, saved) if nodes else None
    if not logs:
        return summary, None
    day = collections.Counter()
    logged = collections.Counter()
    seen = set()
    first = last = None
    flags = {}
    tail = ''
    zero_lines = []
    for path in logs:
        with open(path, errors='replace') as f:
            for line in f:
                stamp = STAMP.match(line)
                t = stamp.group(1) if stamp else None
                if t:
                    first = min(first or t, t)
                    last = max(last or t, t)
                if line_reports_zero(line):
                    flags['zero'] = True
                    zero_lines.append([t, line.strip()[:200]])
                m = CUBE.match(line)
                if m:
                    key = m.groups()
                    if key not in seen:
                        seen.add(key)
                        amount = round(float(m.group(7)) * 100)
                        day[m.group(1)] += amount
                        logged[int(m.group(3))] += amount
                    continue
                if line.startswith('full check '):
                    w = line.split()
                    if len(w) > 2 and STAMP.match(w[2]):
                        flags['full_check_t'] = w[2]
                        flags['full_check_host'] = 'm1' if re.search(r'\bon \S*m1\b', line, re.I) else 'm4'
                if line.startswith('FAMILY CERTIFIED BY TREE'):
                    flags['full'] = True
                elif line.startswith('SAMPLE CHECK'):
                    flags['sample'] = True
                elif 'TREE OPEN' in line:
                    flags['open'] = True
                if line.strip():
                    tail = line.strip()[:240]
    extra = sum(max(0, v - saved.get(i, 0)) for i, v in logged.items()) if nodes else 0
    return summary, {'day': {k: v / 100 for k, v in day.items()}, 'first': first, 'last': last,
                     'flags': flags, 'tail': tail, 'zero_lines': zero_lines[:5],
                     'log_cpu': sum(day.values()) / 100, 'extra_cpu': extra / 100}


def tree_records(cache, d, led):
    # A resumed run may overwrite DIR.log, while DIR/run.log still includes the earlier sessions.
    # Merged rental work may appear only in DIR.log. Cache the small combined result, not the event set.
    candidates = [os.path.join(d, 'run.log'), d + '.log', d + '.sample05.log']
    if led:
        candidates.append(os.path.join(SF, led['log']))
    logs = [p for p in dict.fromkeys(candidates) if os.path.isfile(p)]
    np = os.path.join(d, 'nodes.json')
    nodes = np if os.path.isfile(np) else None
    inputs = ([nodes] if nodes else []) + logs
    if not inputs:
        return None, None, None
    result = cache.get('tree4', inputs[0], lambda _: read_tree(nodes, logs), inputs[1:])
    if not result:
        raise ValueError('A tree changed while reading. Keeping the previous snapshot.')
    return result[0], (logs[-1] if logs else None), result[1]


# ---------------------------------------------------------------- families
def load_screen():
    out = {}
    for p in sorted(glob.glob(os.path.join(R, 'perm-screen', 'wave3-lex-282', 'b*.jsonl'))):
        t = mtime(p)
        with open(p, errors='replace') as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                out[d['name']] = {'n': d['n'], 'parts': d.get('m'),
                                  'screen': {'status': d.get('status'), 'seconds': d.get('seconds') or 0, 't': iso(t)}}
    return out


def to_int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def main():
    index = read_index(INDEX)
    if index is None:
        print(f'collect: the family index {rel(INDEX)} is missing, malformed or truncated; '
              f'keeping the last snapshot', file=sys.stderr)
        sys.exit(2)
    index_t = mtime(INDEX)
    screen = load_screen()
    fams = {}
    for nm, r in index.items():
        sc = screen.get(nm) or {}
        fams[nm] = {'name': nm, 'n': to_int(r['dots']) or sc.get('n'), 'parts': to_int(r['parts']) or sc.get('parts'),
                    'cls': r['class'], 'index': r, 'screen': sc.get('screen')}
    for nm, sc in screen.items():               # a wave-3 family newer than the index: open until it says otherwise
        if nm not in fams:
            fams[nm] = {'name': nm, 'n': sc['n'], 'parts': sc['parts'], 'cls': 'wave 3', 'index': None,
                        'screen': sc['screen']}
    v1 = {r[1]: r for r in tsv(os.path.join(LG, 'ledger-per-family-v1.tsv')) if len(r) >= 5}
    closures = {r[1]: r for r in tsv(os.path.join(LG, 'cube-tree-closures.tsv')) if len(r) >= 9}
    sampled = {r[1]: r for r in tsv(os.path.join(LG, 'cube-tree-sampled.tsv')) if len(r) >= 9}
    implied = {r[0]: r for r in tsv(os.path.join(LG, 'implied-fixedpoint-all.tsv')) if len(r) >= 6}
    names = set(fams)

    KNOWN.update(fams)
    for r in implied.values():                  # parents outside the shown set still certify their restrictions
        KNOWN.add(r[2])
    cache = Cache(CACHE, salt=f'{len(KNOWN)}-p{PARSER}')   # a changed family list re-reads the .check files once
    warnings = []

    # certification lines anywhere under results/ (the overlay for verdicts newer than the index)
    certified = {}
    for root, dirs, files in os.walk(R):
        dirs[:] = [d for d in dirs if d not in ('__pycache__',)]
        for fn in files:
            if fn.endswith('.check'):
                p = os.path.join(root, fn)
                for item in cache.get('check', p, read_check) or []:
                    nm, scope = item if isinstance(item, list) else (item, '')
                    if nm not in certified:
                        certified[nm] = (rel(p), mtime(p), scope)

    for f in fams.values():
        f.update({'events': [], 'trees': [], 'hosts': set(), 'running': [], 'queued': [], 'candidates': []})

    # ytrees.tsv: the M4 runners' claims and verdicts, in order
    ytrees = collections.defaultdict(list)
    yp = os.path.join(A3, 'ytrees.tsv')
    if os.path.exists(yp):
        with open(yp, errors='replace') as f:
            for line in f:
                w = line.rstrip('\n').split(' ', 5)
                if len(w) >= 4 and not line.startswith('#'):
                    ytrees[w[0]].append({'code': w[3], 'cpu': float(w[4]) if len(w) > 4 and
                                         re.fullmatch(r'[\d.]+', w[4]) else None, 'msg': w[5] if len(w) > 5 else ''})

    # whole-family passes: results/zerohunt-*/run*/ only (smoke tests and Paley controls live elsewhere)
    passes = collections.defaultdict(list)
    pass_runs = []
    for zh in sorted(glob.glob(os.path.join(R, 'zerohunt-*'))):
        for rd in sorted(glob.glob(os.path.join(zh, 'run*'))):
            if not os.path.isdir(rd):
                continue
            run = os.path.basename(rd)
            zp_ = os.path.join(rd, 'ZEROS.txt')            # the hunts' alarm file: a positive report by itself
            if os.path.exists(zp_):
                with open(zp_, errors='replace') as fh:
                    for line in fh:
                        for nm in set(WAVE.findall(line)):
                            if nm in fams:
                                s = STAMP.match(line)
                                fams[nm]['candidates'].append({'t': s.group(1) if s else iso(mtime(zp_)),
                                                               'host': None, 'source': rel(zp_), 'run': run})
            rp = os.path.join(rd, 'results.jsonl')
            lp = os.path.join(rd, 'list.txt')
            if not os.path.exists(rp) and not os.path.exists(lp):
                continue
            recs = []
            if os.path.exists(rp):
                with open(rp, errors='replace') as f:
                    for line in f:
                        try:
                            d = json.loads(line)
                        except ValueError:
                            continue
                        if run.endswith('-m1') and 'host' not in d:
                            d['host'] = 'm1'
                        recs.append(d)
            listed = []
            if os.path.exists(lp):
                with open(lp, errors='replace') as f:
                    listed = [l.split(None, 1)[0] for l in f if l.strip()]
            cap = next((int(d.get('cap_cpu') or 0) for d in recs if d.get('cap_cpu')), None) or pass_cap(zh, run)
            done = {}
            for d in recs:
                done[d['name']] = d
                passes[d['name']].append((run, d, rel(rp)))
            claims = {}
            cd = os.path.join(rd, 'claims')
            if os.path.isdir(cd):
                for nm in os.listdir(cd):
                    if nm not in done:
                        try:
                            with open(os.path.join(cd, nm)) as f:
                                claims[nm] = f.read().split()
                        except OSError:
                            pass
            pass_runs.append({'run': run, 'dir': rel(rd), 'cap': cap, 'listed': listed, 'done': done,
                              'claims': claims, 'mtime': mtime(rp) if os.path.exists(rp) else None})

    # cube trees. The ledgers name each finished tree's log; that decides its family before any name heuristic
    # (tree14-d141lex is d141's certified tree; an earlier 272-node attempt sits in a3/d141).
    ledger_tree = {}
    for kind, rows in (('full', closures), ('sample', sampled)):
        for nm, r in rows.items():
            lg_ = r[8]
            d_ = re.sub(r'(\.sample\d+)?\.log$', '', lg_)
            ledger_tree[d_] = {'fam': nm, 'cert': kind, 'log': lg_,
                               'cpu': to_int(r[5] if kind == 'full' else r[7]),
                               'leaves': to_int(r[3])}
    tree_rows = []
    seen_dirs = set()
    for np_ in glob.glob(os.path.join(R, 'cube-tree', '**', 'nodes.json'), recursive=True):
        d = os.path.dirname(np_)
        rd_ = rel(d)
        base = os.path.basename(d)
        led = ledger_tree.get(rd_)
        m = TREE_PREFIX.match(base)
        runner = m.group(1) if m else ''
        fam = led['fam'] if led else (m.group(2) if m else base)
        if fam not in fams:
            continue
        seen_dirs.add(rd_)
        kind = 'triage' if '/triage' in d else 'tree'
        summ, lp, lg = tree_records(cache, d, led)
        if not summ:
            raise ValueError('Tree checkpoint unavailable during collection.')
        try:
            zfiles = sorted(x for x in os.listdir(d) if re.fullmatch(r'ZERO-\d+\.txt', x))
        except OSError:
            zfiles = []
        host = 'm1' if (runner.startswith('ytree10m') or '/a3/m1/' in d) else 'm4'
        tree_rows.append({'fam': fam, 'dir': rd_, 'runner': runner or kind, 'kind': kind, 'host': host,
                          'summary': summ, 'log': lg, 'log_path': rel(lp), 'mtime': mtime(np_), 'ledger': led,
                          'zero_files': zfiles})
    for d_, led in ledger_tree.items():        # a ledger tree whose nodes.json is gone: keep its recorded totals
        if d_ not in seen_dirs and led['fam'] in fams:
            summ, lp, lg = tree_records(cache, os.path.join(SF, d_), led)
            if not summ:
                summ = {'states': {'closed': led['leaves'] or 0}, 'cpu': led['cpu'] or (lg or {}).get('log_cpu', 0),
                        'depth': 0, 'nodes': led['leaves'] or 0, 'zeros': [], 'from_ledger': True}
                if lg:
                    lg['extra_cpu'] = max(0, lg['log_cpu'] - summ['cpu'])
            m = TREE_PREFIX.match(os.path.basename(d_))
            tree_rows.append({'fam': led['fam'], 'dir': d_, 'runner': m.group(1) if m else 'tree', 'kind': 'tree',
                              'host': 'm1' if '/m1/' in d_ else 'm4',
                              'summary': summ,
                              'log': lg, 'log_path': led['log'], 'mtime': None, 'ledger': led, 'zero_files': []})

    # running now: M4 process list, M1 over ssh, GB10 boxes
    running = collections.defaultdict(list)       # a solver process is on it now (M4/M1 process lists)
    claimed = collections.defaultdict(list)       # in a machine's batch (a GB10 claims 152 at a time) or a claim file
    m4 = {'id': 'm4', 'name': 'M4 Max', 'kind': 'home', 'cores': 16, 'lanes_target': 18, 'busy': 0,
          'online': True, 'last_seen': iso(NOW), 'source': 'collector', 'jobs': [], 'notes': []}
    ps = []
    if PROBES:
        try:
            ps = subprocess.run(['ps', '-axo', 'args'], capture_output=True, text=True, timeout=10).stdout.splitlines()
        except Exception:
            ps = []
    for line in ps:
        if is_solver(line):
            m4['busy'] += 1
            for nm in set(WAVE.findall(line)):
                running[nm].append('m4')
        elif 'cube_tree.py' in line:
            for nm in set(WAVE.findall(line)):
                running[nm].append('m4')
    if PROBES:
        try:
            m4['load'] = round(os.getloadavg()[0], 2)
        except OSError:
            pass
        m4['disk_free_gb'] = round(shutil.disk_usage(os.path.expanduser('~')).free / 1e9)
        try:
            if NVME and os.path.ismount(NVME):
                m4['scratch_free_gb'] = round(shutil.disk_usage(NVME).free / 1e9)
        except OSError:
            pass
    m4['production_paused'] = os.path.exists(os.path.join(A3, 'PAUSE-PRODUCTION'))

    m1 = {'id': 'm1', 'name': 'M1', 'kind': 'home', 'cores': 8, 'lanes_target': 6, 'busy': 0, 'online': False,
          'source': 'collector', 'jobs': [], 'notes': []}
    if PROBES and M1_HOST:
        try:
            out = subprocess.run(['ssh', '-o', 'ConnectTimeout=8', '-o', 'BatchMode=yes', M1_HOST,
                                  'sysctl -n vm.loadavg; df -g / | tail -1; '
                                  'ps -axo args | grep -E "[p]erm_sat_up|[c]ube_tree.py"; true'],
                                 capture_output=True, text=True, timeout=20)
            if out.returncode == 0:
                ls = out.stdout.splitlines()
                m1['online'] = True
                m1['last_seen'] = iso(NOW)
                try:
                    m1['load'] = float(ls[0].strip('{} ').split()[0])
                except (IndexError, ValueError):
                    pass
                try:
                    m1['disk_free_gb'] = int(ls[1].split()[3])
                except (IndexError, ValueError):
                    pass
                for line in ls[2:]:
                    for nm in set(WAVE.findall(line)):
                        if 'm1' not in running[nm]:
                            running[nm].append('m1')
                    if is_solver(line):
                        m1['busy'] += 1
                if not m1['busy']:
                    m1['notes'].append('Idle: no solver running.')
            else:
                m1['notes'].append('unreachable over ssh')
        except Exception:
            m1['notes'].append('unreachable over ssh')
    else:
        m1['notes'].append('not probed' if not PROBES else 'no M1 host configured')

    vast_hosts = []
    gq = {}
    try:
        with open(os.path.join(GQ, 'state.json')) as f:
            gq = json.load(f)
    except (OSError, ValueError):
        pass
    gq_alive = False
    try:
        with open(os.path.join(GQ, 'gb10q.pid')) as f:
            os.kill(int(f.read().split()[0]), 0)
            gq_alive = True
    except (OSError, ValueError, IndexError):
        pass
    status_lines = []
    try:
        with open(os.path.join(GQ, 'status.txt')) as f:
            status_lines = [l.strip() for l in f if l.strip()]
    except OSError:
        pass
    spend = next((l for l in status_lines if ' spent $' in l), '')
    live = {}       # box id -> what is really running on it, read over ssh (the endpoint is never printed)

    def look(iid, b):
        try:
            out = subprocess.run(
                ['ssh', '-o', 'ConnectTimeout=8', '-o', 'BatchMode=yes', '-o', f'UserKnownHostsFile={GQ}/known_hosts',
                 '-o', 'StrictHostKeyChecking=accept-new', '-p', str(b['ssh_port']), f"root@{b['ssh_host']}",
                 'echo LOAD $(cut -d" " -f1 /proc/loadavg); ps -eo args | grep -E "[p]erm_sat_up|[c]ube_tree.py run"; true'],
                capture_output=True, text=True, timeout=25)
        except Exception:
            return iid, None
        if out.returncode != 0:
            return iid, None
        r = {'busy': 0, 'trees': 0, 'load': None, 'fams': set()}
        for line in out.stdout.splitlines():
            if line.startswith('LOAD '):
                try:
                    r['load'] = float(line.split()[1])
                except (IndexError, ValueError):
                    pass
            elif 'cube_tree.py run' in line:
                r['trees'] += 1
                r['fams'].update(WAVE.findall(line))
            elif is_solver(line):
                r['busy'] += 1
                r['fams'].update(WAVE.findall(line))
        return iid, r

    todo = [(iid, b) for iid, b in (gq.get('boxes') or {}).items()
            if b.get('ssh_host') and b.get('ssh_port') and b.get('phase') not in (None, 'gone', 'ended')]
    if todo and PROBES:
        with concurrent.futures.ThreadPoolExecutor(len(todo)) as ex:
            live = dict(ex.map(lambda t: look(*t), todo))
    for iid, b in (gq.get('boxes') or {}).items():
        hid = f'gb10-{iid}'
        hunts = b.get('hunts') or {}
        trees = b.get('trees') or {}
        lv = live.get(iid)
        for nm in list(hunts) + [t.get('family') or k for k, t in trees.items()]:
            if lv and nm in lv['fams']:
                running[nm].append(hid)
            else:
                claimed[nm].append(hid)
        gate = b.get('gate') or {}
        geo = (b.get('geo') or '').split(',')[-1].strip()
        notes = []
        if lv is None:
            notes.append('could not read its process list this cycle')
        if trees and not hunts:
            n_run = lv['trees'] if lv else None
            job = {'label': 'parked cube trees', 'claimed': len(trees),
                   'detail': (f'{n_run} solving, {len(trees) - n_run} waiting' if n_run is not None and n_run < len(trees)
                              else f'{len(trees)} solving' if n_run is not None else None)}
        elif hunts:
            runs = sorted(set(hunts.values())) if isinstance(hunts, dict) else []
            job = {'label': f'whole-family pass ({", ".join(runs) or "shared"})', 'claimed': len(hunts)}
        else:
            job = None
        vast_hosts.append({
            'id': hid, 'name': f'GB10 {str(iid)[-4:]}', 'kind': 'vast', 'cores': 20, 'lanes_target': 19,
            'busy': lv['busy'] if lv else None, 'load': lv['load'] if lv else None,
            'online': b.get('phase') not in (None, 'gone', 'ended'),
            'last_seen': iso(NOW), 'source': 'collector', 'phase': b.get('phase'), 'region': geo,
            'rate_per_h': round(b.get('rate') or 0, 4), 'up_h': round((NOW - (b.get('created') or NOW)) / 3600, 2),
            # like for like: the 12-17 hour-long benchmark ran the same solver build on both machines. The start-up
            # gate (gate.m4eq, ~24) compares today's faster solver with the M4's times on the older reference build.
            'm4_equiv': GB10_M4EQ, 'per_thread': gate.get('per_thread'),
            'jobs': [job] if job else [], 'notes': notes})

    # queued: listed in a pass with no result yet
    for pr in pass_runs:
        for nm in pr['listed']:
            if nm in fams and nm not in pr['done']:
                c = pr['claims'].get(nm)
                if c:
                    h = 'm4' if c[0] == 'm4' else f'gb10-{c[1]}' if c[0] == 'gb10' and len(c) > 1 else c[0]
                    if h not in running[nm] and h not in claimed[nm]:
                        claimed[nm].append(h)
                fams[nm]['queued'].append(pr['run'])

    # ---------------------------------------------------------------- per-family assembly
    day_cpu = collections.defaultdict(lambda: collections.defaultdict(float))   # day -> host -> cpu s
    day_cpu_kind = collections.defaultdict(lambda: collections.defaultdict(float))  # day -> technique -> cpu s

    for f in fams.values():
        sc = f.get('screen')
        if sc:
            f['events'].append({'kind': 'screen', 'label': 'first-pass screen', 'result': sc['status'],
                                'cpu_s': sc['seconds'], 'host': 'm4', 't': sc['t']})
            if sc['t']:
                day_cpu[sc['t'][:10]]['m4'] += sc['seconds']
                day_cpu_kind[sc['t'][:10]]['screen'] += sc['seconds']
        r1 = v1.get(f['name'])
        if r1 and len(r1) > 6:
            f['events'].append({'kind': 'run', 'label': f'{r1[0]} run', 'result': r1[4],
                                'cpu_s': float(r1[6]) if re.fullmatch(r'[\d.]+', r1[6] or '') else None,
                                'host': 'm1' if 'm1' in r1[0] else 'm4', 't': None,
                                'evidence': r1[10] if len(r1) > 10 else None})

    zp = os.path.join(R, 'zerosweep', 'w3-282-286', 'results.jsonl')
    if os.path.exists(zp):
        zt = iso(mtime(zp))
        with open(zp, errors='replace') as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get('name') in fams:
                    res = pass_outcome(d)
                    fams[d['name']]['events'].append({'kind': 'sweep', 'label': 'zero sweep (20 s)', 'result': res,
                                                      'cpu_s': d.get('seconds') or 0, 'host': 'm4', 't': zt})
                    if res == 'candidate':
                        fams[d['name']]['candidates'].append({'t': zt, 'host': 'm4', 'source': rel(zp),
                                                              'run': 'zero sweep'})

    for nm, lst in passes.items():
        if nm not in fams:
            continue
        for run, d, src in lst:
            cpu = (d.get('cpu') or 0) + (d.get('retry_cpu') or 0)
            cap = int(d.get('cap_cpu') or 0)
            h = host_label(d.get('host'))
            res = pass_outcome(d)
            fams[nm]['events'].append({'kind': f'pass{cap}', 'label': PASS_LABEL.get(cap, f'whole-family pass {cap} s'),
                                       'result': res, 'cpu_s': round(cpu, 1), 'host': h, 't': d.get('utc'),
                                       'run': run})
            if res == 'candidate':
                fams[nm]['candidates'].append({'t': d.get('utc'), 'host': h, 'source': src, 'run': run})
            fams[nm]['hosts'].add(h)
            if d.get('utc'):
                day_cpu[d['utc'][:10]]['gb10' if h.startswith('gb10') else h] += cpu
                day_cpu_kind[d['utc'][:10]]['pass'] += cpu

    node_cpu_total = log_cpu_total = extra_total = undated_total = 0.0
    no_log = 0
    for tr in tree_rows:
        f = fams[tr['fam']]
        s, lg = tr['summary'], tr['log'] or {}
        st = s['states']
        led = tr['ledger']
        row = {'dir': tr['dir'], 'runner': tr['runner'], 'kind': tr['kind'], 'host': tr['host'],
               'nodes': s['nodes'], 'closed': st.get('closed', 0), 'split': st.get('split', 0),
               'pending': sum(v for k, v in st.items() if k not in ('closed', 'split')),
               'states': st, 'cpu_s': s['cpu'], 'depth': s['depth'],
               'first': lg.get('first'), 'last': lg.get('last') or iso(tr['mtime']),
               'sample_checked': bool(lg.get('flags', {}).get('sample')),
               'full_checked': bool(lg.get('flags', {}).get('full')),
               'open': bool(lg.get('flags', {}).get('open')), 'tail': public(lg.get('tail', '')),
               'full_check_t': lg.get('flags', {}).get('full_check_t'),
               'full_check_host': lg.get('flags', {}).get('full_check_host'),
               'ledger_cert': led['cert'] if led else None, 'ledger_cpu_s': led['cpu'] if led else None,
               'log_cpu_s': lg.get('log_cpu'), 'from_ledger': bool(s.get('from_ledger'))}
        if led and led['cpu'] and not s.get('from_ledger') and abs((s['cpu'] or 0) - led['cpu']) > max(60, 0.01 * led['cpu']):
            row['cpu_mismatch'] = True
            warnings.append(f"tree {tr['dir']}: nodes {s['cpu']:.0f} CPU-s, ledger {led['cpu']} CPU-s")
        extra = lg.get('extra_cpu', 0)
        row['measured_cpu_s'] = round(s['cpu'] + extra, 2)
        gap = round(row['measured_cpu_s'] - lg.get('log_cpu', 0), 2)
        extra_total += extra
        undated_total += gap
        if gap > 0:
            warnings.append(f"{tr['fam']} has {gap:g} CPU-seconds without a dated attempt.")
        f['trees'].append(row)
        f['hosts'].add(tr['host'])
        node_cpu_total += s['cpu'] or 0
        if tr['log'] is None:
            no_log += 1
        else:
            log_cpu_total += lg.get('log_cpu') or 0
        for day, c in (lg.get('day') or {}).items():
            day_cpu[day][tr['host']] += c
            day_cpu_kind[day][tr['kind']] += c
        # a witness anywhere in the tree: a zero node, a ZERO-<id>.txt, or a positive line in its log
        if s.get('zeros') or tr['zero_files'] or lg.get('flags', {}).get('zero'):
            zl = (lg.get('zero_lines') or [[None, '']])[0]
            f['candidates'].append({'t': zl[0] or lg.get('last') or iso(tr['mtime']), 'host': tr['host'],
                                    'source': tr['dir'] + ('/' + tr['zero_files'][0] if tr['zero_files'] else ''),
                                    'run': tr['runner']})

    out_fams = []
    newer = []
    for nm, f in fams.items():
        ev = f['events']
        trees = sorted(f['trees'], key=lambda t: (t['ledger_cert'] != 'full', t['ledger_cert'] != 'sample',
                                                  t['kind'] != 'tree', -(t['cpu_s'] or 0)))
        if trees and trees[0]['kind'] == 'tree':
            trees[0]['selected'] = True      # the tree the summary describes: the certified one when there is one
        yt = ytrees.get(nm, [])
        last_code = next((r for r in reversed(yt) if r['code'] != 'started'), None)
        for r in yt:
            if r['code'] == 'V':
                f['hosts'].add('gb10' if '[gb10q]' in r['msg'] else 'vast')
        for t in trees:
            ev.append({'kind': t['kind'], 'label': 'cube tree' if t['kind'] == 'tree' else 'triage tree',
                       'result': ('closed' if t['pending'] == 0 and t['closed'] else 'open'),
                       'cpu_s': t['measured_cpu_s'], 'host': t['host'], 't': t['last'], 'start': t['first'],
                       'detail': f"{t['nodes']:,} cubes: {t['closed']:,} closed, {t['split']:,} split, "
                                 f"{t['pending']:,} pending; depth {t['depth']}"})

        # ---- proof status: the index, then newer checker verdicts, then solver results (never above pending)
        idx = f.get('index')
        status, cert, detail, parent = index_verdict(idx, names) if idx else (None, 'none', '', None)
        evidence = (idx or {}).get('evidence') or None
        source = 'ledger' if status else None
        closed_t = None
        scope = ''
        if nm in certified:
            closed_t = iso(certified[nm][1])
            scope = certified[nm][2]
        if status != 'closed':
            if nm in certified:
                status, cert, source = 'closed', 'full', 'checker'
                evidence = certified[nm][0]
                detail = 'whole-family proof checked by an independent checker' + (' (within ties)' if scope else '')
            elif nm in closures:
                r = closures[nm]
                status, cert, source, evidence = 'closed', 'full', 'tree ledger', r[8]
                detail = f'cube tree: all {int(r[3]):,} leaf proofs checked'
            elif status != 'solved' and nm in sampled:
                r = sampled[nm]
                status, cert, source, evidence = 'solved', 'sample', 'tree ledger', r[8]
                detail = f'cube tree: {int(r[4]):,} of {int(r[3]):,} leaf proofs checked ({float(r[5]):.0%})'
            elif status != 'solved' and nm in implied:
                par = implied[nm][2]
                pst = fams.get(par, {}).get('index') or {}
                if par in certified or par in closures or pst.get('status') == 'closed':
                    status, cert = 'closed', 'full'
                    detail = f'certified by restriction from {par} (inherits its certificate)'
                elif par in sampled or pst.get('status') == 'solved':
                    status, cert = 'solved', 'sample'
                    detail = f'restriction of {par}, which is solved on a 5% sample'
                if status:
                    source, evidence, parent = 'restriction', implied[nm][5], (par if par in names else None)
            if source and source != 'ledger' and idx:
                newer.append({'name': nm, 'ledger': idx['status'], 'now': status, 'cert': cert, 'source': source})
        # when it closed, from the evidence that closed it; unknown stays unknown
        if status in ('closed', 'solved'):
            if nm in certified:
                closed_t = iso(certified[nm][1])
            elif nm in closures:
                main_t = next((t for t in trees if t['ledger_cert'] == 'full' and t.get('full_check_t')), None)
                closed_t = main_t['full_check_t'] if main_t else closures[nm][6]
                ev.append({'kind': 'check', 'label': 'proof check (every leaf)', 'result': 'certified', 'cpu_s': None,
                           'host': main_t['full_check_host'] if main_t else (closures[nm][0].lower() or 'm4'),
                           't': closed_t, 'evidence': closures[nm][8]})
            elif nm in sampled:
                closed_t = iso(mtime(os.path.join(SF, sampled[nm][8])))
                ev.append({'kind': 'check', 'label': 'proof check (5% sample)', 'result': 'sampled', 'cpu_s': None,
                           'host': sampled[nm][0].lower() or 'm4', 't': closed_t, 'evidence': sampled[nm][8]})
            if nm in certified and not any(e['kind'] == 'check' for e in ev):
                ev.append({'kind': 'check', 'label': 'proof check (full)', 'result': 'certified', 'cpu_s': None,
                           'host': 'm4', 't': closed_t, 'evidence': certified[nm][0]})
            if (detail or '').startswith(('certified by restriction', 'restriction of')):
                m_ = RESTRICTION.match((idx or {}).get('certification') or '')
                par = m_.group(1) if m_ else implied.get(nm, [None, None, None])[2]
                ev.append({'kind': 'restriction', 'label': 'restriction', 'result': f'implied by {par}', 'cpu_s': 0,
                           'host': None, 't': None, 'evidence': evidence, 'parent': par if par in names else None})
        refuted_by = [e for e in ev if e.get('result') == 'refuted']
        if not status and (refuted_by or (last_code and last_code['code'] in ('V', '0', 'C'))):
            status, cert = 'refuted', 'pending'
            detail = 'refuted by the solver; proof check pending'
            closed_t = min((e['t'] for e in refuted_by if e.get('t')), default=None)

        # a candidate colouring outranks everything; a conflicting certificate is kept for review, never counted
        cands = []
        for c in f['candidates']:
            if (c['source'], c.get('t')) not in [(x['source'], x.get('t')) for x in cands]:
                cands.append(c)
        conflict = None
        if cands:
            if status in ('closed', 'solved', 'refuted'):
                conflict = f'also {status} ({cert}): {detail or "see evidence"}'
            status = 'zero'
            for c in cands:
                ev.append({'kind': 'candidate', 'label': 'candidate colouring reported', 'result': 'candidate',
                           'cpu_s': None, 'host': c.get('host'), 't': c.get('t'), 'evidence': c['source']})
        f['running'] = sorted(set(running.get(nm, [])))
        f['claimed'] = sorted(set(claimed.get(nm, [])) - set(f['running']))
        if not status:
            if f['running']:
                status = 'running'
            elif f['claimed'] or f['queued']:
                status = 'queued'
            elif any(t['kind'] == 'tree' for t in trees) or (last_code and last_code['code'] in ('B', '5', '2', '1', '4', 'started')):
                status = 'parked'
            elif any(e['kind'].startswith('pass') or e['kind'] in ('triage', 'run') for e in ev):
                status = 'tried'
            else:
                status = 'not started'

        cpu_parts = collections.defaultdict(float)     # measured solver CPU only
        for e in ev:
            if e.get('cpu_s') and e['kind'] not in ('check', 'restriction', 'candidate'):
                k = 'pass' if e['kind'].startswith('pass') else e['kind']
                cpu_parts[k] += e['cpu_s']
        sel = next((t for t in trees if t.get('selected')), None)
        check_est = 0.0                                # estimated proof-check CPU, kept apart from measured time
        if cert == 'full' and sel and nm not in certified and not (detail or '').startswith('certified by restriction'):
            check_est = 0.6 * (sel['cpu_s'] or 0)      # ~36 CPU-min of checking per solve CPU-hour
        elif cert == 'sample' and sel:
            check_est = 0.03 * (sel['cpu_s'] or 0)
        cpu = sum(cpu_parts.values())
        times = [e['t'] for e in ev if e.get('t')] + [t['last'] for t in trees if t.get('last')]
        techniques = []
        for e in ev:
            k = e['kind']
            lab = ('screen' if k == 'screen' else 'sweep' if k == 'sweep' else 'pass ' + k[4:] + ' s' if k.startswith('pass') else
                   'cube tree' if k == 'tree' else 'triage' if k == 'triage' else 'restriction' if k == 'restriction'
                   else 'check' if k == 'check' else None if k == 'candidate' else k)
            if lab and lab not in techniques:
                techniques.append(lab)
        hosts = set(f['hosts']) | set(f['running']) | set(f['claimed'])
        pn = parse_name(nm)
        ev.sort(key=lambda e: (e.get('t') or e.get('start') or '0'))
        out_fams.append({
            'name': nm, 'n': f.get('n'), 'parts': f.get('parts'), 'cls': f['cls'], **pn,
            'status': status, 'cert': cert, 'cert_detail': detail, 'evidence': evidence, 'parent': parent,
            'cert_source': source, 'via': via_of(status, detail), 'closed_t': closed_t, 'techniques': techniques, 'cpu_s': round(cpu, 1),
            'cpu_parts': {k: round(v, 1) for k, v in cpu_parts.items()}, 'check_est_s': round(check_est, 1),
            'last_t': max(times) if times else None,
            'hosts': sorted(h for h in hosts if h), 'running': f['running'], 'claimed': f['claimed'], 'queued': f['queued'],
            'runner_state': (last_code or {}).get('code'), 'runner_msg': public(((last_code or {}).get('msg') or '')[:300]),
            'candidates': cands, 'conflict': conflict, 'trees': trees, 'events': ev,
        })

    by_name = {f['name']: f for f in out_fams}
    for f in out_fams:          # a restriction closes when its parent's proof is checked: inherit that date if known
        if not f['closed_t'] and f['status'] in ('closed', 'solved') and f.get('parent') in by_name:
            f['closed_t'] = by_name[f['parent']]['closed_t']
            if f['closed_t']:
                f['closed_t_source'] = 'parent'

    # ---------------------------------------------------------------- hosts' jobs
    for pr in pass_runs:
        listed = [n for n in pr['listed']]
        if not listed:
            continue
        done = pr['done']
        unsat = sum(1 for d in done.values() if pass_outcome(d) == 'refuted')
        pending = len([n for n in listed if n not in done])
        job = {'label': f"{PASS_LABEL.get(pr['cap'], 'pass')} ({pr['run']})", 'done': len(done), 'total': len(listed),
               'refuted': unsat, 'run': pr['run']}
        if pending == 0:
            continue
        hosts_of = collections.Counter(host_label(d.get('host')) for d in done.values())
        if pr['run'].endswith('-m1'):
            m1['jobs'].append(job)
        else:
            if any(c[0] == 'm4' for c in pr['claims'].values()) or hosts_of.get('m4') or not pr['claims']:
                m4['jobs'].append(job)
            for vh in vast_hosts:
                if any(len(c) > 1 and f'gb10-{c[1]}' == vh['id'] for c in pr['claims'].values()):
                    vh['jobs'] = [dict(job, label=f"{job['label']}, shared")]
    if m4['production_paused']:
        m4['notes'].append('cube-tree production paused while the whole-family passes run')
    else:
        cur = []
        for p in glob.glob(os.path.join(A3, 'runner-*.current')):
            try:
                with open(p) as f:
                    cur.append(f.read().strip())
            except OSError:
                pass
        if cur:
            m4['jobs'].append({'label': 'cube-tree runners', 'trees': [TREE_PREFIX.sub(r'\2', c) for c in cur]})

    vast_summary = {'controller': 'running' if gq_alive else 'stopped',
                    'spend': spend.split(' ', 1)[1] if spend else None,
                    'market': next((l.split(' ', 2)[2] for l in status_lines if l.startswith('market ')), None)}

    days = sorted(set(day_cpu) | set(day_cpu_kind))
    history = [{'day': d, 'cpu_by_host': {h: round(v, 2) for h, v in day_cpu[d].items()},
                'cpu_by_kind': {k: round(v, 2) for k, v in day_cpu_kind[d].items()}} for d in days]

    lc = collections.Counter(r['status'] for r in index.values())
    candidates = [{'family': f['name'], 'n': f['n'], 't': c.get('t'), 'host': c.get('host'), 'source': c['source'],
                   'run': c.get('run'), 'conflict': f['conflict']} for f in out_fams for c in f['candidates']]
    snapshot = {'generated': iso(NOW), 'model': MODEL, 'families': out_fams, 'hosts': [m4, m1] + vast_hosts, 'vast': vast_summary,
                'history': history, 'candidates': candidates,
                'ledger': {'file': rel(INDEX), 'generated': iso(index_t), 'rows': len(index), 'counts': dict(lc),
                           'open_282': sum(1 for r in index.values() if r['status'] == 'open' and r['dots'] == '282'
                                           and r['class'] == 'wave 3'),
                           'newer': newer},
                'coverage': {'tree_node_cpu_s': round(node_cpu_total, 2), 'tree_log_cpu_s': round(log_cpu_total, 2),
                             'trees_without_log': no_log, 'extra_cpu_s': round(extra_total, 2),
                             'undated_cpu_s': round(undated_total, 2),
                             'measured_cpu_s': round(node_cpu_total + extra_total, 2)},
                'warnings': warnings[:50],
                'passes': [{'run': p['run'], 'cap': p['cap'], 'listed': len(p['listed']), 'done': len(p['done']),
                            'refuted': sum(1 for d in p['done'].values() if pass_outcome(d) == 'refuted'),
                            'candidates': sum(1 for d in p['done'].values() if pass_outcome(d) == 'candidate'),
                            'cpu_h': round(sum((d.get('cpu') or 0) + (d.get('retry_cpu') or 0)
                                               for d in p['done'].values()) / 3600, 1),
                            'hosts': dict(collections.Counter(host_label(d.get('host')) for d in p['done'].values()))}
                           for p in pass_runs]}
    cache.save()
    json.dump(snapshot, sys.stdout, separators=(',', ':'), default=lambda o: sorted(o) if isinstance(o, set) else str(o))


if __name__ == '__main__':
    main()
