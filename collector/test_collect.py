"""Tests for collect.py, on synthetic records only (no real results, no machine probes).

Run: python3 -B -m unittest discover -s ramsey-console/collector -p 'test_*.py'
"""
import json
import os
import subprocess
import sys
import tempfile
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


class EndToEnd(unittest.TestCase):
    """A small fake single-flip-check tree, collected twice."""

    @classmethod
    def setUpClass(cls):
        cls.sf = tempfile.mkdtemp()
        sf = cls.sf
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
        write(os.path.join(zh, 'run2', 'list.txt'), 'y16_8-8_a3 283 | x\n')                 # listed, not started
        write(os.path.join(zh, 'zq.json'), json.dumps({'dir': 'run2', 'cap': 1200}))
        cls.cache = tempfile.mkdtemp()
        cls.snaps = [cls.collect(), cls.collect()]

    @classmethod
    def collect(cls):
        env = dict(os.environ, RAMSEY_SF=cls.sf, CONSOLE_CACHE=cls.cache, CONSOLE_NO_PROBES='1',
                   CONSOLE_INDEX_MIN_ROWS='1', CONSOLE_SCRUB_FILE=os.devnull)
        out = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'collect.py')], env=env,
                             capture_output=True, text=True, timeout=120)
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout)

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


if __name__ == '__main__':
    unittest.main()
