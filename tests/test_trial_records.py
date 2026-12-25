import csv
import io
import json
import tempfile
import unittest
import threading
from unittest.mock import patch
from pathlib import Path

from course_v4 import BANK
from research import Research
from trial_records import trial_records, export_trials, summary
from run_v4 import formal_progress
from course_v4 import digest


class TrialRecordTests(unittest.TestCase):
    def test_formal_progress_reads_only_formal_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tasks = [task for task in BANK.values() if task['phase'] == 1]
            initial = formal_progress(1, root)
            self.assertEqual(initial['counts']['待执行'], 50)
            self.assertEqual(initial['version'], '未建立')
            self.assertFalse((root/'runs_v4').exists())

            preview = root/'logs'/'preview'
            preview.mkdir(parents=True)
            result = dict(question=tasks[0]['question'], qid=tasks[0]['qid'], phase=1,
                          system='SELF', owner='A', model='deepseek-flash', seconds=1.5, status='完成')
            (preview/'preview.json').write_text(json.dumps(result), encoding='utf8')
            self.assertEqual(formal_progress(1,root)['counts']['待执行'], 50)

            formal = root/'runs_v4'/'1'/'SELF'
            formal.mkdir(parents=True)
            (formal/(tasks[0]['qid']+'.json')).write_text(json.dumps(result), encoding='utf8')
            (formal/(tasks[1]['qid']+'.pending')).write_text(tasks[1]['qid'], encoding='utf8')
            (formal/(tasks[2]['qid']+'.json')).write_text('invalid', encoding='utf8')
            progress = formal_progress(1, root)
            self.assertEqual(progress['counts']['完成'], 1)
            self.assertEqual(progress['counts']['待核对'], 1)
            self.assertEqual(progress['counts']['记录异常'], 1)
            self.assertEqual(progress['version'], '缺少版本锁')
            self.assertEqual(formal_progress(2, root)['counts']['待执行'], 50)

            names = ['agent.py', 'bank_v4.json', 'dictionary.json', 'requirements.txt']
            for name in names:
                (root/name).write_text('example', encoding='utf8')
            lock = root/'runs_v4'/'version.json'
            signature = dict(model='deepseek-flash', files={name:digest(root/name) for name in names})
            lock.write_text(json.dumps(signature), encoding='utf8')
            self.assertEqual(formal_progress(1, root)['version'], '已冻结')
            (root/'agent.py').write_text('changed', encoding='utf8')
            self.assertEqual(formal_progress(1, root)['version'], '版本已变化')

    def test_web_batch_confirmation_lock_and_resume(self):
        import run_v4
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('bank_v4.json', 'dictionary.json', 'requirements.txt'):
                (root/name).write_bytes((run_v4.ROOT/name).read_bytes())
            worker = run_v4.WebBatch(enabled=True)
            config = ('https://api.deepseek.com', 'deepseek-flash', 'test')
            entered, release, finished = threading.Event(), threading.Event(), threading.Event()
            task = BANK['Q2']
            def simulate(*args, **kwargs):
                entered.set()
                release.wait(5)
                return dict(status='运行失败', model=config[1], question=task['question'], seconds=1, reply='模拟失败')
            def run_worker(*args):
                try:
                    original(*args)
                finally:
                    finished.set()
            original = worker.worker
            with patch.object(run_v4,'ROOT',root), patch.object(run_v4,'resolve'), \
                 patch.object(run_v4,'config',return_value=config), patch.object(run_v4,'digest',return_value='mock'), \
                 patch.object(run_v4,'run',side_effect=simulate) as model, patch.object(worker,'worker',run_worker):
                self.assertFalse(run_v4.WebBatch().check(1,True,True)['ready'])
                self.assertFalse(worker.check(1,False,True)['ready'])
                self.assertFalse(worker.check(1,True,False)['ready'])
                plan = worker.check(1,True,True)
                body = {key:plan[key] for key in ('phase','retest','model','count','token')}
                with self.assertRaises(ValueError):
                    worker.start(dict(body,confirmed=False),True)
                model.assert_not_called()
                with self.assertRaises(ValueError):
                    worker.start(dict(body,confirmed=True,count=49),True)
                model.assert_not_called()
                body.update(token=worker.check(1,True,True)['token'],confirmed=True)
                try:
                    worker.start(body,True)
                    self.assertTrue(entered.wait(5))
                    self.assertEqual(worker.progress(1,True)['current'],'Q2')
                    with self.assertRaises(ValueError):
                        worker.start(body,True)
                    with self.assertRaises(ValueError):
                        with run_v4.execution_lock():
                            pass
                finally:
                    release.set()
                    self.assertTrue(finished.wait(5))
                model.assert_called_once()
                self.assertEqual(worker.progress(1,True)['counts']['运行失败'],1)
                self.assertEqual(worker.check(1,True,True)['count'],49)
                self.assertFalse((root/'runs_v4').exists())
                folder = root/'runs_v4_retest/1/SELF'
                (folder/'Q11.pending').write_text('Q11')
                self.assertFalse(worker.check(1,True,True)['ready'])
                model.assert_called_once()

    def test_repeat_runs_selection_and_formal_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            preview = root / 'preview'
            preview.mkdir()
            formal = root / 'formal'
            formal.mkdir()
            task = BANK['Q2']
            outcome = dict(question=task['question'], model='deepseek-flash', status='完成',
                           seconds=1.8, tokens=1200, plan_retries=0, steps=[], errors=[], reply='=1+1')
            for name in ('first', 'repeat'):
                (preview / (name + '.json')).write_text(json.dumps(outcome), encoding='utf8')
            (formal / 'Q2.json').write_text(json.dumps(outcome), encoding='utf8')
            (preview / 'unrelated.json').write_text(json.dumps(dict(outcome, question='Q2 test')), encoding='utf8')
            research = Research(root / 'research')
            conversation = research.conversation(None, {'datasets':['course:sales.csv']})
            research.turn(conversation['id'], {'question':task['question']})
            records = trial_records(research, preview, task['phase'])
            self.assertEqual(len(records), 3)
            self.assertEqual({r['source'] for r in records}, {'分析对话','题库试跑'})
            chat = next(r for r in records if r['source']=='分析对话')
            self.assertTrue(chat['created_at'])
            self.assertEqual(summary(chat)['model'], 'offline')
            self.assertEqual(trial_records(research, preview, 3-task['phase']), [])
            exported = export_trials(records, ['trial:repeat', chat['id'], 'trial:repeat'], task['phase'])
            self.assertEqual(exported['count'], 2)
            csv_text, raw = exported['files'].values()
            rows = list(csv.DictReader(io.StringIO(csv_text.removeprefix('\ufeff'))))
            self.assertEqual([r['记录编号'] for r in rows], ['trial:repeat', chat['id']])
            self.assertEqual(rows[0]['回答'], "'=1+1")
            self.assertEqual(json.loads(raw)['records'][0]['result']['reply'], '=1+1')
            self.assertEqual(json.loads(raw)['kind'], 'exploratory')
            with self.assertRaises(ValueError):
                export_trials(records, ['trial:missing'], task['phase'])
            self.assertEqual(json.loads((formal / 'Q2.json').read_text(encoding='utf8')), outcome)


if __name__ == '__main__':
    unittest.main()
