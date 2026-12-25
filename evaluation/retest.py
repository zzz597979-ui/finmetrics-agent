"""Read-only exports and independent assessment of a local retest."""
import csv
import io
import json
import zipfile
from threading import Lock

from course_v4 import BANK, ROOT, digest
from run_v4 import formal_progress

_grading = Lock()


def results(phase, review):
    progress = formal_progress(phase, ROOT, retest=True)
    if progress['counts']['完成'] + progress['counts']['运行失败'] != progress['total']:
        raise ValueError('请先完成本批复测并核对异常记录')
    folder = ROOT / 'runs_v4_retest' / str(phase)
    grades = folder / 'independent-review.json'
    saved = json.loads(grades.read_text('utf8')) if grades.exists() else {}
    comparison = review.comparison(phase) if review else {}
    rows = []
    for item in progress['rows']:
        qid = item['qid']
        path = folder / 'SELF' / (qid + '.json')
        answer = json.loads(path.read_text('utf8'))
        rule = comparison.get('rules', {}).get(qid, {})
        original = comparison.get('answers', {}).get(qid, {}).get('SELF', {})
        grade = saved.get(qid, {})
        fingerprint = digest(path)
        if grade.get('digest') != fingerprint or grade.get('rule') != rule.get('version'):
            grade = {}
        failed = item['status'] == '运行失败'
        rows.append(dict(**item, question=BANK[qid]['question'], answer=answer['reply'],
                         reference=rule.get('reference', ''), criteria=rule.get('criteria', {}),
                         previous=original.get('score'), score=0 if failed else grade.get('score'),
                         reason=answer['reply'] if failed else grade.get('reason', ''),
                         note=grade.get('note', ''), version=rule.get('version'), digest=fingerprint))
    return rows


def grade(body, review):
    phase = body['phase']
    if type(phase) is not int or phase not in (1, 2) or type(body['score']) is not int or body['score'] not in (0, 1):
        raise ValueError('请核对批次和分数')
    reason = body['reason'].strip()
    if not reason or len(reason) > 2000:
        raise ValueError('请输入复核说明')
    with _grading:
        rows = results(phase, review)
        row = next((r for r in rows if r['qid'] == body['qid']), None)
        if not row or row['status'] != '完成' or not row['criteria']:
            raise ValueError('仅可评阅已有判据的完整答卷')
        if row['digest'] != body['digest'] or row['version'] != body['version'] or row['score'] != body['previous']:
            raise ValueError('原答或评分已更新，请刷新后重新核对')
        path = ROOT / 'runs_v4_retest' / str(phase) / 'independent-review.json'
        saved = json.loads(path.read_text('utf8')) if path.exists() else {}
        saved[row['qid']] = dict(digest=row['digest'], rule=row['version'], score=body['score'], reason=reason)
        pending = path.with_suffix('.tmp')
        pending.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding='utf8')
        pending.replace(path)
        return {'saved': True}


def report_csv(rows):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['题号', '任务', '运行状态', '原版得分', '复测初评', '判据版本', '复核说明', '备注', '复测原答'])
    for r in rows:
        cells = [r['qid'], r['skill'], r['status'], r['previous'], r['score'], r['version'],
                 r['reason'], r['note'], r['answer']]
        writer.writerow(["'" + cell if isinstance(cell, str) and cell.lstrip().startswith(('=', '+', '-', '@'))
                         else cell for cell in cells])
    return output.getvalue().encode('utf-8-sig')


def archive(phase, rows):
    parent = ROOT / 'runs_v4_retest'
    folder = parent / str(phase)
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(parent/'version.json', 'version.json')
        if (folder/'A_SELF.csv').is_file():
            z.write(folder/'A_SELF.csv', f'{phase}/A_SELF.csv')
        for row in rows:
            filename = f"{phase}/SELF/{row['qid']}.json"
            z.write(parent/filename, filename)
        z.writestr('independent-review.csv', report_csv(rows))
    return output.getvalue()
