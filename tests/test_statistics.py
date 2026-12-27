import math
import unittest
from unittest.mock import patch

import pandas as pd

from agent import run, exact_answer
from course_v4 import execute, BANK
from data_plans import data_plan


class StatisticsTests(unittest.TestCase):
    def calculate(self, q, df, meta=None):
        calls = data_plan(q, {'sample.csv': {'fields': meta or list(df)}})
        with patch('course_v4.load', return_value=df):
            fit = [(call, execute({'sample.csv':None},call)) for call in calls]
        return exact_answer(q, fit, [])[0]

    def test_original_inputs(self):
        cases = {'Q1':['联合唯一','36'], 'Q53':['1200','平衡面板'], 'Q78':['2005-12','31/2387','1.30%'],
                 'Q28':['0.74%','11.70%'], 'Q89':['0.004478','0.001842'], 'Q93':['11.79','10.20','Jensen']}
        for qid, values in cases.items():
            t = BANK[qid]
            with self.subTest(qid=qid), patch('agent.ask') as ask:
                r = run(t['question'], allowed=t['files'], live=True)
                ask.assert_not_called()
                self.assertEqual(r['status'],'完成',r['reply'])
                for value in values:
                    self.assertIn(value,r['reply'])

    def test_same_period_counts_with_different_calendar(self):
        df = pd.DataFrame({'org':[1,1,2,2], 'period':[1,2,2,3]})
        q = '检查 period、org 组合是否唯一，判断是否平衡'
        self.assertIn('非平衡', self.calculate(q,df))
        self.assertIn('重复键', self.calculate(q,pd.concat([df,df.head(1)])))
        self.assertIn('缺失', self.calculate(q,df.where(df != 3)))

    def test_missing_ratio_uses_full_denominator(self):
        df = pd.DataFrame({'date':['Jan','Jan','Feb','Mar'],'out':[1,None,None,2]})
        text = self.calculate('按 date 定位 out 缺失，报告占全表比例，能否填零？', df)
        for part in ('Jan','Feb','2/4','50.00%','未知'):
            self.assertIn(part,text)

    def test_rounded_levels_and_false_mapping(self):
        q = '比较 amount 算术均值与 exp(mean(ln_value))'
        df = pd.DataFrame({'amount':[1.23,2.34], 'ln_value':[math.log(1.231),math.log(2.341)]})
        self.assertIn('Jensen',self.calculate(q,df))
        df.at[1,'ln_value'] = math.log(4)
        with self.assertRaisesRegex(ValueError,'未能对应'):
            self.calculate(q,df)

    def test_sales_ratios_use_different_denominators(self):
        meta = {'item':'品种','amount':'成交金额','qty':'成交数量'}
        df = pd.DataFrame({'item':['K款','L款','K款'],'amount':[2.,4.,7.],'qty':[1,2,2]})
        q = 'K款的 amount 合计和占总收入的比例，保留 1 位，百分数保留 2 位。'
        self.assertIn('69.23%', self.calculate(q,df,meta))
        self.assertIn('2.60', self.calculate('总金额除以总件数，保留 2 位',df,meta))
        df.at[1,'qty'] = 0
        with self.assertRaisesRegex(ValueError,'数量必须为正'):
            self.calculate('总收入除以总销量',df,meta)

    def test_risk_wording_is_distinct_from_request_to_calculate(self):
        from answer_checks import serial_mean
        q = '系数两期为 0.3、0.7。求均值，若自相关，按独立假设计算标准误有何风险？'
        self.assertEqual(serial_mean(q)['mean'], .5)
        self.assertIsNone(serial_mean(q.replace('有何风险？','的数值。')))
        self.assertIsNone(serial_mean(q+'另请计算标准误。'))

    def test_mixed_se_requests_are_not_silently_dropped(self):
        from answer_checks import serial_mean
        q = '斜率两期为 0.3、0.7。求时间均值，若有自相关，按独立期计算标准误会带来哪些风险？'
        self.assertEqual(serial_mean(q)['mean'], .5)
        for request in ('均值和标准误', '均值、标准误', '均值并给出均值标准误'):
            self.assertIsNone(serial_mean(q.replace('时间均值', request)))
        self.assertIsNone(serial_mean(q.replace('自相关','负序列相关')))
        self.assertIsNone(serial_mean(q.replace('会带来哪些风险？','是多少？')))

    def test_alternate_annualization_and_code(self):
        meta = {'symbol':'证券代码(010甲、030乙)','day':'日期','px':'收盘价','ret':'日收益'}
        df = pd.DataFrame({'symbol':['010','030','030'],'day':['2024-02-01','2024-02-02','2024-02-01'],
                           'px':[7,8,9],'ret':[.09,-.01,.01]})
        text = self.calculate('乙的日收益样本标准差，按 200 个交易日年化，用百分数保留两位', df, meta)
        self.assertIn('20.00%',text)
        self.assertIn('030',text)
        self.assertNotIn('010',text)
