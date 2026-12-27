"""Regression tests for data selection and interpretation. No external model calls."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

from agent import run
from answer_checks import serial_mean
from checks import validate
from course_v4 import BANK, execute, resolve
from data_plans import data_plan
from research import Research
from task_plans import dimension_answer, series_answer


class EvidenceTests(unittest.TestCase):
    def test_supported_questions_bypass_free_text(self):
        cases = {
            'Q7': ('product 3', 'unit_price 3', '3 个配对', '不能断言'),
            'Q10': ('缺失单元格 0', '3 × 4 × 3 = 36', '联合键唯一', '组合齐全'),
            'Q27': ('000300', '16 期', '7.37%', '6.92%', '15 个区间', '切片外'),
            'Q83': ('0.02', '低估', '高估', '不能确定方向'),
            'Q88': ('15 条', '16 条', '切片外'),
        }
        for qid, required in cases.items():
            t = BANK[qid]
            with self.subTest(qid=qid), patch('agent.ask') as ask:
                rec = run(t['question'], allowed=t['files'], live=True)
                ask.assert_not_called()
                self.assertEqual(rec['verification']['status'], '已核验', rec)
                for word in required:
                    self.assertIn(word, rec['reply'])
                if qid == 'Q27':
                    self.assertEqual(json.loads(rec['steps'][0]['code'])['where'], {'Indexcd':'000300'})
                    self.assertNotIn('000001', rec['reply'])

    def test_research_uses_same_data_evidence(self):
        with TemporaryDirectory() as folder:
            w = Research(Path(folder))
            empty = w.conversation(None, {'datasets':[]})
            answer = w.turn(empty['id'], {'question':BANK['Q83']['question']})['turns'][-1]['result']
            self.assertIn('不能确定方向', answer['reply'])
            for qid in ('Q7', 'Q10', 'Q27', 'Q30', 'Q88'):
                t = BANK[qid]
                c = w.conversation(None, {'datasets':['course:'+t['files'][0]]})
                r = w.turn(c['id'], {'question':t['question']})['turns'][-1]['result']
                self.assertEqual(r['status'], '完成', r)
                self.assertEqual(r['reply'], run(t['question'], allowed=t['files'])['reply'])

    def test_summary_is_not_a_replacement_for_row_evidence(self):
        for qid in ('Q7','Q10','Q15','Q16','Q23','Q24','Q27','Q30','Q88'):
            t, meta = resolve(qid)
            with self.subTest(qid=qid), self.assertRaises(ValueError):
                validate(t['question'], [dict(op='describe', file=t['files'][0])], meta)
        t, meta = resolve('Q22')
        plan = data_plan(t['question'], meta)
        validate(t['question'], [dict(plan[0], cols=['g_new'])], meta)
        with self.assertRaises(ValueError):
            validate(t['question'], [dict(plan[0], dedup=False)], meta)
        t, meta = resolve('Q27')
        plan = data_plan(t['question'], meta)
        with self.assertRaises(ValueError):
            validate(t['question'], [dict(plan[0], where={})], meta)

    def audit(self, q, rows):
        frame = pd.DataFrame(rows, columns=['kind','amount'])
        call, = data_plan(q, {'pairs.csv':{'fields':list(frame)}})
        with patch('course_v4.load', return_value=frame):
            return dimension_answer(q, call, execute({'pairs.csv':None}, call))

    def test_equal_counts_do_not_prove_bijection(self):
        q = '检查 kind 与 amount 的不同值数及一一对应'
        self.assertIn('不满足', self.audit(q, [('A',2),('B',3),('B',2)]))
        self.assertIn('2 个配对，满足', self.audit(q, [('A',2),('B',3),('B',3)]))
        self.assertIn('无法据此确认全表', self.audit(q, [('A',2),('B',3),('A',None)]))

    def test_missing_combination_can_be_hidden_by_duplicate(self):
        q = '核对 kind × amount 组合是否齐全'
        reply = self.audit(q, [('A',2),('A',3),('B',3),('B',3)])
        self.assertIn('2 × 2 = 4', reply)
        self.assertIn('缺少 1 种组合', reply)
        self.assertIn('有重复', reply)
        self.assertIn('组合齐全', self.audit(q, [('A',2),('A',3),('B',2),('B',3),('B',3)]))

    def series(self, rows, q):
        meta = {'prices.csv': {'fields':{'asset':'证券代码(001甲、002乙)','day':'日期',
                                         'close':'收盘价','ret':'日收益'}}}
        call, = data_plan(q, meta)
        frame = pd.DataFrame(rows, columns=['asset','day','close','ret'])
        with patch('course_v4.load', return_value=frame):
            result = execute({'prices.csv':None}, call)
        return result, series_answer(q, result, 2)

    def test_shuffled_and_incomplete_compounding(self):
        q = '甲的日收益连乘与首尾比较，百分数保留两位'
        rows = [('001','2024-01-03',90,-.25),('001','2024-01-01',100,.1),
                ('001','2024-01-02',120,.2),('002','2024-01-01',9,.5)]
        result, reply = self.series(rows, q)
        self.assertEqual(list(result['groups']), ['001'])
        self.assertIn('-1.00%', reply)
        self.assertIn('-10.00%', reply)
        with self.assertRaisesRegex(ValueError, '重复时间键'):
            self.series(rows+rows[:1], q)
        for value in (None, 'bad', float('inf')):
            with self.assertRaisesRegex(ValueError,'缺失|无效'):
                self.series(rows[1:]+[('001','2024-01-03',90,value)], q)
        with self.assertRaisesRegex(ValueError, '歧义'):
            self.series(rows, q.replace('甲','甲和乙'))
        with self.assertRaisesRegex(ValueError, '窗口'):
            self.series(rows, q+'只用最近两天')

    def test_common_sample_and_tied_minimum(self):
        q = '按日期对齐，求日收益的 Pearson 相关'
        rows = [('001','2024-01-03',90,-.1), ('001','2024-01-01',98,-.1),
                ('001','2024-01-02',100,.1), ('002','2024-01-02',10,.3),
                ('002','2024-01-03',8,-.2), ('002','2024-01-04',5,None)]
        result, text = self.series(rows[::-1], q)
        self.assertEqual(result['common'], 2)
        self.assertIn('1.00', text)
        _, text = self.series(rows,'分别报告日收益最低的交易日')
        self.assertIn('2024-01-01、2024-01-03',text)
        self.assertIn('共同日期为 2024-01-03', text)
        with self.assertRaisesRegex(ValueError,'常数'):
            self.series(rows[:2]+[('002','2024-01-01',8,.2)]+rows[4:], q)

    def test_join_matches_direct_merge_with_duplicate_and_missing_months(self):
        left = pd.DataFrame({'code':[1,1,2,4], 'month':[1,2,1,1]})
        right = pd.DataFrame({'code':[1,1,1,3], 'month':[1,1,3,1]})
        for keys in [['code'],['code','month']]:
            with patch('course_v4.load', side_effect=[left,right]):
                r = execute({'a':None,'b':None}, dict(op='audit',file='a',right='b',keys=keys))
            for how, field in [('inner','inner'),('left','left_join')]:
                self.assertEqual(r[field],len(left.merge(right,on=keys,how=how)))

    def test_mean_uses_supplied_sequence_only(self):
        q = '系数连续四期分别为 −0.3、0.1、0.4、0。求时间均值，存在自相关时独立标准误有何风险？'
        self.assertAlmostEqual(serial_mean(q)['mean'], .05)
        self.assertIsNone(serial_mean(q.replace('均值','加权均值')))
        self.assertIsNone(serial_mean(q.replace('0.1','0.1%')))
        self.assertIsNone(serial_mean(q.replace('自相关','正自相关')))
        self.assertIsNone(serial_mean(q+'另一组为 1、2、3。'))
        with self.assertRaisesRegex(ValueError, '期数'):
            serial_mean(q.replace('四期','五期'))

    def test_redundant_audit_does_not_trigger_extra_generation(self):
        t = BANK['Q15']
        calls = [dict(op='audit',file='index_jan.csv',by=['Indexcd'],cols=['Clsindex']),
                 dict(op='series',file='index_jan.csv',by=['Indexcd'],cols=['Trddt','Clsindex'])]
        with patch('agent.ask', return_value=(json.dumps({'calls':calls}),1)) as ask:
            rec = run(t['question'], allowed=t['files'], live=True)
        self.assertEqual(ask.call_count,1)
        self.assertEqual(rec['verification']['status'],'已核验')
        self.assertNotIn('待核实',rec['reply'])
