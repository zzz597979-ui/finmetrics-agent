"""Local regression checks. Never make a paid request."""
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import pandas as pd

from agent import run
from course_v4 import BANK, execute
from data_plans import data_plan
from explanation_checks import explanation_check, evidence_conflicts
from research import Research
from task_plans import series_answer


class ReliabilityTests(unittest.TestCase):
    def test_covered_cases(self):
        for n, expected in [(4,['2441','148.95']), (6,['139633','38.40%']),
                            (80,['608','592','与 female 的交互项']),
                            (86,['1.3506','0.9147','时变混杂'])]:
            t = BANK[f'Q{n}']
            with self.subTest(n=n), patch('agent.ask') as ask:
                r = run(t['question'], allowed=t['files'], live=True)
                ask.assert_not_called()
                for word in expected:
                    self.assertIn(word, r['reply'])

    def test_edit_history(self):
        draft = '两表合并后均值必然上升。'
        with patch('agent.ask', return_value=(json.dumps({'text':draft}), 12)):
            r = run('多对多合并会有什么风险？', allowed=[], live=True)
        self.assertEqual(r['explanation_review']['draft'], draft)
        self.assertEqual(r['verification']['status'], '待核验')
        self.assertIn('重复权重', r['reply'])

    def test_conditional_claims(self):
        for q, claim in [
            ('多对多合并的风险', '若高值被重复，均值上升。'),
            ('自相关对标准误的影响', '当协方差和为正时会低估标准误。'),
            ('正自相关对标准误的影响', '会低估标准误。'),
            ('DID 的假设', '不能说处理前一期可以检验平行趋势。'),
        ]:
            self.assertEqual(explanation_check(q, claim), (claim, []))
        for q, claim in [('DID 的假设','处理时点前至少有一期数据可检验前趋势。'),
                         ('自相关与标准误','直接计算会低估标准误。'),
                         ('Cov(X,ε) 对斜率的影响','若 E(ε)=0 则截距也偏离。')]:
            self.assertTrue(explanation_check(q, claim)[1])

    def test_duplicate_join(self):
        left = pd.DataFrame({'k':[1,1,2,3]})
        right = pd.DataFrame({'k':[1,1,1,2]})
        spec = dict(op='audit',file='x',right='y',keys=['k'])
        with patch('course_v4.load', side_effect=[left, right]):
            result = execute({'x':None,'y':None}, spec)
        self.assertEqual(result['inner'],len(left.merge(right)))
        self.assertEqual(result['multiplicity'],dict(matched_keys=2,many_to_many=1,max_pairs=6))
        right.loc[0,'k'] = None
        with patch('course_v4.load', side_effect=[left, right]), self.assertRaisesRegex(ValueError,'缺失'):
            execute({'x':None,'y':None}, spec)

    def test_monthly(self):
        catalog = {'x.csv':{'fields':dict(id='证券代码',d='交易日期',v='收盘净值',r='月收益')}}
        q = '月收益 r 的样本标准差及按每年12个月年化的波动率'
        call, = data_plan(q, catalog)
        frame = pd.DataFrame(dict(id=['001']*3,d=['2021-01-31','2021-02-28','2021-03-31'],
                                  v=[90,90,99], r=[-.1,0,.1]))
        with patch('course_v4.load',return_value=frame):
            answer = series_answer(q, execute({'x.csv':None},call), 4)
        self.assertIn('√12 = 0.3464',answer)
        for text in [q.replace('月收益','日收益'), '只用最近2个月的'+q]:
            with self.assertRaises(ValueError):
                data_plan(text,catalog)

    def local(self, q, frame, fields, **kw):
        with patch('agent.select_tables', return_value={'x.csv':None}), \
             patch('agent.dictionary',return_value={'x.csv':{'fields':fields}}), \
             patch('course_v4.load', return_value=frame), patch('agent.ask') as ask:
            r = run(q, **kw)
            ask.assert_not_called()
            return r

    def test_complete_cases_reversed_order(self):
        frame = pd.DataFrame(dict(y=[2,3,5,6,9,10,90,15], a=range(8), b=[1,1,0,0,2,3,None,2]))
        q = '在共同完整的样本上分别估计 y ~ a + b 和 y ~ a，报告样本量和 a 斜率，保留4位。'
        r = self.local(q,frame,list(frame))
        self.assertIn('n=7', r['reply'])
        fits = [json.loads(s['output']) for s in r['steps']]
        self.assertEqual(fits[0]['sample_id'], fits[1]['sample_id'])
        x = frame.dropna()
        self.assertIn(f'{x.y.cov(x.a)/x.a.var():.4f}', r['reply'])
        self.assertNotEqual(fits[0]['estimates']['classic']['a']['coef'], fits[1]['estimates']['classic']['a']['coef'])

    def test_did_direction(self):
        frame = pd.DataFrame(dict(g=[0,0,1,1], t=[0,1,0,1], y=[3,5,6,5]))
        q = '按 g 和 t 算出 y 四格均值，按处理组(g=1)变化减对照组变化计算原始 DID，保留3位。说明趋势假设。'
        r = self.local(q,frame,dict(g='处理组',t='政策后',y='产量'))
        self.assertIn('DID = -3.000',r['reply'])
        self.assertIn('平行趋势',r['reply'])

    def test_uploaded_data_common_rows(self):
        frame = pd.DataFrame(dict(sales=[6,5,8,10,15,4,12,3,7,8], price=[1,4,3,2,6,1,9,4,5,2],
                                  staff=[0,1,3,2,6,7,2,3,6,8]))
        with TemporaryDirectory() as temp, patch('agent.ask') as ask:
            w = Research(Path(temp))
            for rows in [[2,4], [1,3], [7,9]]:
                subset = frame.copy()
                subset.loc[rows,'staff'] = None
                payload = base64.b64encode(subset.to_csv(index=False).encode()).decode()
                table = w.import_data(dict(name='stores.csv',content=payload))
                c = w.conversation(None,dict(datasets=[table['id']]))
                q = '共同完整样本上估计 sales ~ price 和 sales ~ price + staff，给出两式 price 斜率，保留4位。'
                r = w.turn(c['id'],dict(question=q))['turns'][-1]['result']
                self.assertEqual(r['status'],'完成',r)
                a,b = [json.loads(s['output']) for s in r['steps']]
                self.assertEqual(a['sample_id'],b['sample_id'])
                self.assertEqual(a['n'],8)
                x = subset.dropna()
                self.assertIn(f'{x.sales.cov(x.price)/x.price.var():.4f}',r['reply'])
                self.assertEqual(r['reply'].count('共同完整样本'),1)
            ask.assert_not_called()

    def test_directions_and_precision(self):
        q = '协方差之和为负，独立标准误会怎样？'
        self.assertTrue(evidence_conflicts(q,'偏小。计算可知独立标准误偏大。',[]))
        self.assertFalse(evidence_conflicts(q,'偏大。真实标准误偏小。',[]))
        fits = [({'op':'raw_did'},{'DID':-.51564})]
        self.assertTrue(evidence_conflicts('计算原始DID','原始 DID = 0.516。',fits))
        self.assertFalse(evidence_conflicts('计算原始DID','原始 DID = **−0.516**。',fits))
        self.assertFalse(evidence_conflicts('原始DID乘以100','原始 DID = −51.564。',fits))
        ols = [({'op':'ols','x':['x']},{'estimates':{'classic':{'x':{'coef':0.13452}}}})]
        self.assertTrue(evidence_conflicts('报告系数','x系数为 0.1345。x系数为 -0.13。',ols))
        self.assertFalse(evidence_conflicts('报告系数','x系数为 0.135。若x系数为 -3，则另当别论。',ols))

    def test_generated_conflict_keeps_original(self):
        draft='偏小。计算得独立标准误偏大。'
        with patch('agent.ask',return_value=(json.dumps({'text':draft}),9)):
            r=run('协方差之和为负，独立标准误会怎样？',allowed=[],live=True)
        self.assertEqual(r['verification']['status'],'待核验')
        self.assertEqual(r['reply'],draft)
        self.assertIn('方向判断相反',r['conflicts'][0])

    def test_audit_supports_signed_did_only_with_all_four_means(self):
        spec = dict(op='audit', by=['treated','post'], cols=['growth'])
        data = {'groups':{key:{'growth':{'mean':v}} for key,v in
                          [('(0, 0)',3),('(1, 1)',5),('(1, 0)',6),('(0, 1)',5)]}}
        q = '从四格均值按处理组(treated=1)前后变化减对照组变化计算原始 DID'
        self.assertTrue(evidence_conflicts(q,'原始 DID = 3。',[(spec,data)]))
        self.assertFalse(evidence_conflicts(q,'原始 DID = -3。',[(spec,data)]))
        del data['groups']['(1, 0)']
        self.assertFalse(evidence_conflicts(q,'原始 DID = 3。',[(spec,data)]))

    def test_inadequate_evidence(self):
        q = '报告共同交易日上的相关系数'
        fits = [({'op':'describe'},{})]
        self.assertTrue(evidence_conflicts(q,'相关系数为0.0000。',fits))
        self.assertFalse(evidence_conflicts(q,'缺少同日配对，无法计算相关系数。',fits))
        q = '使用相同样本估计两式'
        fits = [({'op':'ols'},{'n':10,'sample_id':v}) for v in ['a','b']]
        self.assertTrue(evidence_conflicts(q,'两个模型各有10行',fits))
        self.assertFalse(evidence_conflicts(q,'两个模型各有10行',fits[:1]*2))
