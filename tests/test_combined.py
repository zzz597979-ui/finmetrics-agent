"""The 100-question view aggregates both batches without opening a grading scope."""
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from course_v4 import BANK
from review_v4 import ITEMS, OWNERS, ReviewStore, phase_tasks
from trial_records import trial_records, export_trials


class CombinedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = ReviewStore(self.root)

    def insert(self, phase):
        with self.store.db() as db:
            for task in phase_tasks(phase):
                q = task['qid']
                db.execute("INSERT INTO rules VALUES (?,1,'ref','{}','test','')", (q,))
                for system in OWNERS:
                    ident = system + q
                    raw = json.dumps({'reply': 'test'}) if system == 'SELF' else 'test'
                    timing = {'status':'完成', 'seconds':phase, 'tokens':1}
                    db.execute("INSERT INTO returns VALUES (?,?,?,?,?,?,?,1,'')",
                               (ident, phase, q, system, ident, json.dumps(timing), raw))
                    score = int(not (q == 'Q7' and system == 'SELF'))
                    detail = json.dumps({'checks': dict.fromkeys(ITEMS,'通过')})
                    db.execute("INSERT INTO grades VALUES (?,1,1,'定稿',?,?,'')", (ident,score,detail))

    def test_partial_summary_hides_scores_and_answers(self):
        self.insert(1)
        result = self.store.summary(compare=True)
        self.assertEqual((result['recorded'],result['missing'],result['common']), (150,150,50))
        self.assertFalse(result['reveal'])
        self.assertFalse(result['answers'])
        self.assertIsNone(result['systems'][0]['correct'])
        self.assertTrue(all('score' not in c for r in result['matrix'] for c in r['cells'].values()))
        with self.assertRaises(ValueError):
            self.store.export(0, formal=True)

    def test_joint_reveal_and_median(self):
        self.insert(1)
        self.insert(2)
        result = self.store.summary(compare=True)
        self.assertEqual((result['recorded'],result['graded'],result['common']), (300,300,100))
        self.assertEqual(result['divergence'], 1)
        self.assertEqual(result['answers']['Q7']['SELF']['score'], 0)
        self.assertEqual(len(result['rules']), 100)
        self.assertEqual(result['efficiency'][0]['seconds_median'], 1.5)
        self.assertEqual([b['recorded'] for b in result['batches']], [150,150])
        self.assertEqual(sum(m['total'] for m in result['modules'][:-2]), 100)
        self.assertEqual(self.store.progress(2)['recorded'], 150)
        private = self.store.summary(compare=True, anonymous=True)
        self.assertFalse(private['answers'])
        self.assertFalse(private['systems'])

    def test_trial_export_keeps_each_batch(self):
        research = Mock()
        research.listing.return_value = {'conversations': []}
        for phase in (1,2):
            task = next(t for t in BANK.values() if t['phase']==phase)
            (self.root / (task['qid']+'.json')).write_text(json.dumps(
                {'question':task['question'],'status':'完成'}), encoding='utf8')
        records = trial_records(research, self.root, 0)
        self.assertEqual(len(records), 2)
        files = export_trials(records, [r['id'] for r in records], 0)['files']
        text = next(v for k,v in files.items() if k.endswith('.csv'))
        rows = list(csv.reader(io.StringIO(text)))[1:]
        self.assertEqual({r[0] for r in rows}, {'1','2'})
        self.assertTrue(all(int(r[0]) == BANK[r[1]]['phase'] for r in rows))
