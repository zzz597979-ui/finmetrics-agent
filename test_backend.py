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

    def test_derived_values(self):
        diff, = agent.run(question(45))['comparisons']
        self.assertEqual(diff['term'], 'educ')
        self.assertAlmostEqual(diff['short_minus_long'], 0.087370047146)
        pct, = agent.run(question(49))['comparisons']
        self.assertEqual(pct['term'], 'x')
        self.assertAlmostEqual(pct['reference_minus_classic_pct'], 31.4781005845)

    def test_separate_calls(self):
        spec = dict(file='demo.csv', op='ols', y='income', x=['age'])
        a = (spec, {'estimates': {'classic': {'age': {'se': 3}}}})
        b = (spec, {'estimates': {'HC2': {'age': {'se': 4}}}})
        q = '常规标准误相对 HC2 低估多少？'
        pct, = agent.comparison_values(q, [b, a])
        self.assertEqual(pct['reference_minus_classic_pct'], 25)
        self.assertFalse(agent.comparison_values(q, [a, (dict(spec, y='price'), b[1])]))
        self.assertFalse(agent.comparison_values(q, [a, (dict(spec, where={'age': 20}), b[1])]))

    def test_effective_method_preserves_raw_input(self):
        call = dict(op='ols', se=['classic'], cluster='unit')
        payload = agent.answer_payload('聚类', [(call, {'estimates': {'cluster': {}}})], [])
        self.assertNotIn('classic', payload)
        self.assertIn('"se_methods":["cluster"]', payload)
        self.assertEqual(call['se'], ['classic'])

    def test_interval_and_bp_details(self):
        import json
        def result(i):
            record = agent.run(question(i))
            self.assertEqual(record['status'], '完成')
            return json.loads(record['steps'][0]['output'])
        peak = result(47)
        details = peak['peak_details']
        self.assertEqual(details['se_method'], 'classic')
        self.assertAlmostEqual(details['delta_se'], 0.68760519856, places=8)
        center, low, high = peak['peak']
        self.assertAlmostEqual(high - center, details['critical'] * details['delta_se'])
        self.assertAlmostEqual(center - low, details['margin'])
        bp = result(50)
        self.assertEqual(bp['BP']['df'], 2)
        self.assertAlmostEqual(bp['BP']['LM'], bp['BP']['aux_R2'] * bp['n'])
        self.assertAlmostEqual(bp['BP']['LM'], 110.709446047, places=7)

    def test_two_models_and_peak(self):
        short = dict(op='ols', y='log_wage', x=['educ','exper','exper:exper','female','urban'])
        long = dict(short, x=short['x'] + ['ability'])
        for i in (44, 45, 46):
            validate(question(i), [short, long])
            for calls in ([long], [short, dict(long, x=['educ','ability'])],
                          [short, dict(long, exclude={'female':1})]):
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
            validate(question(49), [base, dict(base, se=['HC1'], where={'w':1})])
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
