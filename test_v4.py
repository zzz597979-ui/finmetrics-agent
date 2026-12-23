import unittest
from unittest.mock import patch
import json
from course_v4 import BANK,resolve,execute,tables,load
from agent import run
from checks import validate
from run_v4 import batch


class CourseTests(unittest.TestCase):
    def test_manifest(self):
        for phase in (1,2):
            rows=[x for x in BANK.values() if x['phase']==phase]
            self.assertEqual(len(rows),50)
            self.assertEqual(sum(bool(t['files']) for t in rows),30)
            for owner,n in [('A',50),('B',50),('D',50)]:
                self.assertEqual(sum(owner in t['team'] for t in rows),n)
            batch(phase,'A')
            with self.assertRaises(ValueError):
                batch(phase,'C')
            for t in rows:
                self.assertEqual(set(resolve(t['qid'])[1]),set(t['files']))
                self.assertTrue(all(n in t['question'] for n in t['files']))

    def test_tools(self):
        paths=tables()
        cfg=dict(file='new_home.csv',right='used_home.csv',op='audit',keys=['citycode','ymstr'])
        self.assertEqual(execute(paths,cfg)['left_join'],1926)
        self.assertEqual(execute(paths,dict(cfg,dedup=True))['left_join'],1925)
        self.assertEqual(execute(paths,dict(cfg,keys=['citycode']))['inner'],52983)
        report=execute(paths,dict(file='index_jan.csv',op='series',cols=['Trddt','Clsindex','Retindex'],by=['Indexcd']))
        self.assertEqual(report['common'],16)
        self.assertAlmostEqual(report['groups']['000300']['annual'],0.11699327)
        date=execute(paths,dict(file='sales.csv',op='audit',by=['date'],cols=['revenue']))
        self.assertEqual(len(date['groups']),3)
        with self.assertRaises(KeyError):
            execute(tables(allowed=['new_home.csv']),cfg)

    def test_guard(self):
        for i,c in [(44,dict(op='ols',y='log_wage',x=['ability'])),(50,dict(op='ols',x=['x','w'],y='y')),
                    (72,dict(op='describe',cols=['post'])),(55,dict(op='ols',x=['treat','z_raw'],y='y'))]:
            with self.assertRaises(ValueError):
                validate(BANK['Q'+str(i)]['question'],[c])
        with patch('agent.ask') as ask:
            self.assertEqual(run('foo.csv',live=True)['status'],'运行失败')
            ask.assert_not_called()

    def test_live_mock(self):
        for i,calls in [(94,[dict(file='d1_wage.csv',op='schema')]),
                        (18,[dict(file='new_home.csv',right='used_home.csv',op='audit',keys=['citycode','ymstr'])]),
                        (16,[dict(file='index_jan.csv',op='series',cols=['Trddt','Clsindex','Retindex'],by=['Indexcd'])])]:
            t,meta=resolve('Q'+str(i))
            with patch('agent.ask',side_effect=[(json.dumps({'calls':calls}),2),('模拟完成',2)]) as llm:
                rec=run(t['question'],allowed=t['files'],live=True)
                self.assertEqual(rec['status'],'完成',rec)
                self.assertIn('fields',llm.call_args_list[0].args[0][1]['content'])

    def test_grouped_total_rejects_wrong_plan_and_recovers(self):
        task=BANK['Q2']
        wrong={'file':'sales.csv','op':'describe','cols':['date','revenue']}
        correct={'file':'sales.csv','op':'audit','by':['date'],'cols':['revenue']}
        with self.assertRaisesRegex(ValueError,'分组汇总'):
            validate(task['question'],[wrong])
        with patch('agent.ask',side_effect=[(json.dumps({'calls':[wrong]}),2),
                                           (json.dumps({'calls':[correct]}),2),('模拟汇总完成',2)]) as llm:
            result=run(task['question'],allowed=task['files'],live=True)
        self.assertEqual(result['status'],'完成',result)
        self.assertEqual(result['plan_retries'],1)
        self.assertEqual(llm.call_count,3)
        output=json.loads(result['steps'][0]['output'])
        expected=load(tables()['sales.csv']).groupby('date')['revenue'].sum()
        self.assertEqual(list(output['groups']),list(expected.index))
        for date,total in expected.items():self.assertAlmostEqual(output['groups'][date]['revenue']['total'],total)
        self.assertAlmostEqual(output['summary']['revenue']['total'],expected.sum())

    def test_mixed_columns_and_single_observation(self):
        from metrics import fit
        from agent import summarize,dump
        import pandas as pd
        result=fit(pd.DataFrame({'date':['2026-01-01'],'value':[3.5]}),{'op':'describe','cols':['date','value']})
        self.assertEqual(result['date']['unique'],1)
        self.assertIsNone(result['value']['std'])
        self.assertIn('不可计算',summarize({'op':'describe'},result))
        self.assertIn('不同类别数 1',summarize({'op':'describe'},result))
        self.assertIn('null',dump(result))


if __name__=='__main__':
    unittest.main()
