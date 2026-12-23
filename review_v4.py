"""Local review workspace. Never imported by the formal runner or agent."""
import csv
import hashlib
import io
import json
import re
import secrets
import sqlite3
import threading
import math
import statistics
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

from course_v4 import BANK
from records_v4 import FIELDS, OWNERS

ITEMS = ('结果', '方法', '证据', '解读', '表述')
STATUSES = ('待测', '完成', '运行失败', '待复核')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def phase_tasks(phase):
    if phase not in (1, 2):
        raise ValueError('请选择具体批次')
    return [t for t in BANK.values() if t['phase'] == phase]


def serialized(method):
    @wraps(method)
    def invoke(self, *args, **kwargs):
        with self.operation_lock:
            return method(self, *args, **kwargs)
    return invoke


def inspect_returns(phase, files, include_pending=False):
    """Validate each supplied handover independently, retaining row diagnostics."""
    tasks = {t['qid']: t for t in phase_tasks(phase)}
    records, issues, systems = [], [], []
    for system, owner in OWNERS.items():
        name = f'{owner}_{system}.csv'
        if name not in files:
            continue
        systems.append(system)
        reader = csv.DictReader(io.StringIO(files[name].lstrip('\ufeff')))
        if reader.fieldnames != FIELDS:
            issues.append(f'{name} 表头不一致')
            continue
        seen, runs = set(), set()
        for line, row in enumerate(reader, 2):
            qid = row.get('qid', '')
            try:
                if None in row or None in row.values() or qid not in tasks:
                    raise ValueError('列数或题号错误')
                if qid in seen or (row['run_id'] and row['run_id'] in runs):
                    raise ValueError('重复题号或记录编号')
                seen.add(qid)
                if row['run_id']:
                    runs.add(row['run_id'])
                task = tasks[qid]
                expected = f'{system}/{qid}.' + ('json' if system == 'SELF' else 'txt')
                if (row['system'], row['owner'], row['version'], row['phase'], row['files']) != (
                        system, owner, 'V4', str(phase), '+'.join(task['files'])):
                    raise ValueError('分工、版本、附件或原答路径不符')
                status = row['status']
                if status not in STATUSES or row['score'] not in ('', '0', '1'):
                    raise ValueError('状态或分数非法')
                if status == '待测':
                    if row['answer_path'] not in ('', expected) or row['score'] or files.get(expected, '').strip():
                        raise ValueError('待测项存在评分或非空原答')
                    if include_pending:
                        records.append(dict(qid=qid, system=system, row=row, raw=''))
                    continue
                if row['answer_path'] != expected:
                    raise ValueError(f'原答路径应为 {expected}')
                if not row['model'].strip() or not row['run_id'].strip():
                    raise ValueError('缺少模型或记录编号')
                raw = files.get(expected, '')
                if not raw.strip():
                    raise ValueError(f'缺少或为空：{expected}')
                if system == 'SELF':
                    obj = json.loads(raw.lstrip('\ufeff'))
                    if not isinstance(obj, dict) or any(obj.get(k) != v for k, v in {
                        'qid': qid, 'phase': phase, 'question': task['question'], 'system': system,
                        'owner': owner, 'version': 'V4', 'model': row['model'], 'status': status}.items()):
                        raise ValueError('SELF JSON 与记录表或原题不一致')
                    if not isinstance(obj.get('reply'), str) or not obj['reply'].strip():
                        raise ValueError('SELF JSON 缺少回复或故障证据')
                if row['score'] and (status == '待复核' or (status == '运行失败' and row['score'] == '1') or
                                     (row['score'] == '0' and not row['reason'].strip())):
                    raise ValueError('原表分数与状态不一致')
                # Source scores are retained as evidence but never used for formal scoring.
                ident = hashlib.sha256(encode([row, raw]).encode()).hexdigest()
                records.append(dict(qid=qid, system=system, row=row, raw=raw, digest=ident))
            except (ValueError, TypeError) as exc:
                issues.append(f'{name} 第 {line} 行 · {qid} · {exc}')
        for qid in tasks.keys() - seen:
            issues.append(f'{name} 缺少题目行 {qid}')
    if not systems:
        issues.append('未找到 A_SELF.csv、B_BASE1.csv 或 D_BASE2.csv')
    # Duplicate rows must never be partially accepted, even when the first was valid.
    return records, issues, systems


class ReviewStore:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.previews = {}
        self.operation_lock = threading.RLock()
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS returns (id TEXT PRIMARY KEY, phase INTEGER, qid TEXT,
                    system TEXT, digest TEXT, row TEXT, raw TEXT, active INTEGER, imported TEXT,
                    UNIQUE(phase,qid,system,digest));
                CREATE UNIQUE INDEX IF NOT EXISTS active_return ON returns(phase,qid,system) WHERE active=1;
                CREATE TABLE IF NOT EXISTS rules (qid TEXT, version INTEGER, reference TEXT, criteria TEXT,
                    reviewer TEXT, created TEXT, PRIMARY KEY(qid,version));
                CREATE TABLE IF NOT EXISTS rule_drafts (qid TEXT PRIMARY KEY, reference TEXT, criteria TEXT, created TEXT);
                CREATE TABLE IF NOT EXISTS grades (id TEXT, revision INTEGER, rule INTEGER, state TEXT,
                    score INTEGER, detail TEXT, created TEXT, PRIMARY KEY(id,revision));
                CREATE TABLE IF NOT EXISTS changes (phase INTEGER, qid TEXT, system TEXT, previous TEXT,
                    replacement TEXT, reason TEXT, created TEXT);
            ''')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.root / 'review.sqlite3', timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @serialized
    def preview(self, phase, files):
        records, issues, systems = inspect_returns(phase, files)
        conflicts = []
        with self.db() as db:
            for r in records:
                old = db.execute('SELECT digest,row FROM returns WHERE phase=? AND qid=? AND system=? AND active=1',
                                 (phase, r['qid'], r['system'])).fetchone()
                r['previous'] = old['digest'] if old else None
                if old and old['digest'] != r['digest']:
                    conflicts.append(dict(qid=r['qid'], system=r['system'], old=old['digest'], new=r['digest'],
                                          old_status=json.loads(old['row'])['status'], new_status=r['row']['status']))
        token = secrets.token_urlsafe(24)
        if len(self.previews) >= 8:
            self.previews.pop(next(iter(self.previews)))
        self.previews[token] = (phase, records, issues)
        return dict(token=token, systems=systems, valid=len(records), issues=issues, conflicts=conflicts,
                    duplicates=sum(r['digest'] == r['previous'] for r in records))

    @serialized
    def confirm(self, token, resolutions=None):
        preview = self.previews.get(token)
        if preview is None:
            raise ValueError('预检已失效，请重新选择文件')
        phase, records, issues = preview
        if issues:
            raise ValueError('请修正回传文件问题后重新预检')
        resolutions = resolutions or {}
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for r in records:
                old = db.execute('SELECT id,digest FROM returns WHERE phase=? AND qid=? AND system=? AND active=1',
                                 (phase, r['qid'], r['system'])).fetchone()
                if old and old['digest'] == r['digest']:
                    continue
                if (old['digest'] if old else None) != r['previous']:
                    raise ValueError('原件状态已变化，请重新预检')
                if old:
                    decision = resolutions.get(r['system'] + '/' + r['qid'], {})
                    if decision.get('choice') == 'keep':
                        continue
                    reason = str(decision.get('reason', '')).strip()
                    if decision.get('choice') != 'replace' or not reason:
                        raise ValueError('请选择冲突版本并填写更换依据')
                    db.execute('UPDATE returns SET active=0 WHERE id=?', (old['id'],))
                    db.execute('INSERT INTO changes VALUES (?,?,?,?,?,?,?)',
                               (phase, r['qid'], r['system'], old['digest'], r['digest'], reason, now()))
                existing = db.execute('SELECT id FROM returns WHERE phase=? AND qid=? AND system=? AND digest=?',
                                      (phase, r['qid'], r['system'], r['digest'])).fetchone()
                if existing:
                    db.execute('UPDATE returns SET active=1 WHERE id=?', (existing['id'],))
                else:
                    db.execute('INSERT INTO returns VALUES (?,?,?,?,?,?,?,?,?)',
                               (secrets.token_hex(16), phase, r['qid'], r['system'], r['digest'],
                                encode(r['row']), r['raw'], 1, now()))
        self.previews.pop(token, None)
        return self.progress(phase)

    def _rows(self, db, phase):
        return db.execute('''SELECT r.*,g.revision,g.rule,g.state,g.score,g.detail,
            (SELECT MAX(version) FROM rules WHERE qid=r.qid) AS current_rule
            FROM returns r LEFT JOIN grades g ON g.id=r.id AND g.revision=(SELECT MAX(revision) FROM grades WHERE id=r.id)
            WHERE r.phase=? AND r.active=1 ORDER BY r.id''', (phase,)).fetchall()

    @staticmethod
    def _final(row):
        return row['state'] == '定稿' and row['rule'] == row['current_rule']

    @serialized
    def progress(self, phase):
        tasks = phase_tasks(phase)
        with self.db() as db:
            rows = self._rows(db, phase)
        lookup = {(r['qid'], r['system']): r for r in rows}
        reveal = len(rows) == 150 and all(self._final(r) for r in rows)
        systems = []
        for system, owner in OWNERS.items():
            entries = [r for r in rows if r['system'] == system]
            final = [r for r in entries if self._final(r)]
            systems.append(dict(system=system, owner=owner, expected=50, recorded=len(entries),
                                failures=sum(json.loads(r['row'])['status'] == '运行失败' for r in entries),
                                graded=len(final), correct=sum(r['score'] for r in final) if reveal else None))
        matrix = []
        for t in tasks:
            cells = {}
            for system in OWNERS:
                r = lookup.get((t['qid'], system))
                cells[system] = dict(received=bool(r), status=json.loads(r['row'])['status'] if r else '待收')
                if reveal:
                    cells[system]['score'] = r['score']
            graded = sum(self._final(lookup[t['qid'], s]) for s in OWNERS if (t['qid'], s) in lookup)
            matrix.append(dict(qid=t['qid'], skill=t['skill'], module=t['module'], attached=bool(t['files']),
                               cells=cells, graded=graded))
        return dict(phase=phase, systems=systems, matrix=matrix, reveal=reveal,
                    recorded=len(rows), graded=sum(self._final(r) for r in rows),
                    disputes=sum(r['state'] == '待复核' and r['rule'] == r['current_rule'] for r in rows),
                    common=sum(x['graded'] == 3 for x in matrix))

    @serialized
    def rules(self, phase):
        with self.db() as db:
            rows = db.execute('SELECT * FROM rules r WHERE version=(SELECT MAX(version) FROM rules WHERE qid=r.qid)').fetchall()
        return {r['qid']: {**dict(r), 'criteria': json.loads(r['criteria'])} for r in rows if BANK[r['qid']]['phase'] == phase}

    @serialized
    def drafts(self, phase):
        phase_tasks(phase)
        with self.db() as db:
            rows = db.execute('SELECT * FROM rule_drafts').fetchall()
        return {r['qid']: dict(reference=r['reference'], criteria=json.loads(r['criteria']))
                for r in rows if BANK[r['qid']]['phase'] == phase}

    @serialized
    def save_drafts(self, drafts):
        with self.db() as db:
            for qid, draft in drafts.items():
                if qid not in BANK or not isinstance(draft.get('reference'), str) or not draft['reference'].strip():
                    raise ValueError('参考稿包含未知题号或空参考答案')
                criteria = draft.get('criteria', {})
                if not set(criteria) <= set(ITEMS) or not all(isinstance(v,str) for v in criteria.values()):
                    raise ValueError('参考判据草案格式错误')
                # A fresh source draft never overwrites an already curated draft or confirmed version.
                db.execute('INSERT OR IGNORE INTO rule_drafts VALUES (?,?,?,?)',
                           (qid, draft['reference'], encode(criteria), now()))
        return dict(imported=len(drafts))

    @serialized
    def save_rule(self, qid, reference, criteria, reviewer, version):
        if qid not in BANK or not reference.strip() or not reviewer.strip():
            raise ValueError('需要题号、已核对的参考依据和确认人')
        if set(criteria) != set(ITEMS) or not all(isinstance(v, str) for v in criteria.values()) or not any(v.strip() for v in criteria.values()):
            raise ValueError('逐项设置五项判据，空项表示事先确认不适用')
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            current = db.execute('SELECT COALESCE(MAX(version),0) FROM rules WHERE qid=?', (qid,)).fetchone()[0]
            if current != version:
                raise ValueError('规则版本已变化，请刷新')
            db.execute('INSERT INTO rules VALUES (?,?,?,?,?,?)', (qid, current+1, reference, encode(criteria), reviewer, now()))
        return self.rules(BANK[qid]['phase'])[qid]

    @serialized
    def next_review(self, phase, qid=None, dispute=False, slot=None):
        with self.db() as db:
            rows = self._rows(db, phase)
            if len(rows) != 150:
                raise ValueError('须先收齐 150 份有效原答或故障证据')
            if slot is not None:
                if qid not in BANK or slot not in (0,1,2):
                    raise ValueError('请选择同题匿名答卷甲、乙或丙')
                candidates = sorted((r for r in rows if r['qid'] == qid), key=lambda r:r['id'])[slot:slot+1]
            else:
                candidates = [r for r in rows if (not qid or r['qid'] == qid) and
                              ((r['state'] == '待复核' and r['rule'] == r['current_rule']) if dispute else
                               not self._final(r) and (r['state'] != '待复核' or r['rule'] != r['current_rule']))]
            if not candidates:
                return None
            candidates.sort(key=lambda r: (int(r['qid'][1:]), r['id']))
            r = candidates[0]
            peers = sorted(x['id'] for x in rows if x['qid'] == r['qid'])
            rule = self.rules(phase).get(r['qid'])
            row = json.loads(r['row'])
            raw = json.loads(r['raw'])['reply'] if r['system'] == 'SELF' else r['raw']
            # Only the answer body is passed to the review UI. Flag self-identification for manual attention.
            identity = bool(re.search(r'FinMetrics|WorkBuddy|TRAE|DeepSeek|BASE[12]|SELF', raw, re.I))
            raw = re.sub(r'(?i)FinMetrics|WorkBuddy|TRAE|DeepSeek|BASE[12]|SELF', '[匿名]', raw)
            raw = re.sub(r'(?i)(?:[A-Z]:[\\/]|/Users/|/home/)[^\s<>"\']+', '[本地路径]', raw)
            detail = json.loads(r['detail']) if r['detail'] and r['rule'] == r['current_rule'] else {}
            return dict(id=r['id'], task=BANK[r['qid']], anonymous='甲乙丙'[peers.index(r['id'])], answer=raw,
                        identity_warning=identity, run_status=row['status'], rule=rule, revision=r['revision'] or 0,
                        state=r['state'] if detail else '未判', detail=detail)

    @serialized
    def save_review(self, ident, body):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM returns WHERE id=? AND active=1', (ident,)).fetchone()
            if not row or len(self._rows(db, row['phase'])) != 150:
                raise ValueError('原件已变更或回传尚未收齐')
            current = next(r for r in self._rows(db, row['phase']) if r['id'] == ident)
            rule = db.execute('SELECT * FROM rules WHERE qid=? ORDER BY version DESC LIMIT 1', (row['qid'],)).fetchone()
            if not rule or body.get('rule') != rule['version'] or body.get('revision') != (current['revision'] or 0):
                raise ValueError('规则或草稿版本已变化，请重新打开')
            criteria = json.loads(rule['criteria'])
            checks = body.get('checks', {})
            state = body.get('state')
            reason = str(body.get('reason', '')).strip()
            reviewer = str(body.get('reviewer', '')).strip()
            evidence = str(body.get('evidence', '')).strip()
            if set(checks) != set(ITEMS) or any(checks[k] not in (('通过', '未通过', '待核查') if criteria[k].strip() else ('不适用',)) for k in ITEMS):
                raise ValueError('五项判断与已确认适用项不一致')
            if state not in ('草稿', '待复核', '定稿') or not reviewer:
                raise ValueError('请选择状态并填写评审人')
            score = None
            if state == '定稿':
                if '待核查' in checks.values() or json.loads(row['row'])['status'] == '待复核':
                    raise ValueError('待核查项或待核查原答不能定稿')
                score = int('未通过' not in checks.values())
                if not score and not reason:
                    raise ValueError('失分必须说明理由')
                if score and json.loads(row['row'])['status'] == '运行失败':
                    raise ValueError('执行失败不能判为正确')
                if not evidence:
                    raise ValueError('请保存可核查的原答证据')
            if current['state'] == '定稿' and not reason:
                raise ValueError('修改既有定稿须填写改分或复核原因')
            detail = dict(checks=checks, reason=reason, evidence=evidence, reviewer=reviewer)
            db.execute('INSERT INTO grades VALUES (?,?,?,?,?,?,?)',
                       (ident, (current['revision'] or 0)+1, rule['version'], state, score, encode(detail), now()))
        return dict(state=state, score=score)

    @serialized
    def comparison(self, phase):
        progress = self.progress(phase)
        if not progress['reveal']:
            return dict(**progress, modules=[], divergence=None, answers={})
        modules = []
        groups = {t['module'] for t in phase_tasks(phase)}
        for label in sorted(groups) + ['附表', '无附件']:
            rows = [r for r in progress['matrix'] if r['module'] == label or
                    (label == '附表' and r['attached']) or (label == '无附件' and not r['attached'])]
            modules.append(dict(label=label, total=len(rows), correct={s: sum(r['cells'][s]['score'] for r in rows) for s in OWNERS}))
        divergence = sum(len({c['score'] for c in r['cells'].values()}) > 1 for r in progress['matrix'])
        with self.db() as db:
            rows = self._rows(db, phase)
        answers = {}
        for r in rows:
            answers.setdefault(r['qid'], {})[r['system']] = dict(score=r['score'], detail=json.loads(r['detail']),
                answer=json.loads(r['raw'])['reply'] if r['system'] == 'SELF' else r['raw'])
        dimensions, efficiency = [], []
        for system in OWNERS:
            details = [a[system]['detail']['checks'] for a in answers.values()]
            dimensions.append(dict(system=system, items={item:dict(failed=sum(d[item]=='未通过' for d in details),
                applicable=sum(d[item]!='不适用' for d in details)) for item in ITEMS}))
            seconds, tokens = [], []
            for r in rows:
                if r['system'] != system or json.loads(r['row'])['status']!='完成':
                    continue
                data = json.loads(r['row'])
                for key, values in (('seconds',seconds),('tokens',tokens)):
                    try:
                        value=float(data[key])
                        if math.isfinite(value) and value>=0:
                            values.append(value)
                    except (TypeError, ValueError):
                        pass
            efficiency.append(dict(system=system, seconds_n=len(seconds), seconds_median=statistics.median(seconds) if seconds else None,
                                   tokens_n=len(tokens), tokens_median=statistics.median(tokens) if tokens else None))
        return dict(**progress, modules=modules, divergence=divergence, answers=answers, rules=self.rules(phase),
                    dimensions=dimensions, efficiency=efficiency)

    @serialized
    def export(self, phase, formal=False):
        progress = self.progress(phase)
        if formal and not progress['reveal']:
            raise ValueError('整批 150 份定稿后才能导出正式版')
        if not progress['reveal']:
            return dict(filename=f'V4-P{phase}-回收进度.json', content=encode(progress))
        with self.db() as db:
            rows = self._rows(db, phase)
            history = [dict(r) for r in db.execute('SELECT g.* FROM grades g JOIN returns r ON r.id=g.id WHERE r.phase=?', (phase,))]
            versions = [dict(r) for r in db.execute('SELECT * FROM returns WHERE phase=?', (phase,))]
            changes = [dict(r) for r in db.execute('SELECT * FROM changes WHERE phase=?', (phase,))]
            rule_versions = [dict(r) for r in db.execute('SELECT * FROM rules') if BANK[r['qid']]['phase']==phase]
        files = {}
        for system, owner in OWNERS.items():
            stream = io.StringIO()
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            for r in rows:
                if r['system'] == system:
                    row = json.loads(r['row'])
                    row.update(score=str(r['score']), reason=json.loads(r['detail'])['reason'])
                    writer.writerow({k: "'"+v if v.lstrip().startswith(('=', '+', '-', '@')) else v for k,v in row.items()})
            files[f'{owner}_{system}.csv'] = '\ufeff' + stream.getvalue()
        comparison = self.comparison(phase)
        lines = [f'# V4 第 {phase} 批课程逐题报告', '']
        for t in phase_tasks(phase):
            qid = t['qid']
            lines += [f'## {qid} {t["skill"]}', '### A 段 题目和标准答案', t['question'], comparison['rules'][qid]['reference']]
            for system in ('BASE1','BASE2','SELF'):
                a = comparison['answers'][qid][system]
                lines += [f'### {"C" if system=="SELF" else "B"} 段 {system} · {a["score"]} 分', a['answer'], encode(a['detail'])]
        files['课程逐题报告.md'] = '\n\n'.join(lines)
        files['评分明细及版本.json'] = encode(dict(history=history, returns=versions, changes=changes, rules=rule_versions))
        files['汇报数据.json'] = encode({k:v for k,v in comparison.items() if k not in ('answers','rules')})
        snapshot = f'P{phase}-{secrets.token_hex(8)}'
        if formal:
            folder = self.root/'exports'/snapshot
            pending = folder.with_suffix('.tmp')
            pending.mkdir(parents=True)
            for name, content in files.items():
                (pending/name).write_text(content, encoding='utf8', newline='')
            pending.rename(folder)
        return dict(files=files, snapshot=snapshot if formal else None)
