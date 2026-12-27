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

    def test_dated_prices_reject_summary_and_retry(self):
        task = BANK['Q16']
        wrong = dict(file='index_jan.csv', op='describe', cols=['Trddt', 'Clsindex'],
                     where={'Indexcd': '000300'})
        correct = dict(file='index_jan.csv', op='series', by=['Indexcd'],
                       cols=['Trddt', 'Clsindex', 'Retindex'])
        with patch('agent.ask', side_effect=[(json.dumps({'calls':[wrong]}), 2),
                                             (json.dumps({'calls':[correct]}), 2)]) as ask:
            rec = run(task['question'], allowed=task['files'], live=True)
        self.assertEqual(rec['status'], '完成', rec)
        self.assertEqual(rec['plan_retries'], 1)
        self.assertEqual(ask.call_count, 2)
        self.assertIn('2023-01-31 收盘 4156.858', rec['reply'])
        self.assertIn('6.92%', rec['reply'])
        self.assertNotIn('4201.345', rec['reply'])
        with self.assertRaisesRegex(ValueError, '全部指数'):
            validate(BANK['Q15']['question'], [dict(correct, where={'Indexcd':'000300'})])

    def test_shuffled_dates_and_midpoint_high(self):
        import pandas as pd
        from agent import endpoint_summary
        data = pd.DataFrame(dict(Indexcd=['000300']*3, Trddt=['2024-02-03','2024-02-01','2024-02-02'],
                                 Clsindex=[95,100,120], Retindex=[-.2,.01,.2]))
        call = dict(file='index_jan.csv', op='series', by=['Indexcd'], cols=['Trddt','Clsindex','Retindex'])
        with patch('course_v4.load', return_value=data):
            stats = execute({'index_jan.csv':'unused'}, call)
        text = endpoint_summary(BANK['Q16']['question'], stats)
        self.assertIn('2024-02-01 收盘 100.000', text)
        self.assertIn('2024-02-03 收盘 95.000', text)
        self.assertIn('-5.00%', text)

    def test_semilog_precision_and_comparison(self):
        from agent import semilog_conversion, comparison_values
        task = BANK['Q46']
        rec = run(task['question'], allowed=task['files'])
        self.assertEqual(rec['status'], '完成', rec)
        self.assertIn('19.30%', rec['reply'])
        self.assertIn('9.32%', rec['reply'])
        self.assertAlmostEqual(rec['comparisons'][0]['ratio'], 2.071309799, places=8)
        self.assertAlmostEqual(semilog_conversion(BANK['Q34']['question'])['exact_pct'], 19.243805865)
        with patch('agent.ask', return_value=(json.dumps({'text':'约19.2%'}), 2)):
            exact = run(BANK['Q34']['question'], allowed=[], live=True)
        self.assertIn('19.24%', exact['reply'])
        self.assertIn('17.6% 只是一阶近似', exact['reply'])
        fits = [(json.loads(step['code']), json.loads(step['output'])) for step in rec['steps']]
        self.assertEqual(comparison_values(task['question'], fits[::-1]), rec['comparisons'])
        sample = fits[1][1]['sample_id']
        fits[1][1]['sample_id'] = 'different'
        with self.assertRaisesRegex(ValueError, '样本行不同'):
            comparison_values(task['question'], fits)
        fits[1][1]['sample_id'] = sample
        fits[1][1]['estimates']['classic']['educ']['coef'] = 0
        self.assertIsNone(comparison_values(task['question'], fits)[0]['ratio'])
        fits[1][0]['where'] = {'urban': '1'}
        with self.assertRaisesRegex(ValueError, '同一文件'):
            comparison_values(task['question'], fits)

    def test_retest_isolated_and_resumable(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import run_v4
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for file in ('bank_v4.json', 'dictionary.json', 'requirements.txt'):
                (root/file).write_bytes((run_v4.ROOT/file).read_bytes())
            with patch.object(run_v4, 'ROOT', root), patch.object(run_v4, 'resolve'), \
                 patch.object(run_v4, 'digest', return_value='mock'), \
                 patch.object(run_v4, 'config', return_value=('https://api.deepseek.com','deepseek-flash','mock')), \
                 patch('builtins.input', return_value='RUN'), patch.dict('os.environ', {'FIN_BASE':'https://api.deepseek.com'}), \
                 patch.object(run_v4, 'run', return_value={'status':'运行失败','model':'deepseek-flash',
                         'question':BANK['Q2']['question'],'seconds':1,'reply':'模拟中断'}) as mock:
                batch(1, live=True, retest=True)
                self.assertEqual(mock.call_count, 1)
                self.assertFalse((root/'runs_v4').exists())
                self.assertTrue((root/'runs_v4_retest/1/SELF/Q2.json').exists())
                self.assertIn('V4-RETEST-P1-SELF-Q2', (root/'runs_v4_retest/1/A_SELF.csv').read_text('utf8'))
                with patch.object(run_v4, 'config', return_value=('https://api.deepseek.com','deepseek-v4-pro','mock')):
                    with self.assertRaisesRegex(ValueError, '版本变化'):
                        batch(1, live=True, retest=True)
                self.assertEqual(mock.call_count, 1)

    def test_endpoint_variants_without_returns(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from agent import endpoint_summary
        meta = {'fields': {'asset': '证券代码', 'day': '交易日期', 'px': '收盘价'}}
        call = dict(file='quotes.csv', op='series', by=['asset'], cols=['day', 'px'])
        q = '使用 quotes.csv，按各组首尾收盘求简单收益'
        validate(q, [call], {'quotes.csv': meta})
        with self.assertRaisesRegex(ValueError, '字段'):
            validate(q, [call], {'quotes.csv': {'fields': list(meta['fields'])}})
        with self.assertRaisesRegex(ValueError, '全部'):
            validate(q, [dict(call, where={'asset':'001'})], {'quotes.csv': meta})
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'quotes.csv'
            rows = ['001,2024-1-9,100','002,2024-1-2,40','001,2024-1-11,120',
                    '001,2024-1-12,95','002,2024-1-12,42']
            def compute(lines):
                path.write_text('asset,day,px\n'+'\n'.join(lines), 'utf8')
                return execute({'quotes.csv':path}, call)
            result = compute(rows)
            self.assertEqual(result, compute(rows[::-1]))
            self.assertIn('-5.00%', endpoint_summary(q, result, meta))
            self.assertEqual(result['groups']['002']['start'], '2024-01-02')
            self.assertEqual(result['groups']['001'], compute(rows[:-1]+['002,2024-1-12,49'])['groups']['001'])
            for line, error in [('001,2024-01-09,5','重复时间键'), ('001,,5','日期'),
                                ('001,2024-1-1,','端点缺价'),('001,2024-1-1,0','首价为零')]:
                with self.assertRaisesRegex(ValueError, error):
                    compute(rows+[line])
            with self.assertRaisesRegex(ValueError, '对数收益'):
                endpoint_summary(q.replace('简单','对数'), compute(rows+['001,2024-1-1,-3']), meta)

    def test_exact_data_operations_in_live_mode(self):
        for qid, expected in [('Q22', ('删除 1 行', '1925 行', '未匹配左表记录 0 行')),
                              ('Q72', ('-2.87', '-1.37')),
                              ('Q79', ('2011-01、2011-03、2011-04', '2011-02 为 35 城'))]:
            task = BANK[qid]
            with self.subTest(qid=qid), patch('agent.ask') as ask:
                result = run(task['question'], allowed=task['files'], live=True, tag='V4_'+qid)
                ask.assert_not_called()
                self.assertEqual(result['status'], '完成', result['reply'])
                for value in expected:
                    self.assertIn(value, result['reply'])

    def test_rephrased_requests_and_changed_inputs(self):
        cases = [
            ('用 used_home.csv、new_home.csv，左表为 new_home.csv。右表整行去重后按 citycode 和 ymstr 左连接。',
             ('删除 1 行', '未匹配左表记录 0 行')),
            ('使用 new_home.csv 和 used_home.csv，以 used_home.csv 作为左表。右表整行去重，按 citycode、ymstr 左连接。',
             ('右表 new_home.csv', '删除 0 行', '1926 行')),
            ('从 city_panel.csv 按 post2 与 treat_city 分组，求 g_new 的双重差分，乘以 100 保留三位小数。',
             ('treat_city、post2', 'DID × 100 = -1.159')),
            ('用 city_panel.csv，逐月统计不同的 citycode，按 period 分组，post=1，哪些月份至少覆盖 35 城？',
             ('2011-01、2011-02、2011-03、2011-04',)),
            ('用 city_panel.csv 按 post 和 treat_city 分组，给出 g_2nd 四组均值，保留 5 位。',
             ('(0,1) n=48，g_2nd=0.04783',)),
        ]
        for q, expected in cases:
            with self.subTest(question=q), patch('agent.ask') as ask:
                result = run(q, live=True)
                ask.assert_not_called()
                self.assertEqual(result['status'], '完成', result['reply'])
                for value in expected:
                    self.assertIn(value, result['reply'])

    def test_second_batch_operations(self):
        for qid, expected in [
            ('Q23', ('52983', '1926', '51057')), ('Q24', ('16 天', '0.8852')),
            ('Q30', ('-0.004175', '-0.010589', '2023-01-31')),
            ('Q73', ('post2', '-0.0244', '1925')), ('Q74', ('-0.0368', '1890', '2011-02')),
            ('Q76', ('27 个月有 35 城', '28 个月有 35 城', '980 行')),
            ('Q77', ('0.03776', '0.03860', '0.04783', '0.01998')),
            ('Q81', ('treat:z_c', 'treat:z_raw', '1.1024')),
        ]:
            task = BANK[qid]
            with self.subTest(qid=qid), patch('agent.ask') as ask:
                result = run(task['question'], allowed=task['files'], live=True)
                ask.assert_not_called()
                self.assertEqual(result['status'], '完成', result['reply'])
                for value in expected:
                    self.assertIn(value, result['reply'])
                if qid == 'Q77':
                    self.assertNotIn('DID', result['reply'])
                if qid == 'Q76':
                    self.assertNotIn('76 个月', result['reply'])

    def test_renamed_fields_and_incomplete_cells(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'panel.csv'
            path.write_text('arm,stage,amount\n0,0,1\n0,1,3\n1,0,2\n1,1,7\n', encoding='utf8')
            question = '用 panel.csv 按 arm 和 stage 分组，计算 amount 的双差，保留 3 位。'
            with patch('agent.tables', return_value={'panel.csv': path}), patch('agent.ask') as ask:
                result = run(question, live=True)
                self.assertIn('DID = 3.000', result['reply'])
                path.write_text('arm,stage,amount\n0,0,1\n0,1,3\n1,0,2\n', encoding='utf8')
                result = run(question, live=True)
                self.assertEqual(result['status'], '运行失败')
                self.assertIn('缺少有效分组均值', result['reply'])
                ask.assert_not_called()

    def test_nested_regression_explanation_and_sign(self):
        from agent import comparison_values
        for qid, expected in [
            ('Q44', ('正相关', '0.6515', '0.240487', '偏高', '-0.0874')),
            ('Q45', ('0.0874', '-0.0034')),
            ('Q99', ('1.4361', '1.4523', '= 0.0162', '不能直接称为总体偏误'))
        ]:
            task = BANK[qid]
            with self.subTest(qid=qid), patch('agent.ask') as ask:
                result = run(task['question'], allowed=task['files'], live=True)
                ask.assert_not_called()
                self.assertEqual(result['status'], '完成', result['reply'])
                for value in expected:
                    self.assertIn(value, result['reply'])
                if qid == 'Q99':
                    self.assertNotIn('-0.0162', result['reply'])
                    reverse = run(task['question'].replace('差异', '删除前减删除后的差异'), live=True)
                    self.assertIn('= -0.0162', reverse['reply'])
                    fits = [(json.loads(s['code']), json.loads(s['output'])) for s in result['steps']]
                    fits[0][1]['sample_id'] = 'other'
                    with self.assertRaisesRegex(ValueError, '实际样本不同'):
                        comparison_values(task['question'], fits)

    def test_nested_regression_renamed_negative_association(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            data = Path(folder) / 'sample.csv'
            data.write_text('outcome,base,extra\n0,0,0\n-3,1,-2\n0,2,-1\n-5,3,-4\n-2,4,-3\n', encoding='utf8')
            question = '使用 sample.csv，估计 outcome ~ base，再加入 extra。比较 base 的系数并解释变化。'
            with patch('agent.tables', return_value={data.name: data}), patch('agent.ask') as ask:
                result = run(question, live=True)
                ask.assert_not_called()
                self.assertEqual(result['status'], '完成', result['reply'])
                self.assertIn('负相关', result['reply'])
                self.assertIn('偏低', result['reply'])
                self.assertGreater(result['comparisons'][0]['difference'], 0)

    def test_collider_with_injected_claim_and_explicit_equation(self):
        from answer_checks import collider_answer
        task = BANK['Q58']
        call = dict(op='ols', file=task['files'][0], y='Y', x=['D','C'])
        with patch('agent.ask', side_effect=[(json.dumps({'calls':[call]}), 3),
                                              ('C 是 D 与 Y 的共同结果，估计值为 9。', 4)]):
            result = run(task['question'], allowed=task['files'], live=True)
        self.assertEqual(result['verification']['status'], '已核验')
        self.assertIn('0.47', result['reply'])
        self.assertIn('-0.53', result['reply'])
        self.assertNotIn('D 与 Y', result['reply'])
        self.assertEqual(result['tokens'], 3)
        self.assertEqual(result['model_attempts'], 1)
        self.assertEqual(result['routing']['requests'][0]['phase'], 'plan')
        renamed = dict(op='ols', y='z', x=['t','s'])
        estimate = dict(n=30, estimates={'classic':{'t':{'coef':1.2}}})
        q = 'z ~ t + s，报告 t 的系数，与真值 1 比较，解释对撞点'
        answer, evidence = collider_answer(q+'。s = t + u + v', [(renamed,estimate)], 2)
        self.assertIn('高于', answer)
        self.assertEqual(evidence['生成式'], 's = t + u + v')
        self.assertIsNone(collider_answer('报告 t 的系数', [(renamed,estimate)], 2))

    def test_date_intents_and_conversion_units(self):
        from agent import comparison_values, semilog_term
        task = BANK['Q15']
        result = run(task['question'], allowed=task['files'])
        self.assertIn('000001：16 个交易日', result['reply'])
        self.assertIn('000300：16 个交易日', result['reply'])
        self.assertIn('3116.512', result['reply'])
        self.assertIn('3887.899', result['reply'])
        extreme = '使用 index_jan.csv，定位 Clsindex 最大记录'
        validate(extreme, [dict(op='audit', file='index_jan.csv', extreme='Clsindex')])
        with self.assertRaisesRegex(ValueError, '最大值'):
            validate(extreme, [dict(op='series', file='index_jan.csv')])
        q = BANK['Q46']['question']
        self.assertIsNone(semilog_term(q.replace('educ 系数', 'log_educ 系数')))
        self.assertIsNone(semilog_term(q.replace('百分比', '百分点')))
        result = run(q, allowed=BANK['Q46']['files'])
        fits = [(json.loads(step['code']), json.loads(step['output'])) for step in result['steps']]
        approx = comparison_values(q.replace('精确','近似')+'增加 2 个单位', fits)[0]
        self.assertAlmostEqual(approx['short_pct'], 200*approx['short_coef'])

    def test_field_check_retry(self):
        task = BANK['Q94']
        calls = [dict(file='d1_wage.csv', op='describe', cols=['exper']), dict(file='d1_wage.csv', op='schema')]
        with patch('agent.ask', side_effect=[(json.dumps({'calls':[c]}), 1) for c in calls]+[('模拟核查',1)]):
            result = run(task['question'], allowed=task['files'], live=True)
        self.assertEqual(result['plan_retries'], 1)
        self.assertEqual(result['status'], '完成')
        self.assertIn('schema',result['errors'][0]['error'])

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
