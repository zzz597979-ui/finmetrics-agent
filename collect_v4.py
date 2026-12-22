"""校验并汇总一批三张单系统记录表，原始表只读。"""
import csv
from pathlib import Path
import sys
from course_v4 import BANK
from records_v4 import OWNERS, FIELDS


def collect(folder, phase):
    rows = {}
    for system, owner in OWNERS.items():
        path = folder/f'{owner}_{system}.csv'
        with path.open(encoding='utf-8-sig', newline='') as f:
            reader=csv.DictReader(f)
            if reader.fieldnames!=FIELDS:
                raise ValueError(f'{path.name} 表头被改动')
            for rec in reader:
                q = rec['qid']
                if q not in BANK or None in rec or None in rec.values():
                    raise ValueError(f'{path.name} 题号或列数错误')
                if rec['status']!='待测':
                    expected=system+'/'+q+('.json' if system=='SELF' else '.txt')
                    if rec['answer_path']!=expected or not (folder/expected).is_file() or not (folder/expected).stat().st_size:
                        raise ValueError(f'{q} 缺少原始记录 {expected}')
                    if not rec['model'].strip() or not rec['run_id'].strip():
                        raise ValueError(f'{q} 缺少模型或记录编号')
                elif rec['score']:
                    raise ValueError(f'{q} 待测题不可判分')
                task = BANK[q]
                key = (q, system)
                if (key in rows or rec['system']!=system or owner!=rec['owner']
                    or owner not in task['team'] or rec['version']!='V4'
                    or task['phase']!=phase or rec['phase']!=str(phase)
                    or rec['files']!='+'.join(task['files'])):
                    raise ValueError(f'{path.name} {q} 分工或版本错误、附件变化或重复')
                s = rec['score']
                if rec['status'] not in ('待测','完成','运行失败','待复核'):
                    raise ValueError(f'{key} 状态不合法')
                if (s not in ('','0','1') or (s=='0' and not rec['reason'].strip())
                    or (s and rec['status'] in ('待测','待复核'))
                    or (s=='1' and rec['status']=='运行失败')
                    or (s and not all(rec[x].strip() for x in ['answer_path','run_id','model']))):
                    raise ValueError(f'{key} 缺少证据或分数错误')
                rows[key]=rec
    if len({rec['run_id'] for rec in rows.values()})!=len(rows):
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
