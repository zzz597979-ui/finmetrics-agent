"""校验并汇总一批三张单系统记录表，原始表只读。"""
import csv
from pathlib import Path
import sys
from course_v4 import BANK
from records_v4 import OWNERS, FIELDS
from review_v4 import inspect_returns, phase_tasks


def collect(folder, phase):
    folder = Path(folder).resolve()
    files = {}
    for system, owner in OWNERS.items():
        path = folder/f'{owner}_{system}.csv'
        if not path.is_file() or not path.resolve().is_relative_to(folder):
            raise ValueError(f'缺少记录表 {path.name}')
        files[path.name] = path.read_text(encoding='utf-8-sig')
        for task in phase_tasks(phase):
            name = f'{system}/{task["qid"]}.' + ('json' if system=='SELF' else 'txt')
            answer = folder / name
            if answer.is_file() and answer.resolve().is_relative_to(folder):
                files[name] = answer.read_text(encoding='utf-8-sig')
    records, issues, _ = inspect_returns(phase, files, include_pending=True)
    if issues:
        raise ValueError('\n'.join(issues))
    rows = {(r['qid'],r['system']): r['row'] for r in records}
    run_ids = [r['run_id'] for r in rows.values() if r['run_id']]
    if len(set(run_ids))!=len(run_ids):
        raise ValueError('记录编号重复')
    if len(rows)!=150:
        raise ValueError(f'当前 {len(rows)} 条，应有 150 条')
    return rows


def summary(rows):
    result=['# 三方测评进度','','| 系统 | 题数 | 已记录 | 已判 | 其中正确 | 正式正确率 |','|---|---|---|---|---|---|']
    for sysname in ('BASE1','BASE2','SELF'):
        a=[v for (q,s),v in rows.items() if s==sysname]
        done=sum(v["status"]!="待测" for v in a)
        n=sum(v['score']!='' for v in a)
        ok=sum(v['score']=='1' for v in a)
        rate=f'{ok/len(a):.1%}' if n==len(a) else '待判齐'
        result.append(f'| {sysname} | {len(a)} | {done} | {n} | {ok if n else "—"} | {rate} |')
    result+=['','## 同题分歧','', '下列题目已全部判分且得分不同。相同分数的答案仍需另行核查推理。','']
    for q in BANK:
        scores=[rows[q,s]['score'] for s in ('BASE1','BASE2','SELF') if (q,s) in rows]
        if len(scores)==3 and all(scores) and len(set(scores))>1:
            result.append(f'- {q}　BASE1 / BASE2 / SELF　'+' / '.join(scores))
    return '\n'.join(result)+'\n'


if __name__=='__main__':
    folder, phase=Path(sys.argv[1]),int(sys.argv[2])
    rows=collect(folder,phase)
    print(summary(rows))
    if '--save' in sys.argv:
        import datetime
        dest=folder/datetime.datetime.now().strftime('汇总_%Y%m%d_%H%M%S')
        dest.mkdir()
        (dest/'进度与分歧.md').write_text(summary(rows),encoding='utf8')
        with (dest/'三方合并.csv').open('x',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(next(iter(rows.values()))))
            writer.writeheader()
            for row in rows.values():
                writer.writerow({k:("'"+v if v.lstrip().startswith(('=','+','-','@')) else v) for k,v in row.items()})
