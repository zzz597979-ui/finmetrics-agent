"""V4 每个系统由一个负责人完成。交接表不含标准答案。"""
import csv
from pathlib import Path

OWNERS = {'SELF':'A','BASE1':'B','BASE2':'D'}
FIELDS = 'version phase qid system owner files model tool_version network retries status answer_path score reason seconds tokens run_id'.split()


def record(task, system, result=None, *, retest=False):
    phase = task['phase']
    qid = task['qid']
    suffix = 'json' if system == 'SELF' else 'txt'
    row = dict.fromkeys(FIELDS, '')
    row.update(version='V4', phase=phase, qid=qid, system=system,
               owner=OWNERS[system], files='+'.join(task['files']),
               status='待测', answer_path=f'{system}/{qid}.{suffix}',
               run_id=f'V4-P{phase}-{system}-{qid}')
    if retest or (result and result.get('experiment')):
        row.update(run_id=f'V4-RETEST-P{phase}-{system}-{qid}', tool_version='FinMetrics V4-复测')
    if result is not None:
        if (result['qid'],result['phase'],result['system'],result['owner'],result['question']) != (
                qid,phase,system,OWNERS[system],task['question']):
            raise ValueError(f'{qid} 结果与当前任务不一致')
        row.update(model=result['model'],tool_version='FinMetrics V4-复测' if result.get('experiment') else 'FinMetrics V4-ABD',
                   network='模型API，无联网搜题',retries=result.get('plan_retries',''),
                   status=result['status'],seconds=result['seconds'],tokens=result.get('tokens'))
    return row


def save_rows(path, rows):
    path = Path(path)
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8-sig', newline='') as f:
        writer=csv.DictWriter(f,fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)
