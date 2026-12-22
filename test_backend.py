"""Offline regression tests for preflight and model plan checks."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import agent
import batch
from checks import validate
from metrics import ROOT


def question(number):
    return (ROOT / 'questions' / f'Q{number}.txt').read_text(encoding='utf-8-sig')


class BackendTests(unittest.TestCase):
    @patch('agent.ask')
    def test_missing_csv_never_sent(self, ask):
        for q in ('读取 old_d1_wage.csv', 'd1_wage.csv 和 missing.csv', '读取 不存在.csv'):
            record = agent.run(q, live=True)
            self.assertEqual(record['status'], '运行失败')
            self.assertIn('文件', record['errors'][0]['error'])
            self.assertEqual(record['retries'], 0)
        ask.assert_not_called()

    @patch('agent.ask')
    def test_batch_checks_later_rows_before_first_request(self, ask):
        with TemporaryDirectory() as folder, patch.object(batch, 'ROOT', Path(folder).resolve()), \
                patch.object(batch, 'config', return_value=('mock', 'mock', '')):
            root = Path(folder)
            (root / 'questions').mkdir()
            for i in (1, 2):
                (root / f'questions/Q{i}.txt').write_text('test', encoding='utf8')
            sheet = root / 'A_SELF.csv'
            sheet.write_text('qid,status,answer_path,data_file\nQ1,待测,answers/SELF/Q1.txt,\n'
                             'Q2,待测,answers/SELF/Q2.txt,missing.csv\n', encoding='utf8')
            before = sheet.read_bytes()
            with self.assertRaisesRegex(ValueError, 'Q2'):
                batch.batch('A', live=True)
            ask.assert_not_called()
            self.assertFalse((root / 'version.json').exists())
            self.assertEqual(before, sheet.read_bytes())

    def test_two_models_and_peak(self):
        short = dict(op='ols', y='log_wage', x=['educ','exper','exper:exper','female','urban'])
        long = dict(short, x=short['x'] + ['ability'])
        for i in (44, 45, 46):
            validate(question(i), [short, long])
            for calls in ([long], [short, dict(long, x=['educ','ability'])]):
                with self.assertRaises(ValueError):
                    validate(question(i), calls)
        validate(question(47), [dict(long, peak='exper')])
        for call in (long, dict(long, peak='exper', se=['HC1'])):
            with self.assertRaises(ValueError):
                validate(question(47), [call])

    def test_same_regression_and_bp(self):
        base = dict(op='ols', y='y', x=['x','w'])
        validate(question(49), [base, dict(base, se=['HC1'])])
        with self.assertRaises(ValueError):
            validate(question(49), [base, dict(base, x=['x'], se=['HC1'])])
        with self.assertRaises(ValueError):
            validate(question(50), [base])
        validate(question(50), [dict(base, bp=True)])

    @patch('agent.ask')
    def test_retry_uses_corrected_plan(self, ask):
        call = dict(file='d2_hetero.csv', op='ols', y='y', x=['x','w'])
        ask.side_effect = [(agent.dump({'calls':[call]}), 10),
                           (agent.dump({'calls':[dict(call, bp=True)]}), 10), ('ok', 10)]
        result = agent.run(question(50), live=True)
        self.assertEqual((result['status'], result['retries'], result['tokens']), ('完成', 1, 30))
        self.assertEqual(len(result['steps']), 1)
        self.assertIn('Breusch', result['errors'][0]['error'])


if __name__ == '__main__':
    unittest.main()
