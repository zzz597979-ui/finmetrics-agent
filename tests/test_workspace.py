"""Isolated acceptance checks for the local workspaces. All answers are simulated."""
import csv
import base64
import io
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from pathlib import Path

from course_v4 import BANK
from records_v4 import OWNERS, FIELDS, record
from research import Research
from review_v4 import ReviewStore, inspect_returns, ITEMS


def handover(system, complete=True):
    files, rows = {}, []
    for t in BANK.values():
        if t['phase'] != 1:
            continue
        row = record(t, system)
        if not complete:
            row.update(answer_path='', run_id='')
        if complete:
            row.update(status='完成', model='模拟模型')
            answer = dict(qid=t['qid'], phase=1, question=t['question'], system=system,
                          owner=OWNERS[system], version='V4', model=row['model'], status='完成',
                          reply='模拟答卷，用于程序验证。')
            files[row['answer_path']] = json.dumps(answer, ensure_ascii=False) if system=='SELF' else '模拟答卷。'
        rows.append(row)
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    files[f'{OWNERS[system]}_{system}.csv'] = out.getvalue()
    return files


class ReviewTests(unittest.TestCase):
    def test_single_service_workspace_switch_and_archived_deletion(self):
        from app import Handler, ThreadingHTTPServer
        with tempfile.TemporaryDirectory() as tmp:
            server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
            server.research = Research(Path(tmp)/'research')
            server.review_research = Research(Path(tmp)/'review_research')
            server.review = ReviewStore(Path(tmp)/'review')
            server.default_workspace = 'research'
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                base = f'http://127.0.0.1:{server.server_port}/api/'
                def call(path, mode, body=None, method=None):
                    headers = {'X-FinMetrics-Workspace':mode}
                    if body is not None:headers['Content-Type']='application/json'
                    request = Request(base+path, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
                    with urlopen(request) as response:return json.load(response)
                research = call('conversations','research',{})
                review = call('conversations','review',{})
                self.assertEqual([c['id'] for c in call('workspace','research')['conversations']],[research['id']])
                self.assertEqual([c['id'] for c in call('workspace','review')['conversations']],[review['id']])
                self.assertEqual(call('models','research')['workspaces'],['research','review'])
                self.assertFalse(call('models','research')['review'])
                self.assertTrue(call('models','review')['review'])
                self.assertFalse(call('providers/deepseek','review')['enabled'])
                for path in ('formal/preflight', 'formal/start'):
                    with self.assertRaises(HTTPError) as denied:
                        call(path, 'review', {'phase':1, 'retest':True})
                    self.assertEqual(denied.exception.code, 403)
                with self.assertRaises(HTTPError):call('v4/progress?phase=1','research')
                self.assertEqual(call('v4/progress?phase=1','review')['recorded'],0)
                for params, code in [('phase=1&qid=&slot=1','missing_qid'), ('phase=2&qid=Q2&slot=0','wrong_phase'),
                                     ('phase=1&qid=Q2&slot=3','invalid_slot')]:
                    with self.assertRaises(HTTPError) as err:
                        call('v4/review/next?'+params,'review')
                    self.assertEqual(err.exception.code, 400)
                    self.assertEqual(json.load(err.exception)['code'], code)
                path = 'conversations/'+research['id']
                with self.assertRaises(HTTPError):call(path,'research',method='DELETE')
                call(path,'research',{'archived':True})
                self.assertEqual(call(path,'research',method='DELETE')['deleted'],research['id'])
                self.assertFalse(call('workspace','research')['conversations'])
                self.assertEqual(len(call('workspace','review')['conversations']),1)
            finally:
                server.shutdown()
                server.server_close()
                worker.join()

    def test_deepseek_connection_is_local_and_review_isolated(self):
        from app import Handler, ThreadingHTTPServer
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'FIN_BASE':'','FIN_MODEL':'','FIN_KEY':''}):
            server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
            server.research = Research(Path(tmp))
            server.review = None
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'
                endpoint = base+'/api/providers/deepseek'
                dummy_key = 'sk-test-placeholder'
                request = Request(endpoint, data=json.dumps({'key':dummy_key}).encode(), headers={'Content-Type':'application/json'})
                with patch('app.urlopen', return_value=io.BytesIO(b'{"data":[{"id":"deepseek-flash"}]}')) as provider:
                    with urlopen(request) as response:
                        result = json.load(response)
                    self.assertTrue(result['verified'])
                    self.assertNotIn(dummy_key,json.dumps(result))
                    self.assertEqual(provider.call_args.args[0].full_url,'https://api.deepseek.com/models')
                    self.assertEqual(provider.call_args.args[0].get_header('Authorization'),'Bearer '+dummy_key)
                    with urlopen(base+'/api/models') as response:
                        self.assertIn('deepseek-flash',json.load(response)['models'])
                    server.review = ReviewStore(Path(tmp)/'review')
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(request)
                    self.assertEqual(denied.exception.code,403)
                    self.assertEqual(provider.call_count,1)
            finally:
                server.shutdown()
                server.server_close()
                worker.join()

    def test_review_api_disabled_in_analysis_workspace(self):
        from app import Handler, ThreadingHTTPServer
        with tempfile.TemporaryDirectory() as tmp:
            server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
            server.research = Research(Path(tmp))
            server.review = None
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'
                with self.assertRaises(HTTPError) as denied:
                    urlopen(base+'/api/v4/rules?phase=1')
                self.assertEqual(denied.exception.code,403)
                with self.assertRaises(HTTPError) as absent:
                    urlopen(base+'/A_SELF.csv')
                self.assertEqual(absent.exception.code,404)
            finally:
                server.shutdown()
                server.server_close()
                worker.join()

    def test_review_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReviewStore(Path(tmp))
            empty = store.preview(1, handover('BASE1', False))
            self.assertEqual(store.confirm(empty['token'])['recorded'], 0)
            broken = handover('BASE1')
            broken['BASE1/Q18.txt'] = '  \n'
            preview = store.preview(1, broken)
            self.assertEqual(preview['valid'], 49)
            self.assertIn('BASE1/Q18.txt', preview['issues'][0])
            with self.assertRaises(ValueError):
                store.confirm(preview['token'])
            first = store.preview(1, handover('BASE1'))
            self.assertEqual(store.confirm(first['token'])['recorded'], 50)
            again = store.preview(1, handover('BASE1'))
            self.assertEqual(again['duplicates'], 50)
            self.assertEqual(store.confirm(again['token'])['recorded'], 50)
            with self.assertRaises(ValueError):
                store.next_review(1)
            with self.assertRaises(ValueError):
                store.export(1, formal=True)
            for system in ('SELF', 'BASE2'):
                p = store.preview(1, handover(system))
                self.assertFalse(p['issues'])
                store.confirm(p['token'])
            self.assertEqual(store.progress(1)['recorded'], 150)
            store.save_drafts({'Q75':{'reference':'模拟未确认参考','criteria':{'解读':'模拟解读判据'}}})
            self.assertFalse(store.rules(1))
            self.assertIsNone(store.next_review(1,'Q75')['rule'])
            criteria = dict.fromkeys(ITEMS, '')
            criteria['结果'] = '模拟核心判断'
            for qid in (t['qid'] for t in BANK.values() if t['phase']==1):
                applicable = dict.fromkeys(ITEMS, '模拟必答判据') if qid in ('Q75','Q94') else criteria
                store.save_rule(qid, '模拟参考', applicable, '模拟评审', 0)
            a = store.next_review(1, 'Q60')
            self.assertEqual(a['anonymous'], '甲')
            self.assertNotIn('system', a)
            self.assertEqual(a['id'], ReviewStore(Path(tmp)).next_review(1, 'Q60')['id'])
            checks = {k:'通过' if v else '不适用' for k,v in criteria.items()}
            body = dict(rule=1, revision=0, state='草稿', checks=checks, reviewer='模拟评审', reason='', evidence='模拟证据')
            store.save_review(a['id'], body)
            self.assertEqual(ReviewStore(Path(tmp)).next_review(1,'Q60')['state'], '草稿')
            with self.assertRaises(ValueError):
                store.save_review(a['id'], body)
            for i in range(150):
                review = store.next_review(1)
                item_checks = {k:'通过' if v else '不适用' for k,v in review['rule']['criteria'].items()}
                current = dict(body, state='定稿', revision=review['revision'], checks=item_checks)
                if review['task']['qid']=='Q75' and review['anonymous']=='乙':
                    current.update(checks={**item_checks, '解读':'未通过'}, reason='模拟解读越界')
                store.save_review(review['id'], current)
                if i==148:
                    self.assertFalse(store.progress(1)['reveal'])
            result = store.comparison(1)
            self.assertTrue(result['reveal'])
            self.assertEqual(result['common'], 50)
            self.assertEqual(result['divergence'], 1)
            self.assertEqual(sum(s['correct'] for s in result['systems']), 149)
            export = store.export(1, formal=True)['files']
            self.assertEqual(len(export), 6)
            self.assertIn('Q75', export['课程逐题报告.md'])
            self.assertIsNone(store.next_review(1))
            item = store.view_review(1, 'Q2', 0)
            self.assertIsNone(item['previous'])
            self.assertEqual(item['anonymous'], '甲')
            self.assertEqual(item['next']['slot'], 1)
            self.assertNotIn('reviewer', item['detail'])
            self.assertNotIn('reviewer', item['rule'])
            self.assertEqual(item['state'], '定稿')
            change = dict(body, revision=item['revision'], state='待复核', reason='模拟复核')
            with self.assertRaisesRegex(ValueError, '新理由'):
                store.save_review(item['id'], change)
            store.save_review(item['id'], dict(change, reopen=True, review_reason='新的模拟原因'))
            with self.assertRaisesRegex(ValueError, '重新定位'):
                store.view_review(1,'Q2',0,item['current']['cursor'])
            self.assertEqual(store.progress(1)['pending_dispute'], 1)
            self.assertIsNone(store.next_review(1))
            self.assertEqual(store.next_review(1, dispute=True)['id'], item['id'])
            self.assertFalse(store.progress(1)['reveal'])
            store.save_review(item['id'], dict(change, state='定稿', revision=item['revision']+1))
            store.members_path.write_text(json.dumps({'C':'模拟确认人'}),'utf8')
            view = store.rule_view(1)
            self.assertEqual(view['confirmer'], '模拟确认人')
            self.assertNotIn('reviewer', view['rules']['Q2'])
            self.assertEqual(store.rules(1)['Q2']['reviewer'], '模拟评审')
            self.assertEqual(store.rule_view(1,anonymous=True)['confirmer'], '')
            request = dict(phase=1, qid='Q75', reference='更新后的模拟参考', criteria=criteria,
                           reviewer='模拟确认人', version=1, confirmed=True, impact={'graded':3,'total':150})
            with self.assertRaises(ValueError):
                store.confirm_rule(dict(request, reviewer='其他人'))
            with self.assertRaises(ValueError):
                store.confirm_rule(dict(request, impact={'graded':2,'total':149}))
            with self.assertRaises(ValueError):
                store.confirm_rule(dict(request, reference='模拟参考', criteria=view['rules']['Q75']['criteria']))
            store.confirm_rule(request)
            with self.assertRaisesRegex(ValueError, '规则已更新'):
                store.confirm_rule(request)
            self.assertEqual(store.progress(1)['graded'], 147)
            self.assertEqual(store.progress(1)['outdated'], 3)
            self.assertTrue(store.view_review(1, 'Q75', 1)['outdated'])
            hidden = store.comparison(1)
            self.assertEqual(hidden['answers'], {})
            self.assertIsNone(hidden['divergence'])
            self.assertTrue(all(s['correct'] is None for s in hidden['systems']))
            self.assertNotIn('files', store.export(1))
            with self.assertRaises(ValueError):
                store.export(1, formal=True)
            self.assertFalse(store.progress(1)['reveal'])

    def test_anonymous_review_preserves_redacted_evidence_and_rejects_stale_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReviewStore(tmp)
            store.members_path.write_text(json.dumps({'A':'测试成员'}), 'utf8')
            for system in ('SELF', 'BASE1'):
                store.confirm(store.preview(1, handover(system))['token'])
            files = handover('BASE2')
            files['BASE2/Q2.txt'] = '测试成员 · BASE2/Q2.txt · 模拟答卷'
            incomplete = dict(files)
            del incomplete['BASE2/Q2.txt']
            rows = list(csv.DictReader(incomplete['D_BASE2.csv'].splitlines()))
            for row in rows:
                if row['qid'] == 'Q2':
                    row.update(status='待测', answer_path='', run_id='')
            stream = io.StringIO()
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
            incomplete['D_BASE2.csv'] = stream.getvalue()
            progress = store.confirm(store.preview(1, incomplete)['token'])
            self.assertEqual((progress['recorded'], progress['missing'], progress['pending_grade']), (149, 1, 149))
            with self.assertRaisesRegex(ValueError, '收齐'):
                store.view_review(1, 'Q2', 0)
            store.confirm(store.preview(1, files)['token'])
            progress = store.progress(1, anonymous=True)
            self.assertEqual(progress['pending_grade'], 150)
            self.assertEqual(progress['systems'], [])
            self.assertNotIn('cells', progress['matrix'][0])
            criteria = dict.fromkeys(ITEMS, '')
            criteria['结果'] = '模拟判断'
            store.save_rule('Q2', '模拟参考', criteria, '确认人', 0)
            views = [store.view_review(1, 'Q2', slot) for slot in range(3)]
            self.assertEqual([v['anonymous'] for v in views], list('甲乙丙'))
            item = next(v for v in views if v['identity_warning'])
            self.assertNotIn('测试成员', item['answer'])
            self.assertNotIn('BASE2', item['answer'])
            evidence = files['BASE2/Q2.txt']
            checks = {k:'通过' if v else '不适用' for k,v in criteria.items()}
            body = dict(rule=1, revision=0, state='定稿', checks=checks, reviewer='评审甲',
                        reason='', evidence=evidence, cursor=item['current']['cursor'])
            store.save_review(item['id'], body)
            view = store.view_review(1, 'Q2', item['current']['slot'])
            self.assertNotIn('测试成员', view['detail']['evidence'])
            body.update(revision=1, cursor=view['current']['cursor'], evidence=view['detail']['evidence'],
                        reviewer='评审乙', reopen=True, review_reason='新增复核依据')
            store.save_review(view['id'], body)
            with store.db() as db:
                detail = db.execute('SELECT detail FROM grades WHERE id=? ORDER BY revision DESC',
                                    (item['id'],)).fetchone()['detail']
            self.assertEqual(json.loads(detail)['evidence'], evidence)
            other = next(v for v in views if v['id'] != item['id'])
            files['BASE2/Q2.txt'] = '其他模拟答卷'
            preview = store.preview(1, files)
            store.confirm(preview['token'], {'BASE2/Q2': {'choice':'replace', 'reason':'模拟替换'}})
            with self.assertRaisesRegex(ValueError, '重新定位'):
                store.view_review(1, 'Q2', other['current']['slot'], other['current']['cursor'])
            with self.assertRaisesRegex(ValueError, '重新打开'):
                store.save_review(other['id'], dict(body, revision=0, cursor=other['current']['cursor']))

    def test_retest_cannot_be_imported(self):
        files = handover('SELF')
        entry = json.loads(files['SELF/Q2.json'])
        entry['experiment'] = 'agent-reliability'
        files['SELF/Q2.json'] = json.dumps(entry)
        _, errors, _ = inspect_returns(1, files)
        self.assertIn('独立复测', errors[0])
        files = handover('SELF')
        files['A_SELF.csv'] = files['A_SELF.csv'].replace('V4-P1-', 'V4-RETEST-P1-')
        _, errors, _ = inspect_returns(1, files)
        self.assertIn('独立复测', errors[0])

    def test_wrong_phase_and_whitespace(self):
        rows, errors, _ = inspect_returns(2, handover('BASE1'))
        self.assertFalse(rows)
        self.assertTrue(errors)


class ResearchTests(unittest.TestCase):
    def test_adjacent_returns_not_confused_with_missing_check(self):
        from checks import validate
        with tempfile.TemporaryDirectory() as tmp:
            w = Research(Path(tmp))
            c = w.conversation(None, {'datasets':['course:index_jan.csv']})
            question = BANK['Q88']['question']
            r = w.turn(c['id'], {'question':question})['turns'][-1]['result']
            self.assertEqual(r['status'], '完成', r)
            self.assertEqual(json.loads(r['steps'][0]['code'])['op'], 'series')
            groups = json.loads(r['steps'][0]['output'])['groups']
            for code in ('000001','000300'):
                self.assertIn(f'{code}：16 个收盘价，相邻收益 15 条，原表 Retindex 非缺失 16 条', r['reply'])
                self.assertEqual(groups[code]['adjacent_returns'], 15)
                self.assertEqual(groups[code]['returns'], 16)
            with self.assertRaises(ValueError):
                validate(question, [dict(op='audit',file='index_jan.csv',cols=[])])

    def test_backend_comparisons_in_v4_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Research(Path(tmp))
            for qid, name, key, expected, displayed in (
                    ('Q45', 'd1_wage.csv', 'short_minus_long', 0.087370047146, '0.0874'),
                    ('Q49', 'd2_hetero.csv', 'reference_minus_classic_pct', 31.4781005845, '31.478101%')):
                c = w.conversation(None, {'datasets':['course:'+name]})
                result = w.turn(c['id'], {'question':BANK[qid]['question']})['turns'][-1]['result']
                self.assertEqual(result['status'], '完成', result)
                comparison, = result['comparisons']
                self.assertAlmostEqual(comparison[key], expected)
                self.assertIn(displayed, result['reply'])
                if qid == 'Q45':
                    self.assertIn('理论偏误 0.0908', result['reply'])
                if qid == 'Q49':
                    self.assertIn('t ', result['reply'])

    def test_grouped_total_and_related_offline_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            w=Research(Path(tmp))
            c=w.conversation(None,{'datasets':['course:sales.csv']})
            cid=c['id']
            for qid in ('Q2','Q5','Q9'):
                result=w.turn(cid,{'question':BANK[qid]['question']})['turns'][-1]['result']
                self.assertEqual(result['status'],'完成',result)
                self.assertEqual(json.loads(result['steps'][0]['code'])['op'],'audit')
            result=w.turn(cid,{'question':BANK['Q6']['question']})['turns'][-1]['result']
            self.assertEqual(result['status'],'完成',result)
            self.assertIn('139633.0',result['reply'])
            self.assertIn('38.40%',result['reply'])
            self.assertEqual(json.loads(result['steps'][0]['code'])['by'],['product'])
            result=w.turn(cid,{'question':'分别计算各 region 每个 product 的 revenue 合计及占全区比例'})['turns'][-1]['result']
            self.assertEqual(result['status'],'运行失败')
            self.assertIn('切换 DeepSeek',result['reply'])
            self.assertFalse(result['steps'])
            result=w.turn(cid,{'question':BANK['Q2']['question']})['turns'][-1]['result']
            self.assertIn('363583.6',result['reply'])
            for value in ('107770.6','119529.5','136283.5'):
                self.assertIn(value,result['reply'])

    def test_offline_explicit_policy_period_and_exclusion(self):
        from agent import offline
        from course_v4 import tables
        paths=tables(allowed=['city_panel.csv'])
        for qid,key,value in [('Q73','post','post2'),('Q74','exclude',{'ymstr':'2011-02'})]:
            calls=offline(BANK[qid]['question'],paths,strict=True)
            self.assertEqual(calls[0][key],value)

    def test_local_import_versions(self):
        import pandas as pd
        with tempfile.TemporaryDirectory() as tmp:
            w = Research(Path(tmp))
            first = w.import_data({'name':'d1_wage.csv','content':base64.b64encode(b'x,y\n1,2\n3,4\n').decode()})
            other = w.import_data({'name':'d1_wage.csv','content':base64.b64encode(b'x,y\n6,8\n').decode()})
            self.assertNotEqual(first['id'], other['id'])
            self.assertEqual(w.detail(first['id'])['rows'], 2)
            self.assertEqual(w.detail(other['id'])['rows'], 1)
            self.assertEqual(w.detail('course:d1_wage.csv')['rows'], 2000)
            xlsx = io.BytesIO()
            with pd.ExcelWriter(xlsx, engine='openpyxl') as writer:
                pd.DataFrame({'x':[1,2]}).to_excel(writer, sheet_name='first', index=False)
                pd.DataFrame({'y':[3]}).to_excel(writer, sheet_name='second', index=False)
            body = {'name':'local.xlsx','content':base64.b64encode(xlsx.getvalue()).decode()}
            self.assertEqual(w.import_data(body)['sheets'], ['first','second'])
            selected = w.import_data(dict(body,sheet='second'))
            self.assertEqual(w.detail(selected['id'])['fields'][0]['name'], 'y')

    def test_wage_followup(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Research(Path(tmp))
            c = w.conversation(None, {'datasets':['course:d1_wage.csv']})
            cid = c['id']
            for q in ('这张表有缺失吗？工资对数均值多少？',
                      '用工资对数对教育年限做回归，控制经验及平方、性别、城乡，使用 HC1 稳健标准误。',
                      '再加入能力指标，和上个模型比一下。'):
                c = w.turn(cid, {'question':q})
                self.assertEqual(c['turns'][-1]['result']['status'], '完成')
            self.assertIn('2.3220', c['turns'][0]['result']['reply'])
            comparison = c['turns'][2]['result']['comparison']
            self.assertAlmostEqual(comparison['old']['coef'], 0.1764, places=4)
            self.assertAlmostEqual(comparison['new']['coef'], 0.0891, places=4)
            self.assertEqual(comparison['old_n'], 2000)
            self.assertEqual(Research(Path(tmp)).listing()['conversations'][0], c)
            other = w.conversation(None, {})
            self.assertFalse(other['datasets'])
            self.assertEqual(w.turn(other['id'], {'question':'再加入能力指标'})['turns'][-1]['result']['status'], '运行失败')


if __name__ == '__main__':
    unittest.main()
