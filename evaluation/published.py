"""Published paired scores. Never read or mutate the active runner's version lock."""
import csv
import hashlib
import io
import json
from pathlib import Path

from course_v4 import BANK, ROOT


def fingerprint(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()


def transfer_results(root):
    """Separate development scores. An absent or changed file cannot affect the course archive."""
    path = root / 'docs/transfer24.json'
    if not path.is_file():
        return []
    text = path.read_text('utf8')
    if fingerprint(text) != '321455b3e590d79f62c11d37b6adf42604b250738dbeef089de963167951e7f2':
        return []
    return json.loads(text)['rows']


def overview(root=ROOT):
    info = json.loads((root / 'docs/retest_snapshot.json').read_text('utf8'))
    text = (root / 'docs/V4_scores.csv').read_text('utf-8-sig')
    if info['scores'] != fingerprint(text) or info['bank'] != fingerprint((root / 'bank_v4.json').read_text('utf-8-sig')):
        raise ValueError('成绩表或题库已变动，请重新核对复测档案。')
    rows = []
    seen = set()
    for item in csv.DictReader(io.StringIO(text)):
        qid = item['题号']
        task = BANK.get(qid)
        if not task or qid in seen or task['phase'] != int(item['批次']):
            raise ValueError('复测题号重复或与题库批次不符。')
        seen.add(qid)
        if any(item[k] not in ('0', '1') for k in ('SELF', '优化版初评')):
            raise ValueError('复测分数缺失或异常。')
        rows.append(dict(qid=qid, phase=task['phase'], skill=task['skill'], module=task['module'],
                         previous=int(item['SELF']), score=int(item['优化版初评']),
                         note=item['复核备注'], verification=item['程序核验'], calls=int(item['模型调用'])))
    if seen != set(BANK):
        raise ValueError('复测档案缺题。')
    return dict(rows=rows, baseline=info['baseline'], retest=info['retest'], transfer=transfer_results(root))


def evidence(qid, workspace, root=ROOT):
    if qid not in BANK:
        raise ValueError('未知题号')
    info = json.loads((root / 'docs/retest_snapshot.json').read_text('utf8'))
    path = Path(workspace) / 'retest_snapshot' / (qid + '.json')
    if not path.is_file():
        return dict(available=False)
    text = path.read_text('utf8')
    if fingerprint(text) != info['evidence'][qid]:
        raise ValueError('本机答卷与复测档案不一致。')
    return dict(available=True, **json.loads(text))


def publish(original, retest, workspace, baseline_id, retest_id):
    """Build a score manifest and private, digest-bound answers from both batches."""
    from zipfile import ZipFile

    def read_rows(path):
        with path.open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.DictReader(stream))

    def keyed(rows):
        data = {r['题号']: r for r in rows}
        if len(data) != len(rows) or set(data) != set(BANK):
            raise ValueError('材料必须逐题配对，不能重复或遗漏。')
        return data

    scores = ROOT / 'docs/V4_scores.csv'
    matrix = keyed(read_rows(scores))
    before = keyed([r for r in read_rows(original) if r['系统'] == 'SELF'])
    after = keyed(read_rows(retest / '百题复测_原答判据与对错迁移.csv'))
    answers = {}
    locks = set()
    for phase in (1, 2):
        with ZipFile(retest / f'第{phase}批_原答与评分.zip') as z:
            locks.add(hashlib.sha256(z.read('version.json')).hexdigest())
            for qid, task in BANK.items():
                if task['phase'] != phase:
                    continue
                a, b, m = before[qid], after[qid], matrix[qid]
                blob = z.read(f'{phase}/SELF/{qid}.json')
                raw = json.loads(blob)
                if not (raw['qid'] == qid and raw['phase'] == phase and raw.get('experiment')
                        and raw['question'] == task['question'] == b['题干']
                        and raw['reply'] == b['优化版原答'] and raw['status'] == b['运行状态'] == '完成'
                        and hashlib.sha256(blob).hexdigest() == b['原答摘要']
                        and a['批次'] == b['批次'] == m['批次'] == str(phase)
                        and a['判据版本'] == b['判据版本']
                        and a['得分'] == m['SELF'] == b['原版得分']
                        and b['优化版初评'] == m['优化版初评'] and b['复核备注'] == m['复核备注']
                        and str(raw['model_calls']) == m['模型调用'] and b['程序核验'] == m['程序核验']):
                    raise ValueError(f'{qid} 题干、原答或评分不一致。')
                answers[qid] = json.dumps(dict(before=a['原答全文'], after=raw['reply'],
                    why=a['判分依据'], reason=b['初评理由'], rule=b['判据版本']), ensure_ascii=False)
    if len(locks) != 1:
        raise ValueError('两批复测程序锁不一致。')
    directory = workspace / 'retest_snapshot'
    directory.mkdir(parents=True, exist_ok=True)
    for qid, text in answers.items():
        (directory / (qid + '.json')).write_text(text, encoding='utf8', newline='\n')
    info = dict(baseline=baseline_id, retest=retest_id, version_lock=locks.pop(),
                scores=fingerprint(scores.read_text('utf-8-sig')),
                bank=fingerprint((ROOT / 'bank_v4.json').read_text('utf-8-sig')),
                evidence={q: fingerprint(t) for q,t in answers.items()})
    (ROOT / 'docs/retest_snapshot.json').write_text(json.dumps(info, indent=2)+'\n', encoding='utf8', newline='\n')


if __name__ == '__main__':
    import argparse
    import os
    cli = argparse.ArgumentParser(description='从原始评分表和双批复测包核对并生成平台档案')
    cli.add_argument('original', type=Path)
    cli.add_argument('retest', type=Path)
    cli.add_argument('baseline_id')
    cli.add_argument('retest_id')
    args = cli.parse_args()
    publish(args.original, args.retest, Path(os.getenv('FIN_WORKSPACE', ROOT/'local_workspace')),
            args.baseline_id, args.retest_id)
