"""V4 自研批测。默认只校验；真实运行需命令行开关及二次确认。"""
import argparse
import getpass
import json
import os
from records_v4 import record, save_rows
from agent import run, config, dump
from course_v4 import BANK, resolve, digest, ROOT


def formal_progress(phase, root=ROOT):
    """Read the local formal batch without running any question or creating files."""
    if phase not in (1, 2):
        raise ValueError('请选择有效测评批次')
    parent = root / 'runs_v4'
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
                status = row['status'] if row['status'] in ('完成', '运行失败') else '记录异常'
            except (OSError, ValueError, KeyError, TypeError):
                status = '记录异常'
        elif path.with_suffix('.pending').exists():
            status = '待核对'
        rows.append(dict(qid=qid, skill=task['skill'], status=status))
    counts = {status: sum(r['status'] == status for r in rows)
              for status in ('完成', '运行失败', '待核对', '记录异常', '待执行')}
    if version == '未建立' and any(r['status'] != '待执行' for r in rows):
        version = '缺少版本锁'
    return dict(phase=phase, total=len(rows), version=version, model=model, rows=rows, counts=counts,
                csv_available=(parent / str(phase) / 'A_SELF.csv').is_file())


def export(phase, tasks):
    parent=ROOT/'runs_v4'/str(phase)
    rows=[]
    for task in tasks:
        file=parent/'SELF'/(task['qid']+'.json')
        result=json.loads(file.read_text(encoding='utf8')) if file.exists() else None
        rows.append(record(task, 'SELF', result))
    save_rows(parent/'A_SELF.csv',rows)
    print(f"记录表 {parent/'A_SELF.csv'}，已记录 {sum(x['status']!='待测' for x in rows)} / 50")


def batch(phase, owner='A', live=False, export_only=False):
    if phase not in (1,2) or owner!='A':
        raise ValueError('V4 自研系统由 A 独立完成每批 50 题')
    tasks = [t for t in BANK.values() if t['phase']==phase and owner in t['team']]
    if len(tasks)!=50:
        raise ValueError('V4 每批应有 50 题')
    for t in tasks:
        resolve(t['qid'])
    print(f"V4 第 {phase} 批 {owner} 共 {len(tasks)} 题，题包检查通过。")
    if export_only:
        return export(phase,tasks)
    if not live:
        return
    if not os.getenv('FIN_BASE'):
        os.environ.update(FIN_BASE='https://api.deepseek.com', FIN_MODEL='deepseek-flash')
    base, model, key = config()
    if base != 'https://api.deepseek.com' or not model:
        raise ValueError("正式脚本使用 DeepSeek，请核对配置")
    key = key or os.getenv('DEEPSEEK_API_KEY') or getpass.getpass('本机输入 API Key（不显示） ')
    if not key:
        return
    os.environ['FIN_KEY'] = key
    parent = ROOT/'runs_v4'
    sig = dict(endpoint=base, model=model, files={p.name:digest(p) for p in
          [*ROOT.glob('*.py'), ROOT/'bank_v4.json', ROOT/'dictionary.json', ROOT/'requirements.txt']})
    folder = parent/str(phase)/'SELF'
    todo = [t for t in tasks if not (folder/(t['qid']+'.json')).exists()]
    if not todo:
        return export(phase,tasks)
    if input(f'{model} 将联网发送 {len(todo)} 题、字段及工具结果，产生费用。输入 RUN 确认 ')!='RUN':
        return
    folder.mkdir(exist_ok=True,parents=True)
    lock = parent/'version.json'
    if not lock.exists():
        with lock.open('x',encoding='utf8') as f:
            f.write(dump(sig))
    if json.loads(lock.read_text('utf8'))!=sig:
        raise ValueError('版本变化，另建独立实验副本')
    for t in todo:
        qid = t['qid']
        dest = folder/(qid+'.json')
        with dest.with_suffix('.pending').open('x') as marker:
            marker.write(qid)
        result = run(t['question'], allowed=t['files'], live=True, tag='V4_'+qid)
        result.update(qid=qid, phase=phase, owner=owner, version='V4', system='SELF')
        tmp=dest.with_suffix('.pending')
        tmp.write_text(dump(result),encoding='utf8')
        tmp.rename(dest)
        export(phase,tasks)
        print(qid,result['status'],flush=True)
        if result['status']!='完成':
            print('保留本次失败记录，重新启动会继续下一题。')
            break


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--phase',type=int,choices=[1,2],required=True)
    cli.add_argument('--owner',choices=['A'],default='A')
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument('--live',action='store_true')
    mode.add_argument('--export',action='store_true')
    args=cli.parse_args()
    batch(args.phase,args.owner,args.live,args.export)
