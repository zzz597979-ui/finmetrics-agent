"""V4 自研批测。默认只校验；真实运行需命令行开关及二次确认。"""
import argparse
import getpass
import json
import os
import threading
import secrets
import hashlib
import time
from contextlib import contextmanager
from records_v4 import record, save_rows
from agent import run, config, dump
from course_v4 import BANK, resolve, digest, ROOT


def formal_progress(phase, root=ROOT, *, retest=False, active=None):
    """Read the local formal batch without running any question or creating files."""
    if phase not in (1, 2):
        raise ValueError('请选择有效测评批次')
    parent = root / ('runs_v4_retest' if retest else 'runs_v4')
    folder = parent / str(phase) / 'SELF'
    lock = parent / 'version.json'
    version = '未建立'
    model = ''
    if lock.is_file():
        try:
            signature = json.loads(lock.read_text(encoding='utf8'))
            model = signature['model']
            files = {p.name: digest(p) for p in [*root.glob('*.py'), root/'bank_v4.json',
                                                  root/'dictionary.json', root/'requirements.txt']}
            version = '已冻结' if files == signature['files'] else '版本已变化'
        except (OSError, ValueError, KeyError, TypeError):
            version = '版本记录异常'
    rows = []
    for task in BANK.values():
        if task['phase'] != phase or 'A' not in task['team']:
            continue
        qid = task['qid']
        path = folder / (qid + '.json')
        status = '待执行'
        if path.is_file():
            try:
                result = json.loads(path.read_text(encoding='utf8'))
                row = record(task, 'SELF', result)
                status = row['status'] if row['status'] in ('完成', '运行失败') and bool(result.get('experiment')) == retest else '记录异常'
            except (OSError, ValueError, KeyError, TypeError):
                status = '记录异常'
        elif qid == active:
            status = '运行中'
        elif path.with_suffix('.pending').exists():
            status = '待核对'
        rows.append(dict(qid=qid, skill=task['skill'], status=status))
    counts = {status: sum(r['status'] == status for r in rows)
              for status in ('完成', '运行失败', '待核对', '记录异常', '待执行', '运行中')}
    if version == '未建立' and any(r['status'] != '待执行' for r in rows):
        version = '缺少版本锁'
    return dict(phase=phase, total=len(rows), version=version, model=model, rows=rows, counts=counts,
                csv_available=(parent / str(phase) / 'A_SELF.csv').is_file())


def export(phase, tasks, parent=None):
    parent = parent or ROOT/'runs_v4'
    retest = parent.name == 'runs_v4_retest'
    parent = parent/str(phase)
    rows=[]
    for task in tasks:
        file=parent/'SELF'/(task['qid']+'.json')
        result=json.loads(file.read_text(encoding='utf8')) if file.exists() else None
        if result is not None and bool(result.get('experiment')) != retest:
            raise ValueError('实验标识与输出目录不一致')
        rows.append(record(task, 'SELF', result, retest=retest))
    save_rows(parent/'A_SELF.csv',rows)
    print(f"记录表 {parent/'A_SELF.csv'}，已记录 {sum(x['status']!='待测' for x in rows)} / 50")


def preflight(phase, owner='A'):
    if phase not in (1,2) or owner!='A':
        raise ValueError('V4 自研系统由 A 独立完成每批 50 题')
    tasks = [t for t in BANK.values() if t['phase']==phase and owner in t['team']]
    if len(tasks)!=50:
        raise ValueError('V4 每批应有 50 题')
    for t in tasks:
        resolve(t['qid'])
    print(f"V4 第 {phase} 批 {owner} 共 {len(tasks)} 题，题包检查通过。")
    return tasks


def signature(retest):
    base, model, _ = config()
    if base != 'https://api.deepseek.com' or not model:
        raise ValueError('请先配置本机 DeepSeek 连接')
    sig = dict(endpoint=base, model=model, files={p.name:digest(p) for p in
          [*ROOT.glob('*.py'), ROOT/'bank_v4.json', ROOT/'dictionary.json', ROOT/'requirements.txt']})
    if retest:
        sig['experiment'] = 'agent-reliability'
        sig['thinking'] = 'disabled'
        sig['data'] = {name: digest(ROOT/'data'/name) for name in sorted({n for t in BANK.values() for n in t['files']})}
    return sig


@contextmanager
def execution_lock():
    # The OS releases the lock if the process exits. The pending marker survives a crash.
    with (ROOT/'.v4-run.lock').open('a+b') as handle:
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('本机已有批测任务运行中') from exc
        yield


def prepare(phase, retest, *, web=False):
    tasks = preflight(phase)
    parent = ROOT / ('runs_v4_retest' if retest else 'runs_v4')
    sig = signature(retest)
    lock = parent/'version.json'
    if lock.exists() and json.loads(lock.read_text('utf8')) != sig:
        raise ValueError('版本变化，请返回冻结程序或另建独立实验副本')
    if web and not retest and not lock.is_file():
        raise ValueError('正式执行须在首批冻结程序目录启动')
    if web and not retest and phase == 2:
        first = formal_progress(1, ROOT)
        if first['counts']['完成'] + first['counts']['运行失败'] != 50:
            raise ValueError('请在首批正式运行目录启动')
    progress = formal_progress(phase, ROOT, retest=retest)
    problems = [r['qid'] for r in progress['rows'] if r['status'] in ('待核对','记录异常')]
    if problems:
        raise ValueError('请先核对 ' + '、'.join(problems) + ' 的记录')
    if progress['version'] == '缺少版本锁':
        raise ValueError('已有记录缺少版本锁，请核对原目录')
    todo = [t for t,r in zip(tasks, progress['rows']) if r['status'] == '待执行']
    return parent, sig, tasks, todo


def execute_batch(phase, plan, on_task=None):
    parent, sig, tasks, todo = plan
    folder = parent/str(phase)/'SELF'
    lock = parent/'version.json'
    if not todo:
        return export(phase,tasks,parent)
    folder.mkdir(exist_ok=True,parents=True)
    if not lock.exists():
        with lock.open('x',encoding='utf8') as f:
            f.write(dump(sig))
    if json.loads(lock.read_text('utf8')) != sig:
        raise ValueError('版本变化，另建独立实验副本')
    for t in todo:
        qid = t['qid']
        if on_task:
            on_task(qid)
        dest = folder/(qid+'.json')
        if dest.exists():
            raise ValueError(f'{qid} 已存在，请重新预检')
        with dest.with_suffix('.pending').open('x') as marker:
            marker.write(qid)
        result = run(t['question'], allowed=t['files'], live=True, tag='V4_'+qid)
        result.update(qid=qid, phase=phase, owner='A', version='V4', system='SELF')
        if 'experiment' in sig:
            result['experiment'] = sig['experiment']
        tmp=dest.with_suffix('.pending')
        tmp.write_text(dump(result),encoding='utf8')
        tmp.rename(dest)
        export(phase,tasks,parent)
        print(qid,result['status'],flush=True)
        if result['status']!='完成':
            print('保留本次失败记录，重新启动会继续下一题。')
            return f'{qid} 运行失败，已保留首次记录'
    return '本批记录已齐备'


def batch(phase, owner='A', live=False, export_only=False, retest=False):
    tasks = preflight(phase, owner)
    parent = ROOT / ('runs_v4_retest' if retest else 'runs_v4')
    if export_only:
        with execution_lock():
            return export(phase,tasks,parent)
    if not live:
        return
    if not os.getenv('FIN_BASE'):
        os.environ['FIN_BASE'] = 'https://api.deepseek.com'
        os.environ.setdefault('FIN_MODEL', 'deepseek-flash')
    base, model, key = config()
    if base != 'https://api.deepseek.com' or not model:
        raise ValueError("正式脚本使用 DeepSeek，请核对配置")
    key = key or os.getenv('DEEPSEEK_API_KEY') or getpass.getpass('本机输入 API Key（不显示） ')
    if not key:
        return
    os.environ['FIN_KEY'] = key
    with execution_lock():
        plan = prepare(phase, retest)
        todo = plan[-1]
        if todo and input(f'{parent.name} · {model} 将联网发送 {len(todo)} 题、字段及工具结果，产生费用。输入 RUN 确认 ')!='RUN':
            return
        return execute_batch(phase, plan)


class WebBatch:
    """A single local worker. Preflight tickets bind the confirmation to the exact remaining work."""
    def __init__(self, enabled=False):
        self.enabled = enabled
        self.lock = threading.RLock()
        self.ticket = None
        self.running = None
        self.active = None
        self.message = {}

    def progress(self, phase, retest):
        with self.lock:
            active = self.active if self.running == (phase, retest) else None
            data = formal_progress(phase, ROOT, retest=retest, active=active)
            return dict(data, enabled=self.enabled, running=self.running is not None,
                        current=active, directory=ROOT.name, message=self.message.get((phase, retest), ''))

    def check(self, phase, retest, verified):
        if type(phase) is not int or phase not in (1, 2) or type(retest) is not bool:
            raise ValueError('请指定有效批次及运行类型')
        with self.lock:
            if self.running:
                raise ValueError('本机批测正在运行')
            self.ticket = None
            tasks = preflight(phase)
            data = self.progress(phase, retest)
            reason = ''
            if not self.enabled:
                reason = '当前为查阅副本，执行需使用指定本机工程'
            elif not verified or not config()[2]:
                reason = '请先验证本机 DeepSeek 连接'
            elif not retest and data['version'] != '已冻结':
                reason = '请返回首批冻结程序目录'
            elif data['counts']['待核对'] or data['counts']['记录异常']:
                reason = '请先核对待核对或异常记录'
            elif not data['counts']['待执行']:
                reason = '本批已有完整记录'
            if reason:
                return dict(ready=False, reason=reason, total=len(tasks))
            plan = prepare(phase, retest, web=True)
            token = secrets.token_urlsafe(24)
            self.ticket = (token, time.monotonic()+300, self.snapshot(phase, retest, plan))
            return dict(ready=True, token=token, model=plan[1]['model'], count=len(plan[-1]),
                        phase=phase, retest=retest)

    @staticmethod
    def snapshot(phase, retest, plan):
        return phase, retest, plan[1], tuple(t['qid'] for t in plan[-1]), hashlib.sha256(config()[2].encode()).digest()

    def start(self, body, verified):
        with self.lock:
            if not self.enabled or not verified or not config()[2] or self.running:
                raise ValueError('执行条件已变化，请重新预检')
            if set(body) != {'phase','retest','token','confirmed','model','count'} or body['confirmed'] is not True:
                raise ValueError('请核对批次、模型和题数后确认联网')
            phase, retest = body['phase'], body['retest']
            if type(phase) is not int or phase not in (1,2) or type(retest) is not bool:
                raise ValueError('请选择有效批次及运行类型')
            ticket = self.ticket
            self.ticket = None
            if not ticket or body['token'] != ticket[0] or time.monotonic() > ticket[1]:
                raise ValueError('预检已失效，请重新确认')
            plan = prepare(phase, retest, web=True)
            if (ticket[2] != self.snapshot(phase, retest, plan) or body['model'] != plan[1]['model']
                    or body['count'] != len(plan[-1]) or not plan[-1]):
                raise ValueError('模型、版本或剩余题数已变化，请重新预检')
            self.running = (phase, retest)
            self.message[self.running] = ''
            try:
                threading.Thread(target=self.worker, args=(phase, retest, ticket[2]), daemon=False).start()
            except Exception:
                self.running = None
                raise
            return dict(started=True)

    def worker(self, phase, retest, snapshot):
        try:
            with execution_lock():
                plan = prepare(phase, retest, web=True)
                if self.snapshot(phase, retest, plan) != snapshot:
                    raise ValueError('执行条件已变化，请重新预检')
                message = execute_batch(phase, plan, self.set_active)
        except Exception as exc:
            message = str(exc) if isinstance(exc, ValueError) else '执行中断，请核对本机记录'
        with self.lock:
            self.message[self.running] = message
            self.running = self.active = None

    def set_active(self, qid):
        with self.lock:
            self.active = qid


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--phase',type=int,choices=[1,2],required=True)
    cli.add_argument('--owner',choices=['A'],default='A')
    cli.add_argument('--retest', action='store_true', help='独立复测，写入 runs_v4_retest')
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument('--live',action='store_true')
    mode.add_argument('--export',action='store_true')
    args=cli.parse_args()
    batch(args.phase,args.owner,args.live,args.export,args.retest)
