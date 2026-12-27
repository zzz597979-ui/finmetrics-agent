"""Select exploratory V4 runs for export without modifying official evaluation records."""
import csv
import io
import json
from datetime import datetime, timezone

from course_v4 import BANK


def normalized(question):
    return ' '.join(str(question).split())


def trial_records(research, logdir, phase):
    if phase not in (0, 1, 2):
        raise ValueError('请选择有效测评批次')
    tasks = {normalized(t['question']): t for t in BANK.values() if not phase or t['phase'] == phase}
    records = []

    def add(result, ident, source, created, files, title='', versions=None):
        task = tasks.get(normalized(result.get('question', '')))
        if not task:
            return
        records.append(dict(id=ident, qid=task['qid'], phase=task['phase'], skill=task['skill'],
                            source=source, created_at=created, title=title,
                            files=list(files if files is not None else task['files']),
                            expected_files=task['files'], versions=versions or {}, result=result))

    for file in logdir.glob('*.json'):
        try:
            # Only complete, readable result files belong to the trial list.
            result = json.loads(file.read_text(encoding='utf8'))
            if not isinstance(result, dict) or 'status' not in result:
                continue
            created = datetime.fromtimestamp(file.stat().st_mtime, timezone.utc).isoformat()
            add(result, 'trial:' + file.stem, '题库试跑', created, None)
        except (OSError, ValueError):
            continue

    for conversation in research.listing()['conversations']:
        for turn in reversed(conversation.get('turns', [])):
            files = [name.removeprefix('course:') for name in turn.get('datasets', [])]
            add(turn['result'], 'chat:' + conversation['id'] + ':' + turn['id'], '分析对话',
                turn.get('created_at', ''), files, conversation['title'], turn.get('versions'))
    return sorted(records, key=lambda r: r['created_at'], reverse=True)


def summary(record):
    result = record['result']
    return dict(**{k: v for k, v in record.items() if k not in ('result', 'versions')},
                model=result.get('model', ''), status=result.get('status', ''),
                seconds=result.get('seconds'), tokens=result.get('tokens'),
                retries=result.get('plan_retries', result.get('retries')),
                steps=len(result.get('steps', [])))


def safe_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def export_trials(records, ids, phase):
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise ValueError('请先勾选至少一条试跑记录')
    available = {r['id']: r for r in records}
    if not set(ids) <= available.keys():
        raise ValueError('部分记录已变化，请刷新后重新选择')
    selected = [available[i] for i in dict.fromkeys(ids)]
    fields = ['批次', '题号', '任务', '来源', '记录编号', '对话名称', '运行时间', '模型',
              '状态', '耗时秒', 'Tokens', '计划重试', '工具次数', '关联附件', '题目附件', '题干', '回答', '错误']
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(fields)
    for item in selected:
        row, result = summary(item), item['result']
        writer.writerow(map(safe_cell, [row['phase'], row['qid'], row['skill'], row['source'], row['id'], row['title'],
            row['created_at'], row['model'], row['status'], row['seconds'], row['tokens'], row['retries'], row['steps'],
            '、'.join(row['files']), '、'.join(row['expected_files']), result.get('question', ''), result.get('reply', ''),
            '\n'.join(e.get('error', '') for e in result.get('errors', []))]))
    prefix = (f'V4-P{phase}' if phase else '百题汇总') + f'-试跑记录-{len(selected)}条'
    return dict(files={prefix + '.csv': '\ufeff' + stream.getvalue(),
                       prefix + '.json': json.dumps(dict(kind='exploratory', phase=phase, records=selected),
                                                     ensure_ascii=False, indent=2)}, count=len(selected))
