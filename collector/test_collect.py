"""Tests for collect.py, on synthetic records only (no real results, no machine probes).

Run: python3 -B -m unittest discover -s ramsey-console/collector -p 'test_*.py'
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import collect  # noqa: E402

HDR = 'family\tdots\tparts\tclass\tstatus\tcertification\trunner\tevidence\tmeaning\n'


def write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w') as f:
        f.write(text)


class NodeCpu(unittest.TestCase):
    def test_retry_counts_each_attempt_once(self):
        n = {'state': 'running', 'cpu': 30.0}
        self.assertEqual(collect.node_cpu(n), 30.0)               # first attempt finished: 30 s, timed out
        n.update(tries=1, retry_cpu=30.0, state='pending')         # cube_tree.py moves it into retry_cpu
        self.assertEqual(collect.node_cpu(n), 30.0)                # still 30 while the retry waits ...
        n['state'] = 'running'
        self.assertEqual(collect.node_cpu(n), 30.0)                # ... and while it runs
        n.update(cpu=12.0, state='closed')                         # the retry closed in 12 s
        self.assertEqual(collect.node_cpu(n), 42.0)

    def test_node_without_retry(self):
        self.assertEqual(collect.node_cpu({'state': 'closed', 'cpu': 7.5}), 7.5)
        self.assertEqual(collect.node_cpu({'state': 'pending'}), 0)


class ZeroLines(unittest.TestCase):
    def test_positive_reports(self):
        pos = [
            '2026-12-21T01:00:00Z cube 17 d12 zero complete cpu 3.2 clauses 99 | ZERO in cube 17 (1 zeros, [[3, 1]])',
            '2026-12-21T01:00:00Z cube 9 d14 closed complete-within-hint cpu 4.0 clauses 12345678 split 1 '
            'retry 0 seeds 0 hint yes | ZERO in cube 9 (1 zeros, [])',             # the suffix far past column 40
            '2026-12-21T01:00:00Z ZERO in ytree6 y200_100-100-40-40_f2_a57: stopping',
            '2026-12-21T01:00:00Z zerohunt-20261220 run6 ZERO y200_100-100-40-40_f2_a57 seed none',
            'wrote ZERO-17.txt',
        ]
        for line in pos:
            self.assertTrue(collect.line_reports_zero(line), line)

    def test_not_reports(self):
        neg = [
            'zero hunt run5: 949 solved, 13 complete (UNSAT), 0 with zeros',
            '2026-12-21T01:00:00Z run5 done (all hosts): 949 solved, 13 complete (UNSAT), 0 zeros',
            'see run5/ZEROS.txt (empty)',
            '2026-12-21T01:00:00Z cube 3 d10 closed complete-within-hint cpu 1.0 clauses 5',
            'no zero found; zeros: 0',
            '                        [--max-zeros MAX_ZEROS] [--certroot CERTROOT]',
            'wrote ZEROS.txt',
            'tree done: no ZERO found',
            'summary ZERO: 0',
        ]
        for line in neg:
            self.assertFalse(collect.line_reports_zero(line), line)


class Scrub(unittest.TestCase):
    def test_local_patterns(self):
        p = os.path.join(tempfile.mkdtemp(), 'scrub.txt')
        write(p, '# comment\n\\bAlice\\b\nhost-[0-9]+\n')
        rx = collect.load_scrub(p)
        self.assertEqual(rx.sub('…', 'full check on host-7 for Alice; Alicewood stays'), 'full check on … for …; Alicewood stays')
        self.assertIsNone(collect.load_scrub(os.path.join(tempfile.mkdtemp(), 'missing.txt')))


class PassOutcome(unittest.TestCase):
    def test_witness_wins_over_complete(self):
        self.assertEqual(collect.pass_outcome({'status': 'complete', 'zeros': ['0101']}), 'candidate')

    def test_plain_results(self):
        self.assertEqual(collect.pass_outcome({'status': 'complete', 'zeros': []}), 'refuted')
        self.assertEqual(collect.pass_outcome({'status': 'timeout'}), 'timeout')


class TreeAccounting(unittest.TestCase):
    def test_mirrored_logs_and_reopened_cubes(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, 'tree')
            cache = collect.Cache(os.path.join(d, 'cache'))
            nodes = [{'id': 1, 'state': 'closed', 'cpu': 12, 'assign': []},
                     {'id': 2, 'state': 'closed', 'cpu': 4, 'assign': []}]
            write(root + '/nodes.json', json.dumps({'nodes': nodes}))
            early = '2026-12-15T12:00:00Z cube 1 d2 open timeout cpu 30.00 clauses 3\n'
            late = '2026-12-16T12:00:00Z cube 1 d2 closed complete cpu 12.00 clauses 8\n'
            write(root + '.log', late + late)
            write(root + '/run.log', early + late)
            summ, _, logs = collect.tree_records(cache, root, None)
            self.assertEqual(summ['cpu'], 16)
            self.assertEqual(logs['day'], {'2026-12-15': 30, '2026-12-16': 12})
            self.assertEqual(logs['extra_cpu'], 30)
            self.assertEqual(summ['cpu'] + logs['extra_cpu'] - logs['log_cpu'], 4)
            write(root + '.log', late + '2026-12-16T12:03:00Z cube 2 d2 closed complete cpu 4.00 clauses 1\n')
            self.assertEqual(collect.tree_records(cache, root, None)[2]['log_cpu'], 46)

    def test_log_without_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'run.log')
            write(path, '2026-12-10T12:00:00Z cube 12 d2 closed complete cpu 70.25 clauses 1\n')
            summary, lg = collect.read_tree(None, [path])
            self.assertIsNone(summary)
            self.assertEqual((lg['log_cpu'], lg['extra_cpu']), (70.25, 0))


class IndexRows(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.old = collect.INDEX_MIN_ROWS
        collect.INDEX_MIN_ROWS = 2

    def tearDown(self):
        collect.INDEX_MIN_ROWS = self.old

    def test_valid_and_invalid(self):
        p = os.path.join(self.d, 'i.tsv')
        write(p, HDR + 'a\t282\t9\twave 3\topen\tnone\t\t\tx\nb\t282\t9\twave 3\tclosed\tcertified: x\t\te\tx\n')
        self.assertEqual(set(collect.read_index(p)), {'a', 'b'})
        write(p, HDR + 'a\t282\t9\twave 3\topen\tnone\t\t\tx\n')                      # truncated
        self.assertIsNone(collect.read_index(p))
        write(p, 'family\tdots\n' + 'a\t282\nb\t283\n')                                # columns missing
        self.assertIsNone(collect.read_index(p))
        write(p, HDR + 'a\t282\t9\twave 3\tweird\tnone\t\t\tx\nb\t282\t9\twave 3\topen\tnone\t\t\tx\n')
        self.assertIsNone(collect.read_index(p))
        self.assertIsNone(collect.read_index(os.path.join(self.d, 'missing.tsv')))

    def test_repeated_names_and_cut_off_last_field(self):
        p = os.path.join(self.d, 'i.tsv')
        good = HDR + 'a\t282\t9\twave 3\topen\tnone\t\t\tx\nb\t282\t9\twave 3\topen\tnone\t\t\tx\n'
        write(p, good + 'a\t282\t9\twave 3\topen\tnone\t\t\tx\n')
        self.assertIsNone(collect.read_index(p))
        write(p, good + 'c\t282\t9\twave 3\tclosed\tcertified: x')
        self.assertIsNone(collect.read_index(p))

    def test_production_floor(self):
        collect.INDEX_MIN_ROWS = self.old
        p = os.path.join(self.d, 'i.tsv')
        write(p, HDR + ''.join(f'f{i}\t282\t9\twave 3\topen\tnone\t\t\tx\n' for i in range(2000)))
        self.assertIsNone(collect.read_index(p))

    def test_verdicts(self):
        row = lambda st, c: {'status': st, 'certification': c}
        self.assertEqual(collect.index_verdict(row('closed', 'certified: whole-family proof checked (within ties)'), set())[:3],
                         ('closed', 'full', 'whole-family proof checked by an independent checker (within ties)'))
        st, cert, det, par = collect.index_verdict(
            row('closed', 'restriction of y200_100-100-40-40_f2_a57 (inherits its certificate)'), set())
        self.assertEqual((st, cert, par), ('closed', 'full', None))            # parent not shown: no link
        self.assertIn('y200_100-100-40-40_f2_a57', det)
        self.assertEqual(collect.index_verdict(row('closed', 'restriction of p (inherits its certificate)'), {'p'})[3], 'p')
        self.assertEqual(collect.index_verdict(row('closed', 'tree-full: all 16384 leaf proofs checked'), set())[:2],
                         ('closed', 'full'))
        self.assertEqual(collect.index_verdict(
            row('solved', 'tree-sample: 67 of 1333 leaf proofs checked (5%); full check pending'), set())[:2],
            ('solved', 'sample'))
        self.assertEqual(collect.index_verdict(row('open', 'none'), set())[:2], (None, 'none'))


def make_sf():
    """A small fake single-flip-check tree (synthetic records only)."""
    sf = tempfile.mkdtemp()
    R = os.path.join(sf, 'results')
    fams = ['y10_5-5_a1', 'y12_6-6_a5', 'y14_7-7_a3', 'y16_8-8_a3', 'y18_9-9_a5', 'y18_9-9_f1_a5', 'd141',
            'y20_10-10_a1', 'y22_11-11_a1']
    idx = HDR
    idx += 'y10_5-5_a1\t282\t9\twave 3\topen\tnone\t\t\tx\n'          # zero node in its tree
    idx += 'y12_6-6_a5\t282\t9\twave 3\topen\tnone\t\t\tx\n'          # pass: complete AND a witness
    idx += 'y14_7-7_a3\t282\t9\twave 3\topen\tnone\t\t\tx\n'          # pass: ordinary UNSAT
    idx += 'y16_8-8_a3\t283\t9\twave 3\tclosed\tcertified: whole-family proof checked\t\tr.check\tx\n'
    idx += 'y18_9-9_a5\t282\t9\twave 3\tsolved\ttree-sample: 2 of 4 leaf proofs checked (50%); full check pending\t\tt.log\tx\n'
    idx += 'y18_9-9_f1_a5\t283\t9\twave 3\tclosed\trestriction of y99_99_a1 (inherits its certificate)\t\te\tx\n'
    idx += 'y20_10-10_a1\t282\t9\twave 3\topen\tnone\t\t\tx\n'        # zero only in its log, past column 40
    idx += 'y22_11-11_a1\t282\t9\twave 3\tclosed\tcertified: whole-family proof checked\t\tr.check\tx\n'  # + ZERO file
    idx += 'd141\t282\t141\tcube tree\tclosed\ttree-full: all 4 leaf proofs checked\t\tresults/cube-tree/a3/tree14-d141lex.log\tx\n'
    write(os.path.join(R, 'ledger', 'family-index.tsv'), idx)
    write(os.path.join(R, 'ledger', 'cube-tree-closures.tsv'),
          'machine\tfamily\tparts\tleaves\tdepth\tsolve_cpu_s\tlast_case_utc\tscope\ttree_log\n'
          'M4\td141\t141\t4\t2-2\t100\t2026-12-07T22:27:49Z\twithin ties; lex\tresults/cube-tree/a3/tree14-d141lex.log\n')
    write(os.path.join(R, 'ledger', 'cube-tree-sampled.tsv'),
          'machine\tfamily\tparts\tleaves\tsampled\tfraction\tseed\tsolve_cpu_s\ttree_log\n'
          'M4\ty18_9-9_a5\t9\t4\t2\t0.5\t1\t42\tresults/cube-tree/a3/ytree10x-y18_9-9_a5.sample05.log\n')
    write(os.path.join(R, 'ledger', 'implied-fixedpoint-all.tsv'),
          'family\tn\timplied_by\tn_B\tdeleted_fixed_points\tevidence\n'
          'y18_9-9_f1_a5\t283\ty99_99_a1\t282\t1\te\n')
    write(os.path.join(R, 'perm-screen', 'wave3-lex-282', 'b0.jsonl'),
          ''.join(json.dumps({'name': f, 'n': 282, 'm': 9, 'status': 'timeout', 'seconds': 1}) + '\n'
                  for f in fams if f.startswith('y')))
    a3 = os.path.join(R, 'cube-tree', 'a3')
    node = lambda i, st, cpu, **k: dict({'id': i, 'state': st, 'cpu': cpu, 'assign': [[1, 1]] * 2}, **k)
    write(os.path.join(a3, 'ytree10x-y10_5-5_a1', 'nodes.json'),
          json.dumps({'nodes': [node(0, 'split', 5), node(1, 'zero', 3)]}))
    # the sampled tree: one node retried (30 s timeout, then 12 s), so the tree is 42 s like its ledger row
    write(os.path.join(a3, 'ytree10x-y18_9-9_a5', 'nodes.json'),
          json.dumps({'nodes': [node(0, 'closed', 12.0, tries=1, retry_cpu=30.0)]}))
    write(os.path.join(a3, 'ytree10x-y18_9-9_a5.log'),
          '2026-12-20T10:00:00Z cube 0 d2 pending timeout cpu 30.0 clauses 1 | retry with seed 1\n'
          '2026-12-20T10:01:00Z cube 0 d2 closed complete-within-hint cpu 12.0 clauses 1\n')
    # the ledger names the sample-check log, which has no cube lines: CPU must still come from the run log
    write(os.path.join(a3, 'ytree10x-y18_9-9_a5.sample05.log'), 'SAMPLE CHECK: y18_9-9_a5: 2 of 4 leaves\n')
    write(os.path.join(a3, 'ytree10x-y20_10-10_a1', 'nodes.json'),
          json.dumps({'nodes': [node(0, 'closed', 4.0)]}))
    write(os.path.join(a3, 'ytree10x-y20_10-10_a1.log'),
          '2026-12-20T11:00:00Z cube 0 d2 closed complete-within-hint cpu 4.0 clauses 12345678 split 1 '
          'retry 0 seeds 0 | ZERO in cube 0 (1 zeros, [])\n')
    write(os.path.join(a3, 'ytree10x-y22_11-11_a1', 'nodes.json'),
          json.dumps({'nodes': [node(0, 'closed', 4.0)]}))
    write(os.path.join(a3, 'ytree10x-y22_11-11_a1', 'ZERO-0.txt'), '0101\n')
    # d141: the certified tree (found through the ledger's tree_log) and an earlier, bigger, unfinished attempt
    write(os.path.join(a3, 'tree14-d141lex', 'nodes.json'),
          json.dumps({'nodes': [node(i, 'closed', 25.0) for i in range(4)]}))
    write(os.path.join(a3, 'tree14-d141lex.log'),
          '2026-12-07T22:00:00Z cube 0 d2 closed complete-within-hint cpu 100.0 clauses 1\nFAMILY CERTIFIED BY TREE\n')
    write(os.path.join(a3, 'd141', 'nodes.json'),
          json.dumps({'nodes': [node(i, 'pending', 50.0) for i in range(8)]}))
    zh = os.path.join(R, 'zerohunt-20990101')
    write(os.path.join(zh, 'run1', 'results.jsonl'),
          json.dumps({'name': 'y12_6-6_a5', 'status': 'complete', 'zeros': ['0110'], 'cap_cpu': 300, 'cpu': 9,
                      'utc': '2026-12-21T02:00:00Z', 'host': 'gb10 123 m1'}) + '\n'
          + json.dumps({'name': 'y14_7-7_a3', 'status': 'complete', 'zeros': [], 'cap_cpu': 300, 'cpu': 50,
                        'utc': '2026-12-21T02:01:00Z'}) + '\n')
    write(os.path.join(zh, 'run1', 'list.txt'), 'y12_6-6_a5 282 | x\ny14_7-7_a3 282 | x\n')
    write(os.path.join(zh, 'smoke', 'results.jsonl'),       # the Paley control: never an alert
          json.dumps({'name': 'y10_5-5_a1', 'status': 'complete', 'zeros': ['1'], 'cap_cpu': 300}) + '\n')
    write(os.path.join(R, 'r.check'), 'CERTIFIED: y16_8-8_a3, all good\nCERTIFIED: y22_11-11_a1, all good\n')
    write(os.path.join(zh, 'run2', 'list.txt'), 'y16_8-8_a3 283 | x\n'                 # listed, not started
          'y18_9-9_f1_a5 283 | x\n')                                                     # closed by restriction since
    write(os.path.join(zh, 'run3', 'list.txt'), 'y18_9-9_f1_a5 283 | x\n')            # nothing left but a skip
    write(os.path.join(zh, 'zq.json'), json.dumps({'dir': 'run2', 'cap': 1200}))
    return sf


def run_collect(sf, cache, extra=None):
    env = dict(os.environ, RAMSEY_SF=sf, CONSOLE_CACHE=cache, CONSOLE_NO_PROBES='1', CONSOLE_INDEX_MIN_ROWS='1',
               CONSOLE_SCRUB_FILE=os.devnull, **(extra or {}))
    out = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'collect.py')], env=env, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


class EndToEnd(unittest.TestCase):
    """A small fake single-flip-check tree, collected twice."""

    @classmethod
    def setUpClass(cls):
        cls.sf = make_sf()
        cls.cache = tempfile.mkdtemp()
        cls.snaps = [cls.collect(), cls.collect()]

    @classmethod
    def collect(cls):
        return run_collect(cls.sf, cls.cache)

    def fam(self, name, i=0):
        return next(f for f in self.snaps[i]['families'] if f['name'] == name)

    def test_candidates(self):
        s = self.snaps[0]
        got = sorted((c['family'], c['source']) for c in s['candidates'])
        self.assertEqual([g[0] for g in got], ['y10_5-5_a1', 'y12_6-6_a5', 'y20_10-10_a1', 'y22_11-11_a1'])
        self.assertEqual(self.fam('y10_5-5_a1')['status'], 'zero')
        self.assertEqual(self.fam('y12_6-6_a5')['status'], 'zero')
        self.assertEqual(self.fam('y12_6-6_a5')['candidates'][0]['host'], 'gb10-123')
        self.assertEqual(self.snaps[1]['candidates'], s['candidates'])            # a second refresh adds none
        z = self.fam('y22_11-11_a1')                    # a candidate outranks a certificate, which is kept for review
        self.assertEqual(z['status'], 'zero')
        self.assertIn('also closed', z['conflict'])
        self.assertTrue(z['candidates'][0]['source'].endswith('ZERO-0.txt'))
        self.assertEqual(self.fam('y20_10-10_a1')['status'], 'zero')
        self.assertEqual(s['passes'][0]['refuted'], 1)
        self.assertEqual([(p['run'], p['cap'], p['listed'], p['done']) for p in s['passes']][1], ('run2', 1200, 1, 0))
        self.assertEqual(s['passes'][0]['candidates'], 1)

    def test_a_family_closed_by_restriction_is_skipped_not_pending(self):
        p = {q['run']: q for q in self.snaps[0]['passes']}
        self.assertEqual((p['run2']['listed'], p['run2']['done'], p['run2']['skipped']), (1, 0, 1))
        self.assertEqual((p['run3']['listed'], p['run3']['done'], p['run3']['skipped']), (0, 0, 1))
        self.assertEqual(p['run1']['skipped'], 0)
        self.assertEqual(self.fam('y18_9-9_f1_a5')['queued'], [])
        m4 = next(h for h in self.snaps[0]['hosts'] if h['id'] == 'm4')
        jobs = {j.get('run'): j for j in m4['jobs']}
        self.assertNotIn('run3', jobs)                  # a pass whose only unsolved families were skipped is finished
        self.assertEqual((jobs['run2']['done'], jobs['run2']['total']), (0, 1))
        self.assertIn('1 skipped', jobs['run2']['detail'])

    def test_states(self):
        self.assertEqual((self.fam('y14_7-7_a3')['status'], self.fam('y14_7-7_a3')['cert']), ('refuted', 'pending'))
        self.assertEqual((self.fam('y16_8-8_a3')['status'], self.fam('y16_8-8_a3')['cert']), ('closed', 'full'))
        self.assertEqual((self.fam('y18_9-9_a5')['status'], self.fam('y18_9-9_a5')['cert']), ('solved', 'sample'))
        r = self.fam('y18_9-9_f1_a5')
        self.assertEqual((r['status'], r['cert'], r['parent'], r['closed_t']), ('closed', 'full', None, None))
        self.assertIn('y99_99_a1', r['cert_detail'])
        self.assertEqual([self.fam(n)['via'] for n in ('y16_8-8_a3', 'y18_9-9_a5', 'y18_9-9_f1_a5', 'd141', 'y14_7-7_a3')],
                         ['proof', 'tree', 'restriction', 'tree', None])

    def test_tree_cpu_and_selection(self):
        t = self.fam('y18_9-9_a5')['trees'][0]
        self.assertEqual(t['cpu_s'], 42.0)
        self.assertEqual(t['ledger_cpu_s'], 42)
        self.assertNotIn('cpu_mismatch', t)
        self.assertEqual(t['log_cpu_s'], 42.0)
        self.assertTrue(t['sample_checked'])
        day = {h['day']: h for h in self.snaps[0]['history']}['2026-12-20']
        self.assertEqual(day['cpu_by_kind'].get('tree'), 42 + 4)      # each attempt once, from the run logs (y22 has none)
        d = self.fam('d141')['trees']
        self.assertEqual([x['dir'].split('/')[-1] for x in d], ['tree14-d141lex', 'd141'])   # certified tree first
        self.assertTrue(d[0].get('selected'))
        self.assertEqual((d[0]['closed'], d[0]['pending'], d[0]['cpu_s']), (4, 0, 100.0))
        self.assertEqual(d[1]['pending'], 8)

    def test_stable_across_refreshes(self):
        strip = lambda s: [{k: v for k, v in f.items()} for f in s['families']]
        self.assertEqual(strip(self.snaps[0]), strip(self.snaps[1]))
        self.assertEqual(self.snaps[0]['history'], self.snaps[1]['history'])
        self.assertEqual(self.snaps[0]['coverage'], self.snaps[1]['coverage'])

    def test_no_private_paths(self):
        text = json.dumps(self.snaps[0])
        self.assertNotIn(self.sf, text)
        self.assertNotIn(os.path.expanduser('~'), text)

    def test_missing_index_keeps_last_snapshot(self):
        p = os.path.join(self.sf, 'results', 'ledger', 'family-index.tsv')
        with open(p) as fh:
            keep = fh.read()
        try:
            write(p, HDR)
            env = dict(os.environ, RAMSEY_SF=self.sf, CONSOLE_CACHE=self.cache, CONSOLE_NO_PROBES='1',
                       CONSOLE_INDEX_MIN_ROWS='1')
            out = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'collect.py')], env=env,
                                 capture_output=True, text=True, timeout=120)
            self.assertEqual(out.returncode, 2)
            self.assertEqual(out.stdout, '')
            self.assertIn('keeping the last snapshot', out.stderr)
        finally:
            write(p, keep)


# ---------------------------------------------------------------- the M1's trees, read on the M1 (synthetic only)
def m1_folder(d):
    """A folder laid out like the M1's tree runner: one tree with a checkpoint and a log, a non-tree folder, and the
    runner's result lines."""
    w = os.path.join(d, 'w3')
    node = lambda i, st, cpu: {'id': i, 'state': st, 'cpu': cpu, 'assign': [[1, 1]] * 3}
    write(os.path.join(w, 'ytree10m-y30_15-15_a1', 'nodes.json'), json.dumps({'nodes': [
        node(0, 'split', 31.0), node(1, 'closed', 5.0), node(2, 'pending', 0), node(3, 'running', 0)]}))
    write(os.path.join(w, 'ytree10m-y30_15-15_a1.log'),
          '2026-12-21T13:00:00Z start\n'
          '2026-12-21T13:00:31Z cube 0 d2 split timeout cpu 31.00 clauses 9\n'
          '2026-12-21T13:01:00Z cube 1 d3 closed complete cpu 5.00 clauses 4\n')
    write(os.path.join(w, 'famx', 'y30_15-15_a1.txt'), 'x\n')
    write(os.path.join(w, 'm1trees.tsv'),
          'y30_15-15_a1 9 1.00 started m1 -\n'
          'y32_16-16_a1 9 1.00 started m1 -\n'
          'y32_16-16_a1 9 1.00 B 3600 parked early (R1, 4 pending), state saved\n')
    return w


class M1Trees(unittest.TestCase):
    """The M1 summarises its own trees (collect.py's source is sent to it over ssh) the way the M4's are read."""

    def test_summaries_read_like_m4_trees(self):
        with tempfile.TemporaryDirectory() as d:
            w = m1_folder(d)
            got = collect.m1_tree_summaries(w, os.path.join(d, 'cache'))
            self.assertEqual(sorted(got['trees']), ['ytree10m-y30_15-15_a1'])
            t = got['trees']['ytree10m-y30_15-15_a1']
            want = collect.read_tree(os.path.join(w, 'ytree10m-y30_15-15_a1', 'nodes.json'),
                                     [os.path.join(w, 'ytree10m-y30_15-15_a1.log')])
            self.assertEqual(json.loads(json.dumps([t['summary'], t['log']])), json.loads(json.dumps(list(want))))
            self.assertEqual(t['summary']['nodes'], 4)
            self.assertEqual(t['zero_files'], [])
            self.assertEqual(got['results'], ['y32_16-16_a1 9 1.00 B 3600 parked early (R1, 4 pending), state saved'])
            real = collect.read_tree                        # a second refresh re-reads nothing that has not moved
            collect.read_tree = lambda *a: self.fail('re-parsed an unchanged tree')
            try:
                again = collect.m1_tree_summaries(w, os.path.join(d, 'cache'))
            finally:
                collect.read_tree = real
            self.assertEqual(json.loads(json.dumps(again)), json.loads(json.dumps(got)))

    def test_the_ssh_command_runs_the_shipped_source(self):
        with tempfile.TemporaryDirectory() as d:
            w = m1_folder(d)
            argv = collect.m1_command('w3')
            self.assertEqual(argv[0], 'python3')            # the M1's own python; the M4's path means nothing there
            with open(collect.__file__) as f:
                src = f.read()
            out = subprocess.run([sys.executable] + argv[1:], input=src, cwd=d, capture_output=True, text=True,
                                 timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout),
                             json.loads(json.dumps(collect.m1_tree_summaries(w, os.path.join(d, 'other-cache')))))


ESTIMATE = ('2026-12-08T05:13:49Z SAMPLE ESTIMATE: y30_15-15_a1, depth 14 (16384 cubes), 10 sampled (seed 1): 3 closed, '
            '7 open at the cap; case CPU mean 12.3 s, median 13.9 s, max 14.1 s; whole split about 201949 CPU-s = '
            '56.1 CPU-h (a LOWER BOUND: open cases counted at their CPU so far); pruned before any K-clause: 0 of 10\n')


def m1_tree(states, cpu, last, zeros=()):
    """One tree as the M1 reports it (read_tree's two parts)."""
    return {'summary': {'states': states, 'cpu': cpu, 'depth': 12, 'nodes': sum(states.values()), 'zeros': list(zeros)},
            'log': {'day': {last[:10]: cpu}, 'first': last[:10] + 'T09:00:00Z', 'last': last, 'flags': {},
                    'tail': 'cube 9 d12 pending timeout cpu 31.0', 'zero_lines': [], 'log_cpu': cpu, 'extra_cpu': 0},
            'mtime': 1766300000.0, 'zero_files': []}


class M1EndToEnd(unittest.TestCase):
    """The collector with the M1's last report kept in its cache (the tests never ssh)."""

    @classmethod
    def setUpClass(cls):
        sf = cls.sf = make_sf()
        R = os.path.join(sf, 'results')
        with open(os.path.join(R, 'ledger', 'family-index.tsv'), 'a') as f:
            f.write(''.join(f'{n}\t282\t9\twave 3\t{st}\t{c}\t\t\tx\n' for n, st, c in (
                ('y30_15-15_a1', 'open', 'none'), ('y32_16-16_a1', 'open', 'none'), ('y34_17-17_a1', 'open', 'none'),
                ('y36_18-18_a1', 'solved', 'tree-sample: 2 of 40 leaf proofs checked (5%); full check pending'))))
        with open(os.path.join(R, 'ledger', 'cube-tree-sampled.tsv'), 'a') as f:      # a closed M1 tree, mirrored home
            f.write('M1\ty36_18-18_a1\t9\t40\t2\t0.05\t1\t77\tresults/cube-tree/a3/m1/ytree10m-y36_18-18_a1.log\n')
        write(os.path.join(R, 'cube-tree', 'a3', 'm1', 'ytree10m-y36_18-18_a1.log'),
              '2026-12-19T10:00:00Z cube 0 d2 closed complete cpu 77.0 clauses 1\nSAMPLE CHECK: y36_18-18_a1\n')
        tri = os.path.join(R, 'cube-tree', 'a3', 'triage', 'y30_15-15_a1')
        write(os.path.join(tri, 'nodes.json'), json.dumps({'nodes': [
            {'id': i, 'state': 'closed' if i < 3 else 'open', 'cpu': 10.0, 'assign': [[1, 1]] * 14} for i in range(10)]}))
        write(tri + '.log', ESTIMATE)
        cls.cache = tempfile.mkdtemp()
        write(os.path.join(cls.cache, 'm1-trees.json'), json.dumps({'t': '2026-12-21T16:10:00Z', 'trees': {
            'ytree10m-y30_15-15_a1': m1_tree({'closed': 1210, 'split': 875, 'pending': 2434, 'running': 5}, 65900.0,
                                             '2026-12-21T16:07:32Z'),
            'ytree10m-y32_16-16_a1': m1_tree({'closed': 9, 'split': 3, 'pending': 4}, 3600.0, '2026-12-21T11:40:12Z'),
            'ytree10m-y34_17-17_a1': m1_tree({'closed': 2, 'zero': 1}, 50.0, '2026-12-21T12:00:00Z', zeros=[17]),
            'ytree10m-y36_18-18_a1': m1_tree({'closed': 40}, 999999.0, '2026-12-19T10:00:00Z')},
            'results': ['y32_16-16_a1 9 1.00 B 3600 parked early (R1, 4 pending), state saved']}))
        cls.snap = run_collect(sf, cls.cache)
        cls.fams = {f['name']: f for f in cls.snap['families']}

    def test_a_tree_on_the_m1_counts(self):
        f = self.fams['y30_15-15_a1']
        t = next(t for t in f['trees'] if t['kind'] == 'tree')
        self.assertEqual((t['host'], t['nodes'], t['closed'], t['split'], t['pending']), ('m1', 4524, 1210, 875, 2439))
        self.assertEqual(t['dir'], 'results/cube-tree/a3/m1/ytree10m-y30_15-15_a1')
        self.assertEqual(f['cpu_parts']['tree'], 65900.0)
        self.assertEqual(f['cpu_s'], 65900.0 + 100.0)
        self.assertEqual(f['last_t'], '2026-12-21T16:07:32Z')
        self.assertIn('m1', f['hosts'])
        day = {h['day']: h for h in self.snap['history']}['2026-12-21']
        self.assertEqual(day['cpu_by_host']['m1'], 65900.0 + 3600.0 + 50.0)

    def test_a_parked_m1_tree_parks_its_family(self):
        f = self.fams['y32_16-16_a1']
        self.assertEqual((f['status'], f['runner_state']), ('parked', 'B'))
        self.assertEqual(f['cpu_s'], 3600.0)

    def test_a_witness_on_the_m1_is_a_candidate(self):
        f = self.fams['y34_17-17_a1']
        self.assertEqual(f['status'], 'zero')
        self.assertEqual(f['candidates'][0]['host'], 'm1')

    def test_a_tree_mirrored_home_is_not_counted_twice(self):
        f = self.fams['y36_18-18_a1']
        self.assertEqual([(t['host'], round(t['cpu_s'])) for t in f['trees']], [('m1', 77)])
        self.assertEqual(f['status'], 'solved')

    def test_triage_reads_as_a_sample_with_its_estimate(self):
        f = self.fams['y30_15-15_a1']
        t = next(t for t in f['trees'] if t['kind'] == 'triage')
        self.assertEqual((t['estimate_cpu_s'], t['estimate_lower_bound']), (201949, True))
        e = next(e for e in f['events'] if e['kind'] == 'triage')
        self.assertEqual(e['detail'], '10 sampled cubes at depth 14: 3 closed, 7 hit the time cap; '
                                      'the whole tree needs at least 56.1 CPU-h')

    def test_no_private_paths(self):
        self.assertNotIn(self.sf, json.dumps(self.snap))


# ---------------------------------------------------------------- Z1 distance (Toeplitz) search, synthetic only
CANARY = 'CANARY-7f3e'           # planted in every private field; it must never reach the snapshot
DAY = '2026-12-22'
KEY_260 = 'toeplitz-v1:prefix:n282:k8:L260:b281:000000000260'


def z1_attempt(aid, arm, n, L, cpu, result, check='none', gate='none', start='01:00:00', end='01:10:00', seq=1,
               check_cpu=None, case=None, **private):
    return {'v': 1, 'attempt_id': aid, 'case_id': case or f'toeplitz-v1:{arm}:n{n}:k8:L{L}:b0:-', 'arm': arm,
            'n': n, 'k': 8, 'L': L, 'host': 'm4', 'cap_s': 28800 if arm == 'prefix' else 3600,
            'start': f'{DAY}T{start}Z', 'end': f'{DAY}T{end}Z' if end else None, 'cpu_s': cpu,
            'check_cpu_s': check_cpu, 'result': result, 'check': check, 'gate': gate, 'seq': seq,
            'private': dict({'evidence': f'/Volumes/{CANARY}/x', 'binary': f'/Users/{CANARY}/bin',
                             'check_out': f'{CANARY} raw output', 'review_clearance': False}, **private)}


def z1_fixture(sf, verified=False, heartbeat_age=10, prefix_state=('paused', 'check'), active=None):
    """the plan's example: a1 interrupted and retried as a2 (same case), a3 a timeout, b1 a cleared Paley control"""
    z = os.path.join(sf, 'results', 'toeplitz', 'z1')
    at = os.path.join(z, 'attempts')
    os.makedirs(at, exist_ok=True)
    rows = [z1_attempt('a1', 'prefix', 282, 260, 600.0, 'interrupted', case=KEY_260, seq=1, ack='2026-12-22T01:15:00Z'),
            z1_attempt('a2', 'prefix', 282, 260, 3600.0, 'unsat', 'verified' if verified else 'pending',
                       case=KEY_260, start='01:20:00', end='02:20:00', seq=2, check_cpu=40.0 if verified else None),
            z1_attempt('a3', 'prefix', 282, 250, 28800.0, 'timeout', case='toeplitz-v1:prefix:n282:k8:L250:b281:x',
                       start='03:00:00', end='11:00:00', seq=3),
            z1_attempt('b1', 'reach', 200, 0, 300.0, 'witness', 'verified', 'control', start='12:00:00',
                       end='12:05:00', seq=1, check_cpu=0.0, review_clearance=True, zeros=[CANARY + '0110'])]
    if active:
        rows.append(z1_attempt('a4', 'prefix', 282, 240, None, 'running', case='toeplitz-v1:prefix:n282:k8:L240:b281:y',
                               start='12:30:00', end=None, seq=4, pid=4242))
    for r in rows:
        write(os.path.join(at, r['attempt_id'] + '.json'), json.dumps(r))
    write(os.path.join(at, 'a9.json.tmp123'), '{half')                    # a temporary file: ignored
    hb = collect.iso(time.time() - heartbeat_age)
    write(os.path.join(z, 'prefix.json'), json.dumps({'v': 1, 'arm': 'prefix', 'active': active, 'heartbeat': hb,
                                                      'budget_s': 360000, 'state': prefix_state[0],
                                                      'reason': prefix_state[1], 'disk_hold': False}))
    write(os.path.join(z, 'reach.json'), json.dumps({'v': 1, 'arm': 'reach', 'active': None, 'heartbeat': hb,
                                                     'budget_s': 720000, 'state': 'idle', 'reason': 'launch-limit'}))
    return z


class ToeplitzRead(unittest.TestCase):
    """read_toeplitz alone: the plan's numbers and the validation rules"""

    def test_example_before_and_after_the_check(self):
        sf = tempfile.mkdtemp()
        z = z1_fixture(sf)
        r = collect.read_toeplitz(z, time.time())
        t = r['summary']
        self.assertEqual((t['v'], t['stale']), (1, False))
        p, q = t['prefix'], t['reach']
        self.assertEqual((p['attempts'], p['levels'], q['attempts'], q['levels']), (3, 2, 1, 1))
        self.assertEqual((p['min_checked_L'], p['pending_checks'], p['timeouts']), (None, 1, 1))
        self.assertEqual(p['solver_cpu_s'] + q['solver_cpu_s'], 33300)
        self.assertEqual(r['days'], {DAY: {'m4': 33300.0}})
        self.assertEqual((q['highest_verified_n'], q['highest_eligible_n'], q['controls']), (200, None, 1))
        z1_fixture(sf, verified=True)
        t = collect.read_toeplitz(z, time.time())['summary']
        p = t['prefix']
        self.assertEqual((p['min_checked_L'], p['next_open_L'], p['pending_checks']), (260, 250, 0))
        self.assertEqual(p['check_cpu_s'] + t['reach']['check_cpu_s'], 40)
        self.assertEqual(p['solver_cpu_s'], 33000, 'a check never changes the CPU charged to a solve')
        self.assertEqual([(x['L'], x['outcome']) for x in p['recent']], [(250, 'timeout'), (260, 'checked UNSAT')])
        self.assertEqual(p['recent'][1]['cpu_s'], 4200, 'a case carries all its attempts')
        self.assertEqual(set(p['recent'][0]), {'n', 'L', 'outcome', 'cpu_s', 'end'})

    def test_no_z1_means_no_panel(self):
        r = collect.read_toeplitz(os.path.join(tempfile.mkdtemp(), 'missing'), time.time())
        self.assertEqual((r['state'], r['summary']), ('absent', None))

    def test_invalid_records_fail_the_read(self):
        bad = [('v', 2), ('attempt_id', 'other'), ('cpu_s', -1), ('cpu_s', float('nan')), ('end', '2026-12-22 01:00'),
               ('result', 'done'), ('n', 600), ('L', 282), ('arm', 'wide'), ('check', 'verified')]
        for field, value in bad:
            sf = tempfile.mkdtemp()
            z = z1_fixture(sf)
            p = os.path.join(z, 'attempts', 'a3.json')
            with open(p) as f:
                a = json.load(f)
            a[field] = value                      # a3 is a timeout: 'verified' is an impossible check for it
            write(p, json.dumps(a).replace('NaN', 'NaN'))
            r = collect.read_toeplitz(z, time.time())
            self.assertEqual(r['state'], 'failed', field)
            self.assertTrue(r['warnings'] and all(w.startswith('Z1: ') for w in r['warnings']), field)
            self.assertNotIn(CANARY, json.dumps(r['warnings']))

    def test_stale_heartbeat_claims_no_job(self):
        sf = tempfile.mkdtemp()
        z = z1_fixture(sf, heartbeat_age=200, prefix_state=('running', 'solving'), active='a4')
        r = collect.read_toeplitz(z, time.time())
        self.assertTrue(r['summary']['stale'])
        self.assertIsNone(r['summary']['prefix']['current'])
        self.assertEqual(r['jobs'], [])
        z = z1_fixture(sf, heartbeat_age=5, prefix_state=('running', 'solving'), active='a4')
        r = collect.read_toeplitz(z, time.time())
        self.assertEqual(r['jobs'], [{'label': 'Toeplitz · prefix', 'detail': 'n=282 · L=240'}])
        self.assertEqual(r['summary']['prefix']['current'],
                         {'n': 282, 'L': 240, 'outcome': 'running', 'cpu_s': None, 'end': None})
        self.assertEqual(r['days'], {DAY: {'m4': 33300.0}}, 'a running attempt adds no CPU')
        self.assertEqual(r['warnings'], [], 'and no unknown-CPU warning')

    def test_stop_reasons_never_announce_a_witness(self):
        sf = tempfile.mkdtemp()
        for reason, shown in (('witness', 'review'), ('candidate-review', 'review'), ('guard:ZERO-STOP', 'guard'),
                              ('guard:STOP-DISK', 'guard'), ('two-timeouts', 'two-timeouts')):
            z = z1_fixture(sf, prefix_state=('stopped', reason))
            self.assertEqual(collect.read_toeplitz(z, time.time())['summary']['prefix']['stop_reason'], shown)

    def test_witness_outcomes_need_clearance(self):
        sf = tempfile.mkdtemp()
        z = z1_fixture(sf, verified=True)
        p = os.path.join(z, 'attempts', 'b2.json')
        a = z1_attempt('b2', 'reach', 231, 0, 50.0, 'witness', 'verified', 'eligible', start='13:00:00',
                       end='13:01:00', seq=2, zeros=[CANARY])
        write(p, json.dumps(a))
        q = collect.read_toeplitz(z, time.time())['summary']['reach']
        self.assertEqual((q['highest_verified_n'], q['highest_eligible_n']), (200, None), 'held until cleared')
        self.assertEqual(q['recent'][0]['outcome'], 'under review')
        a['private']['review_clearance'] = True
        write(p, json.dumps(a))
        q = collect.read_toeplitz(z, time.time())['summary']['reach']
        self.assertEqual((q['highest_verified_n'], q['highest_eligible_n']), (231, 231))
        self.assertEqual(q['recent'][0]['outcome'], 'verified witness')

    def test_wrappers_are_not_solvers(self):
        lines = ['/usr/bin/time -l /x/perm_sat_up-z1 --toeplitz in.txt 8 1 certs 28800',
                 '/x/perm_sat_up-z1 --toeplitz in.txt 8 1 certs 28800',
                 'python3 -B scripts/run_toeplitz.py prefix --budget-h 300 --live --bin /x/perm_sat_up-z1',
                 '/x/perm_sat_up-20261218S fam.txt 8 1 certs 300']
        self.assertEqual(sum(collect.is_solver(l) for l in lines), 2)


class OrbitSnapshot(unittest.TestCase):
    """verdicts through a smaller family, and the trees that prove them (12-24)"""

    @staticmethod
    def fixture(sf, stronger=False):
        R = os.path.join(sf, 'results')
        S = ', on the smaller family y20_20_a3 inside it'
        with open(os.path.join(R, 'ledger', 'family-index.tsv'), 'a') as f:
            for n in ('y40_20-10_a3', 'y42_20-20_a3', 'y44_20-14_a3'):         # one smaller family settles all three
                f.write(f'{n}\t{283 if n[1:3] == "44" else 282}\t9\twave 3\t' + ('closed\trestriction of y20_20_a3 (inherits its certificate)' if stronger else
                        f'solved\ttree-sample: 5 of 100 leaf proofs checked (5%){S}') + '\t\te\tx\n')
        with open(os.path.join(R, 'ledger', 'cube-tree-sampled.tsv'), 'a') as f:
            for n in ('y40_20-10_a3', 'y42_20-20_a3', 'y44_20-14_a3'):
                f.write(f'M4\t{n}\t9\t100\t5\t0.05\t1\t0\tresults/orbit-restriction-20261223/certified/y20_20_a3.sample\ty20_20_a3\n')
        led = 'family\tpoints\tsmaller_family\tsmaller_points\tdeleted_points\tgrade\tfirst_accepted\tevidence\n'
        for n, k in (('y40_20-10_a3', 282), ('y42_20-20_a3', 282), ('y44_20-14_a3', 283)):
            led += f'{n}\t{k}\ty20_20_a3\t200\t82\tsample\t2026-12-23T21:34:00Z\te\n'
            if stronger:
                led += f'{n}\t{k}\ty20_20_a3\t200\t82\tfull\t2026-12-24T09:00:00Z\te\n'
        write(os.path.join(R, 'ledger', 'orbit-closures.tsv'), led)
        O = os.path.join(R, 'orbit-restriction-20261223')
        node = lambda i, st, cpu, **k: dict({'id': i, 'state': st, 'cpu': cpu, 'assign': [[1, 1]] * 14}, **k)
        line = lambda t, i, st, cpu: f'{t} cube {i} d14 {st} complete cpu {cpu} clauses 1\n'
        write(os.path.join(O, 'trees.tsv'), 'y20_20_a3\tnone\t0.02\t2 cases\ny22_22_a3\tzero\t0.01\t1 cases\ny24_24_a5\tnone\t0.01\t1 cases, on the M1\n')
        write(os.path.join(O, 'restrictions.tsv'), 'h\n' + ''.join(f'A\t282\t9\t{n}\t{p}\t60\t-\n' for n, p in (('y20_20_a3', 200), ('y22_22_a3', 196), ('y24_24_a5', 210), ('y26_26_a5', 220))))
        write(os.path.join(O, 'states.json'), json.dumps({'y20_20_a3': {'state': 'full' if stronger else 'sampled'}, 'y22_22_a3': {'state': 'witness'},
                                                          'y24_24_a5': {'state': 'pending'}, 'y28_28_a5': {'state': 'rejected', 'why': '/Users/someone/private'}}))
        T = os.path.join(O, 'trees')
        log = line('2026-12-23T10:00:00Z', 0, 'closed', 60.0) + line('2026-12-24T01:00:00Z', 1, 'closed', 12.0)       # over midnight
        write(os.path.join(T, 't-y20_20_a3', 'nodes.json'), json.dumps({'nodes': [node(0, 'closed', 60.0), node(1, 'closed', 12.0)]}))
        write(os.path.join(T, 't-y20_20_a3', 'run.log'), log)
        write(os.path.join(T, 'y20_20_a3.log'), log)                                                                 # the same lines twice
        write(os.path.join(T, 't-y22_22_a3', 'nodes.json'), json.dumps({'nodes': [node(0, 'zero', 30.0)]}))
        write(os.path.join(T, 'y22_22_a3.log'), line('2026-12-23T11:00:00Z', 0, 'closed', 30.0))
        for d in ('t-y24_24_a5', 't-y26_26_a5'):                                                                      # copied from the M1; half copied
            write(os.path.join(T, d, 'nodes.json'), json.dumps({'nodes': [node(0, 'closed', 20.0)]}))
        write(os.path.join(T, 'y24_24_a5.log'), line('2026-12-23T12:00:00Z', 0, 'closed', 20.0))
        write(os.path.join(T, 't-y26_26_a5', 'COPYING'), '')
        write(os.path.join(O, 'single6.jsonl'), json.dumps({'name': 'y20_20_a3', 'cpu': 100, 'utc': '2026-12-23T09:00:00Z', 'status': 'timeout', 'zeros': []}) + '\n')

    @classmethod
    def setUpClass(cls):
        cls.base = run_collect(make_sf(), tempfile.mkdtemp())
        cls.sf, cls.cache = make_sf(), tempfile.mkdtemp()
        cls.fixture(cls.sf)
        t = lambda cpu: {'summary': {'states': {'closed': 1}, 'cpu': cpu, 'depth': 14, 'nodes': 1, 'zeros': []}, 'mtime': 1, 'zero_files': [],
                         'log': {'day': {'2026-12-23': cpu}, 'first': None, 'last': '2026-12-23T12:00:00Z', 'flags': {}, 'tail': '', 'zero_lines': [], 'log_cpu': cpu, 'extra_cpu': 0}}
        write(os.path.join(cls.cache, 'm1-orbit.json'), json.dumps({'t': '2026-12-23T12:30:00Z', 'results': [],
              'trees': {'ytree14m-y24_24_a5': t(20.0), 'ytree14m-y26_26_a5': t(7.0)}}))                                # the first is also here
        cls.snaps = [run_collect(cls.sf, cls.cache), run_collect(cls.sf, cls.cache)]
        cls.later = make_sf()
        cls.fixture(cls.later, stronger=True)
        cls.full = run_collect(cls.later, cls.cache)

    def fam(self, snap, name):
        return next(f for f in snap['families'] if f['name'] == name)

    def test_a_sampled_verdict_names_its_source_and_the_day_it_was_accepted(self):
        for n in ('y40_20-10_a3', 'y42_20-20_a3', 'y44_20-14_a3'):
            f = self.fam(self.snaps[0], n)
            self.assertEqual((f['status'], f['cert'], f['via'], f['parent'], f['parent_name']), ('solved', 'sample', 'restriction', None, 'y20_20_a3'))
            self.assertEqual((f['closed_t'], f['closed_t_source'], f['check_est_s']), ('2026-12-23T21:34:00Z', 'accepted', 0.0))
            self.assertIn('5 of 100 leaf proofs', f['cert_detail'])
            self.assertEqual(f['trees'], [])                    # the smaller family's tree is not this family's

    def test_a_stronger_proof_replaces_the_grade_and_the_date_and_is_counted_once(self):
        f = self.fam(self.full, 'y40_20-10_a3')
        self.assertEqual((f['status'], f['via'], f['closed_t']), ('closed', 'restriction', '2026-12-24T09:00:00Z'))
        self.assertEqual(self.snaps[0]['orbit']['total'], {'full': [0, 0], 'sample': [3, 2]})
        self.assertEqual(self.full['orbit']['total'], {'full': [3, 2], 'sample': [0, 0]})

    def test_a_family_sampled_on_its_own_tree_keeps_its_own_story(self):
        f = self.fam(self.snaps[0], 'y18_9-9_a5')
        self.assertEqual((f['via'], f['parent_name']), ('tree', None))
        self.assertTrue(f['trees'])

    def test_tree_states(self):
        T = {t['name']: t for t in self.snaps[0]['orbit']['trees']}
        self.assertEqual({k: (t['state'], t['host']) for k, t in T.items()}, {'y20_20_a3': ('sampled', 'm4'), 'y22_22_a3': ('witness', 'm4'),
                                                                               'y24_24_a5': ('pending', 'm1'), 'y26_26_a5': ('paused', 'm1')})
        self.assertEqual((T['y20_20_a3']['points'], T['y20_20_a3']['closes']), (200, {'full': [0, 0], 'sample': [3, 2]}))
        self.assertEqual(self.snaps[0]['orbit']['hold'], ['y28_28_a5'])

    def test_every_attempt_counts_once_for_its_machine_and_day(self):
        for s in self.snaps:
            D = {h['day']: h for h in s['history']}
            B = {h['day']: h for h in self.base['history']}
            # M4: 60 + 30 for the witness + 100 for the failed whole solve; M1: 20 (once, though both machines hold it) + 7 (half copied)
            self.assertEqual(D['2026-12-23']['cpu_by_host'], {'m4': 190.0, 'm1': 27.0})
            self.assertEqual(D['2026-12-23']['cpu_by_kind'], {'orbit': 217.0})
            self.assertEqual(D['2026-12-24']['cpu_by_kind']['orbit'], 12.0)       # other fixture trees have no log and take today's date
            self.assertEqual({d: h for d, h in D.items() if d < '2026-12-23'}, {d: h for d, h in B.items() if d < '2026-12-23'})

    def test_a_proof_check_is_not_a_solve(self):
        import collect
        old, collect.ORBIT, collect.LG = (collect.ORBIT, collect.LG), os.path.join(self.sf, 'results', 'orbit-restriction-20261223'), os.path.join(self.sf, 'results', 'ledger')
        try:
            o = collect.read_orbit(collect.Cache(tempfile.mkdtemp()), {'y22_22_a3': ['m4']}, {'y20_20_a3'}, None, lambda f: 'sample')
        finally:
            collect.ORBIT, collect.LG = old
        self.assertEqual([(t['name'], t['state']) for t in o['summary']['trees'][:2]], [('y22_22_a3', 'running'), ('y20_20_a3', 'checking')])
        self.assertEqual([t['name'] for t in o['active']], ['y22_22_a3'])

    def test_time_on_a_rented_box_is_the_boxes(self):
        """a tree begun on the M4, taken on by a box, finished and checked here; and one still running on a box"""
        import collect
        sf, stage = make_sf(), tempfile.mkdtemp()
        O, T = os.path.join(sf, 'results', 'orbit-restriction-20261223'), os.path.join(sf, 'results', 'orbit-restriction-20261223', 'trees')
        node = lambda i, st, cpu: {'id': i, 'state': st, 'cpu': cpu, 'assign': [[k, 1] for k in range(14)]}
        line = lambda t, i, cpu: f'{t} cube {i} d14 closed complete cpu {cpu} clauses 1\n'
        here, box, back = line('2026-12-25T01:00:00Z', 0, 5.0), line('2026-12-25T02:00:00Z', 1, 70.0), line('2026-12-25T03:00:00Z', 2, 9.0)
        write(os.path.join(O, 'trees.tsv'), 'y18_18_a5\tnone\t0.01\t1 cases\ny20_20_a3\tnone\t0.02\t3 cases, on a GB10\n')
        write(os.path.join(T, 't-y20_20_a3', 'nodes.json'), json.dumps({'nodes': [node(0, 'closed', 5.0), node(1, 'closed', 70.0), node(2, 'closed', 9.0)]}))
        write(os.path.join(T, 't-y20_20_a3', 'run.log'), here + back)
        write(os.path.join(T, 'y20_20_a3.log'), here + '2026-12-25T02:30:00Z --- resumed on a GB10 (x); its log follows ---\n' + box + '--- end of the GB10 log ---\n' + back)
        # running on a box: the state there holds the 5 s spent here before, its days only the box's own 30 s
        write(os.path.join(T, 't-y22_22_a3', 'nodes.json'), json.dumps({'nodes': [node(0, 'closed', 5.0), node(1, 'pending', None)]}))
        write(os.path.join(T, 'y22_22_a3.log'), here)
        write(os.path.join(stage, 'orbit-live.json'), json.dumps({'t': 'x', 'boxes': {'77': {'y22_22_a3': {'cases': 3, 'done': 2, 'cpu_s': 35.0, 'day': {'2026-12-25': 30.0}, 'last': None},
                                                                                             'y26_26_a5': {'cases': 3, 'done': 3, 'cpu_s': 1.0, 'day': {'2026-12-25': 1.0}, 'last': None}}}}))     # the second came home since
        old, collect.ORBIT, collect.LG, collect.GQ = (collect.ORBIT, collect.LG, collect.GQ), O, os.path.join(sf, 'results', 'ledger'), stage
        try:
            o = collect.read_orbit(collect.Cache(tempfile.mkdtemp()), {'y22_22_a3': ['gb10-77']}, set(), None, lambda f: None,
                                   {'77': {'trees': {'t-y22_22_a3': {}, 't-y24_24_a5': {}, 'ytree10xb-y30_30_a7': {}}}})
        finally:
            collect.ORBIT, collect.LG, collect.GQ = old
        self.assertEqual({h: c for h, c in o['days']['2026-12-25'].items()}, {'m4': 19.0, 'gb10': 100.0})
        R = {t['name']: t for t in o['summary']['trees']}
        self.assertEqual((R['y20_20_a3']['host'], R['y20_20_a3']['state']), ('gb10', 'pending'))
        self.assertEqual([(t['name'], t['host'], t['cases_done'], t['cases']) for t in o['active']], [('y22_22_a3', 'gb10-77', 2, 3)])
        self.assertEqual(set(R), {'y20_20_a3', 'y22_22_a3'})           # one waiting on a box has nothing to show yet

    def test_no_new_family_rows_and_nothing_private(self):
        names = {f['name'] for f in self.snaps[0]['families']} - {f['name'] for f in self.base['families']}
        self.assertEqual(names, {'y40_20-10_a3', 'y42_20-20_a3', 'y44_20-14_a3'})
        self.assertNotIn('/Users/', json.dumps(self.snaps[0]))
        self.assertNotIn('orbit', self.base)


class ToeplitzSnapshot(unittest.TestCase):
    """the whole collector: Z1 adds its own CPU and panel, and changes nothing else"""

    @classmethod
    def setUpClass(cls):
        cls.base_sf, cls.sf = make_sf(), make_sf()
        cls.base = run_collect(cls.base_sf, tempfile.mkdtemp())
        z1_fixture(cls.sf)
        cls.cache = tempfile.mkdtemp()
        cls.before = run_collect(cls.sf, cls.cache)
        z1_fixture(cls.sf, verified=True)
        cls.after = [run_collect(cls.sf, cls.cache), run_collect(cls.sf, cls.cache)]

    def day(self, snap):
        return {h['day']: h for h in snap['history']}.get(DAY)

    def test_cpu_once_in_each_view(self):
        for snap in [self.before] + self.after:
            d = self.day(snap)
            self.assertEqual(d['cpu_by_host'], {'m4': 33300.0})
            self.assertEqual(d['cpu_by_kind'], {'toeplitz': 33300.0})
        self.assertIsNone(self.day(self.base))

    def test_nothing_else_changes(self):
        for snap in [self.before] + self.after:
            for key in ('families', 'candidates', 'passes', 'ledger', 'coverage'):
                self.assertEqual(snap[key], self.base[key], key)
            self.assertEqual([h for h in snap['history'] if h['day'] != DAY], self.base['history'])
        self.assertNotIn('toeplitz', self.base)
        self.assertEqual(self.after[0]['toeplitz']['prefix']['min_checked_L'], 260)
        self.assertIsNone(self.before['toeplitz']['prefix']['min_checked_L'])
        self.assertEqual(self.after[0]['toeplitz'], self.after[1]['toeplitz'] | {'as_of': self.after[0]['toeplitz']['as_of']})

    def test_allowlisted_fields_only(self):
        t = self.after[0]['toeplitz']
        self.assertEqual(set(t), {'v', 'as_of', 'stale', 'prefix', 'reach'})
        common = {'state', 'stop_reason', 'current', 'attempts', 'levels', 'timeouts', 'pending_checks',
                  'solver_cpu_s', 'check_cpu_s', 'budget_s', 'recent'}
        self.assertEqual(set(t['prefix']), common | {'min_checked_L', 'next_open_L'})
        self.assertEqual(set(t['reach']), common | {'highest_verified_n', 'highest_eligible_n', 'controls'})
        for snap in [self.before] + self.after:
            text = json.dumps(snap)
            for bad in (CANARY, self.sf, 'toeplitz-v1:', 'attempt_id'):
                self.assertNotIn(bad, text)

    def test_transient_failure_keeps_z1_cpu_once(self):
        z = os.path.join(self.sf, 'results', 'toeplitz', 'z1')
        away = z + '.away'
        os.rename(z, away)
        try:
            s = run_collect(self.sf, self.cache)
            self.assertEqual(self.day(s)['cpu_by_kind'], {'toeplitz': 33300.0})
            self.assertEqual(self.day(s)['cpu_by_host'], {'m4': 33300.0})
            self.assertTrue(s['toeplitz']['stale'])
            self.assertEqual(s['toeplitz']['prefix']['min_checked_L'], 260)
            self.assertIn('Z1: results unreadable; showing the last complete read', s['warnings'])
            self.assertEqual(s['families'], self.base['families'])
            fresh = run_collect(self.sf, tempfile.mkdtemp())            # no cache: a fresh install, no panel
            self.assertNotIn('toeplitz', fresh)
        finally:
            os.rename(away, z)
        s = run_collect(self.sf, self.cache)                              # recovery
        self.assertFalse(s['toeplitz']['stale'])

    def test_invalid_without_cache_rejects_the_snapshot(self):
        sf = make_sf()
        z = z1_fixture(sf)
        write(os.path.join(z, 'attempts', 'a3.json'), '{"v": 1')
        env = dict(os.environ, RAMSEY_SF=sf, CONSOLE_CACHE=tempfile.mkdtemp(), CONSOLE_NO_PROBES='1',
                   CONSOLE_INDEX_MIN_ROWS='1', CONSOLE_SCRUB_FILE=os.devnull)
        out = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'collect.py')], env=env,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual((out.returncode, out.stdout), (2, ''))
        self.assertIn('keeping the last snapshot', out.stderr)


def below_fixture(sf):
    """the below-282 test: a census (small families) split over two machines, and a sample of larger ones"""
    b, zh = os.path.join(sf, 'results', 'below282-20990101'), os.path.join(sf, 'results', 'zerohunt-20990101')
    write(os.path.join(b, 'census.tsv'), 'y40_40-20_a1\t160\t30\ny40_40-20_a3\t200\t90\ny40_40-20_a7\t204\t95\n')
    write(os.path.join(b, 'census-m1.tsv'), 'y40_40-20_a9\t240\t60\n')
    rec = lambda **k: json.dumps(dict({'cpu': 100, 'zeros': [], 'status': 'complete', 'host': 'm4',
                                       'utc': f'{DAY}T03:00:00Z'}, **k)) + '\n'
    write(os.path.join(b, 'census.jsonl'),
          rec(name='y40_40-20_a1', n=160, m=30, status='stopped', zeros=['0110'], recount=[160, 0, 0])
          + rec(name='y40_40-20_a3', n=200, m=90, status='timeout') + '{"name": "cut off mid-wri')
    write(os.path.join(b, 'census-m1.jsonl'), rec(name='y40_40-20_a9', n=240, m=60, host='m1'))
    write(os.path.join(b, 'zeros.tsv'), 'n\tparts\tfamily\trecount\tsource\tfound_utc\tcolours\n'
          f'160\t30\ty40_40-20_a1\tK8-free\tx\t{DAY}T03:00:00Z\t0110\n')
    write(os.path.join(zh, 'run8', 'families.tsv'), 'name\tn\tparts\tband\tlist\n'
          'y60_60-30_a1\t210\t120\t1\trun8\ny60_60-30_a7\t212\t180\t2\trun8\ny60_60-30_a11\t214\t130\t1\trun8-m1\n')
    write(os.path.join(zh, 'run8', 'list.txt'), 'y60_60-30_a1 210 | x\ny60_60-30_a7 212 | x\n')
    write(os.path.join(zh, 'run8', 'claims', 'y60_60-30_a7'), 'm4 123 x')
    write(os.path.join(zh, 'run8', 'results.jsonl'),
          rec(name='y60_60-30_a1', n=210, cap_cpu=300, status='stopped', zeros=['1'], host='gb10 77 m5'))
    write(os.path.join(zh, 'run8-m1', 'list.txt'), 'y60_60-30_a11 214 | x\n')
    write(os.path.join(zh, 'run9', 'list.txt'), 'y40_40-20_a3 200 | x\n')
    write(os.path.join(zh, 'run9', 'results.jsonl'), rec(name='y40_40-20_a3', n=200, cap_cpu=300, cpu=50))


class Below282(unittest.TestCase):
    """the below-282 test has its own part of the snapshot and leaves the 282-286 search as it was"""

    @classmethod
    def setUpClass(cls):
        cls.base_sf, cls.sf = make_sf(), make_sf()
        cls.base = run_collect(cls.base_sf, tempfile.mkdtemp())
        below_fixture(cls.sf)
        cls.snap = run_collect(cls.sf, tempfile.mkdtemp())
        cls.b = cls.snap['below282']
        cls.rows = {r[0]: r for r in cls.snap['below282_rows']}

    def test_each_family_has_one_row_with_its_best_answer(self):
        self.assertEqual(len(self.rows), len(self.snap['below282_rows']))
        got = {k: (r[1], r[2], r[3]) for k, r in self.rows.items()}
        self.assertEqual(got, {'y40_40-20_a1': (160, 30, 'zero'), 'y40_40-20_a3': (200, 90, 'none'),
                               'y40_40-20_a7': (204, 95, 'waiting'), 'y40_40-20_a9': (240, 60, 'none'),
                               'y60_60-30_a1': (210, 120, 'zero'), 'y60_60-30_a7': (212, 180, 'waiting'),
                               'y60_60-30_a11': (214, 130, 'waiting')})
        self.assertEqual(self.rows['y40_40-20_a3'][4], 150)              # both attempts' CPU
        self.assertEqual(self.rows['y60_60-30_a1'][5], 'gb10-77')
        self.assertEqual((self.rows['y40_40-20_a1'][7], self.rows['y60_60-30_a1'][7]), (True, False))   # recounted yet?

    def test_the_summary_adds_up(self):
        self.assertEqual(self.b['small'], {'listed': 4, 'zero': 1, 'none': 2, 'timeout': 0, 'waiting': 1})
        self.assertEqual(self.b['large'], {'listed': 3, 'zero': 1, 'none': 0, 'timeout': 0, 'waiting': 2})
        self.assertEqual((self.b['cpu_s'], self.b['v']), (450, 1))
        self.assertEqual([(z['n'], z['name'], z['recounted']) for z in self.b['top']],
                         [(210, 'y60_60-30_a1', False), (160, 'y40_40-20_a1', True)])
        by = {r['n']: r for r in self.b['by_n']}
        self.assertEqual(by[200]['small'], [0, 1, 0, 0])                 # zero, none, no answer, waiting
        self.assertEqual(by[212]['large'], [0, 0, 0, 1])

    def test_the_main_search_is_untouched(self):
        for key in ('families', 'candidates', 'passes', 'ledger', 'coverage'):
            self.assertEqual(self.snap[key], self.base[key], key)
        self.assertNotIn('below282', self.base)

    def test_cpu_counts_once_in_each_view(self):
        d = next(h for h in self.snap['history'] if h['day'] == DAY)
        self.assertEqual(d['cpu_by_host'], {'m4': 250, 'm1': 100, 'gb10': 100})
        self.assertEqual(d['cpu_by_kind'], {'below': 450})

    def test_jobs_name_the_test_and_count_zeros(self):
        hosts = {h['id']: h for h in self.snap['hosts']}
        m4 = {j['label']: j for j in hosts['m4']['jobs']}
        c = m4['Below 282: every family up to 100 parts']
        self.assertEqual((c['done'], c['total'], c['detail']), (2, 3, '1 K8-free colouring found'))
        self.assertNotIn('refuted', c)
        s = next(j for l, j in m4.items() if 'run8' in l)
        self.assertTrue(s['label'].startswith('Below 282: '))
        self.assertNotIn('refuted', s)
        m1 = {j['label']: j for j in hosts['m1']['jobs']}
        self.assertIn('Below 282: larger families, a sample (run8-m1)', m1)
        self.assertNotIn('Below 282: every family up to 100 parts', m1)          # its share is done

    def test_no_private_paths(self):
        self.assertNotIn('/Users/', json.dumps(self.snap['below282']) + json.dumps(self.snap['below282_rows']))


if __name__ == '__main__':
    unittest.main()
