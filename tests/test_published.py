"""Archive summaries can be shared without local answer files."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from evaluation import published


class PublishedTests(unittest.TestCase):
    def test_paired_scores(self):
        rows = published.overview()['rows']
        self.assertEqual(len(rows), 100)
        for phase, before, after in [(1, 46, 50), (2, 43, 50)]:
            group = [r for r in rows if r['phase'] == phase]
            self.assertEqual(len(group), 50)
            self.assertEqual(sum(r['previous'] for r in group), before)
            self.assertEqual(sum(r['score'] for r in group), after)
        self.assertEqual(sum(bool(r['note']) for r in rows), 15)
        self.assertTrue(all('before' not in r and 'after' not in r for r in rows))

    def test_transfer_dataset_is_separate(self):
        rows = published.overview()['transfer']
        self.assertEqual(len(rows), 24)
        self.assertEqual({r['qid'] for r in rows}, {g+str(i) for g in 'ABCD' for i in range(1,7)})
        for key, scores, calls in [('old',16,46),('new',23,29)]:
            self.assertEqual(sum(r[key]['score'] for r in rows), scores)
            self.assertEqual(sum(r[key]['calls'] for r in rows), calls)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'docs').mkdir()
            (root/'docs/transfer24.json').write_text('{}')
            self.assertEqual(published.transfer_results(root), [])

    def test_local_only_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(published.evidence('Q23', root)['available'])
            with self.assertRaises(ValueError):
                published.evidence('../Q23', root)
            (root/'retest_snapshot').mkdir()
            (root/'retest_snapshot/Q23.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, '不一致'):
                published.evidence('Q23', root)

    def test_mismatch_or_duplicate_never_displays_scores(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'docs').mkdir()
            for name in ['docs/V4_scores.csv','docs/retest_snapshot.json','bank_v4.json']:
                shutil.copyfile(published.ROOT/name, root/name)
            scores = root/'docs/V4_scores.csv'
            text = scores.read_text('utf-8-sig')
            text += text.splitlines()[1] + '\n'
            scores.write_text(text, encoding='utf8')
            with self.assertRaisesRegex(ValueError, '变动'):
                published.overview(root)
            meta = root/'docs/retest_snapshot.json'
            m = json.loads(meta.read_text('utf8'))
            m['scores'] = published.fingerprint(text)
            meta.write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError, '重复'):
                published.overview(root)
