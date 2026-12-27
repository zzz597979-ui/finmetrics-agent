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


class ReviewError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def review_selection(phase, qid, slot, dispute):
    if type(phase) is not int or phase not in (1, 2):
        raise ReviewError('invalid_phase', '请选择有效批次')
    if type(dispute) is not bool:
        raise ReviewError('invalid_queue', '请选择有效评审队列')
    if slot is not None and (type(slot) is not int or slot not in (0, 1, 2)):
        raise ReviewError('invalid_slot', '请选择同题匿名答卷甲、乙或丙')
    if qid is None:
        if slot is not None:
            raise ReviewError('missing_qid', f'请先选题号，再查看{"甲乙丙"[slot]}卷')
        return
    if not isinstance(qid, str) or not re.fullmatch(r'Q[1-9]\d*', qid):
        raise ReviewError('invalid_qid', '题号格式错误')
    if qid not in BANK or BANK[qid]['phase'] != phase:
        raise ReviewError('wrong_phase', '该题不在当前批次')
    if slot is not None and dispute:
        raise ReviewError('invalid_queue', '指定查阅请使用匿名答卷浏览')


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
                if row['run_id'].upper().startswith('V4-RETEST-') or '复测' in row['tool_version']:
                    raise ValueError('独立复测记录不能导入正式评审')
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
                    if isinstance(obj, dict) and obj.get('experiment'):
                        raise ValueError('独立复测记录不能导入正式评审')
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
    def __init__(self, root, members_path=None):
        self.root = Path(root)
        self.members_path = Path(members_path) if members_path else self.root / 'local_members.json'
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
            (SELECT MAX(version) FROM rules WHERE qid=r.qid) AS current_rule,
            (SELECT MAX(rowid) FROM changes WHERE phase=r.phase AND qid=r.qid) AS replacement
            FROM returns r LEFT JOIN grades g ON g.id=r.id AND g.revision=(SELECT MAX(revision) FROM grades WHERE id=r.id)
            WHERE r.phase=? AND r.active=1 ORDER BY r.id''', (phase,)).fetchall()

    @staticmethod
    def _final(row):
        return row['state'] == '定稿' and row['rule'] == row['current_rule']

    @classmethod
    def _queue(cls, row):
        if cls._final(row):
            return 'final'
        if row['state'] == '待复核' and row['rule'] == row['current_rule']:
            return 'dispute'
        return 'grade'

    def members(self):
        try:
            names = json.loads(self.members_path.read_text('utf-8-sig'))
        except (OSError, ValueError):
            return {}
        if not isinstance(names, dict):
            return {}
        return {k: v.strip() for k, v in names.items() if k in ('A', 'B', 'C', 'D') and isinstance(v, str) and v.strip()}

    @serialized
    def progress(self, phase, anonymous=False):
        tasks = phase_tasks(phase)
        with self.db() as db:
            rows = self._rows(db, phase)
        return self._progress(phase, tasks, rows, anonymous)

    @serialized
    def summary(self, *, compare=False, anonymous=False):
        # A read-only scope. Keep phase_tasks and all write operations single-batch.
        tasks = sorted(BANK.values(), key=lambda t: int(t['qid'][1:]))
        with self.db() as db:
            db.execute('BEGIN')
            rows = [r for phase in (1, 2) for r in self._rows(db, phase)]
        progress = self._progress(0, tasks, rows, anonymous)
        if not anonymous:
            progress['batches'] = []
            for phase in (1, 2):
                part = self._progress(phase, phase_tasks(phase), [r for r in rows if r['phase']==phase], False)
                progress['batches'].append({key: part[key] for key in
                    ('phase', 'recorded', 'graded', 'common', 'disputes', 'reveal')})
        if not compare:
            return progress
        if anonymous or not progress['reveal']:
            return dict(**progress, modules=[], answers={})
        return self._comparison(progress, rows, {**self.rules(1), **self.rules(2)})

    def _progress(self, phase, tasks, rows, anonymous):
        expected = len(tasks) * len(OWNERS)
        lookup = {(r['qid'], r['system']): r for r in rows}
        reveal = len(rows) == expected and all(self._final(r) for r in rows)
        systems = []
        for system, owner in OWNERS.items():
            entries = [r for r in rows if r['system'] == system]
            final = [r for r in entries if self._final(r)]
            systems.append(dict(system=system, owner=owner, expected=len(tasks), recorded=len(entries),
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
            matrix.append(dict(qid=t['qid'], phase=t['phase'], skill=t['skill'], module=t['module'], attached=bool(t['files']),
                               cells=cells, graded=graded))
        queues = [self._queue(r) for r in rows]
        divergence = sum(len({c['score'] for c in item['cells'].values()}) > 1 for item in matrix) if reveal else None
        if anonymous:
            systems = []
            matrix = [dict(qid=item['qid'], skill=item['skill'], graded=item['graded']) for item in matrix]
        return dict(phase=phase, systems=systems, matrix=matrix, reveal=reveal, divergence=divergence,
                    missing=expected-len(rows), pending_grade=queues.count('grade'),
                    pending_dispute=queues.count('dispute'),
                    outdated=sum(r['rule'] is not None and r['rule'] != r['current_rule'] for r in rows),
                    recorded=len(rows), graded=sum(self._final(r) for r in rows),
                    disputes=queues.count('dispute'),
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
    def rule_view(self, phase, anonymous=False):
        rules = self.rules(phase)
        progress = self.progress(phase, anonymous=True)
        for rule in rules.values():
            rule.pop('reviewer', None)
        return dict(rules=rules, drafts=self.drafts(phase), progress=progress,
                    confirmer='' if anonymous else self.members().get('C', ''))

    @serialized
    def save_drafts(self, drafts, phase=None):
        if phase is not None:
            phase_tasks(phase)
            if not isinstance(drafts, dict) or any(qid not in BANK or BANK[qid]['phase'] != phase for qid in drafts):
                raise ValueError('参考稿包含其他批次或未知题号')
        imported = 0
        with self.db() as db:
            for qid, draft in drafts.items():
                if qid not in BANK or not isinstance(draft.get('reference'), str) or not draft['reference'].strip():
                    raise ValueError('参考稿包含未知题号或空参考答案')
                criteria = draft.get('criteria', {})
                if not set(criteria) <= set(ITEMS) or not all(isinstance(v,str) for v in criteria.values()):
                    raise ValueError('参考判据草案格式错误')
                # A fresh source draft never overwrites an already curated draft or confirmed version.
                if db.execute('SELECT 1 FROM rules WHERE qid=?', (qid,)).fetchone():
                    continue
                imported += db.execute('INSERT OR IGNORE INTO rule_drafts VALUES (?,?,?,?)',
                                       (qid, draft['reference'], encode(criteria), now())).rowcount
        return dict(imported=imported, skipped=len(drafts)-imported)

    @serialized
    def save_rule(self, qid, reference, criteria, reviewer, version, *, impact=None):
        if not isinstance(reference, str) or not isinstance(reviewer, str) or not isinstance(criteria, dict):
            raise ValueError('判据格式错误')
        if type(version) is not int or version < 0:
            raise ValueError('版本格式错误')
        reference = reference.strip()
        reviewer = reviewer.strip()
        if qid not in BANK or not reference.strip() or not reviewer.strip():
            raise ValueError('需要题号、已核对的参考依据和确认人')
        if set(criteria) != set(ITEMS) or not all(isinstance(v, str) for v in criteria.values()) or not any(v.strip() for v in criteria.values()):
            raise ValueError('逐项设置五项判据，空项表示事先确认不适用')
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            latest = db.execute('SELECT * FROM rules WHERE qid=? ORDER BY version DESC LIMIT 1', (qid,)).fetchone()
            current = latest['version'] if latest else 0
            if current != version:
                raise ReviewError('stale_rule', '规则已更新，请对照最新版本')
            if latest and latest['reference'] == reference and json.loads(latest['criteria']) == criteria:
                raise ValueError('判据内容没有变化，无需创建新版本')
            if impact is not None:
                rows = self._rows(db, BANK[qid]['phase'])
                graded = sum(self._final(row) for row in rows if row['qid'] == qid)
                total = sum(self._final(row) for row in rows)
                if impact != dict(graded=graded, total=total):
                    raise ReviewError('stale_rule', '定稿数量已变化，请重新核对影响范围')
            db.execute('INSERT INTO rules VALUES (?,?,?,?,?,?)', (qid, current+1, reference, encode(criteria), reviewer, now()))
        return self.rules(BANK[qid]['phase'])[qid]

    @serialized
    def confirm_rule(self, body):
        confirmer = self.members().get('C')
        if not confirmer:
            raise ValueError('确认人配置未就绪，请检查组内成员设置')
        if body.get('reviewer') != confirmer:
            raise ReviewError('stale_rule', '确认人已变化，请重新核对')
        if body.get('confirmed') is not True or not isinstance(body.get('impact'), dict):
            raise ValueError('请先预览并确认判据及影响范围')
        qid = body['qid']
        if qid not in BANK or body.get('phase') != BANK[qid]['phase']:
            raise ValueError('该题不在当前批次')
        return self.save_rule(qid, body['reference'], body['criteria'], confirmer, body['version'],
                              impact=body['impact'])

    @serialized
    def next_review(self, phase, qid=None, dispute=False, slot=None):
        review_selection(phase, qid, slot, dispute)
        rows = self._ordered_reviews(phase)
        if slot is not None:
            return self._view(rows, qid, slot)
        queue = 'dispute' if dispute else 'grade'
        for index, row in enumerate(rows):
            if (not qid or row['qid'] == qid) and self._queue(row) == queue:
                return self._anonymous(rows, index)
        return None

    def _ordered_reviews(self, phase):
        with self.db() as db:
            rows = self._rows(db, phase)
        if len(rows) != 150:
            raise ReviewError('incomplete', '须先收齐 150 份有效原答或故障证据')
        return sorted(rows, key=lambda r: (int(r['qid'][1:]), r['id']))

    @serialized
    def view_review(self, phase, qid, slot, cursor=None):
        review_selection(phase, qid, slot, False)
        if slot is None:
            raise ReviewError('missing_slot', '请指定甲、乙或丙卷')
        return self._view(self._ordered_reviews(phase), qid, slot, cursor)

    def _view(self, rows, qid, slot, cursor=None):
        index = next(i for i, row in enumerate(rows) if row['qid'] == qid) + slot
        if cursor is not None and cursor != self._cursor(rows[index]):
            raise ReviewError('stale_cursor', '原答或评审版本已变更，请重新定位')
        return self._anonymous(rows, index)

    @staticmethod
    def _cursor(row):
        return f"{row['id']}.{row['revision'] or 0}.{row['current_rule'] or 0}.{row['replacement'] or 0}"

    def _redact(self, text):
        names = '|'.join(re.escape(v) for v in self.members().values())
        pattern = r'FinMetrics|WorkBuddy|TRAE|DeepSeek|BASE[12]|SELF|V4-(?:RETEST-)?P\d+-\S+'
        pattern += r'|(?:A_SELF|B_BASE1|D_BASE2)\.csv|(?:SELF|BASE[12])[/\\]Q\d+\.(?:json|txt)'
        pattern += r'|(?:负责人|答题人|测试人|成员|署名|系统)\s*[：:·]?\s*[ABCD]\b'
        if names:
            pattern += '|' + names
        text = re.sub(r'(?i)(?:[A-Z]:[\\/]|/Users/|/home/)[^\s<>"\']+', '[本地路径]', text)
        return re.sub(pattern, '[匿名]', text, flags=re.I)

    def _anonymous(self, rows, index):
        row = rows[index]
        task = BANK[row['qid']]
        rule = self.rules(row['phase']).get(row['qid'])
        if rule:
            rule.pop('reviewer', None)
        raw = json.loads(row['raw'])['reply'] if row['system'] == 'SELF' else row['raw']
        answer = self._redact(raw)
        detail = json.loads(row['detail']) if row['detail'] and row['rule'] == row['current_rule'] else {}
        detail.pop('reviewer', None)
        for field in ('evidence', 'reason', 'review_reason'):
            if field in detail:
                detail[field] = self._redact(detail[field])

        def position(i):
            if 0 <= i < len(rows):
                return dict(qid=rows[i]['qid'], slot=i % 3, cursor=self._cursor(rows[i]))
            return None

        return dict(id=row['id'], task={k: task[k] for k in ('qid', 'question')},
                    anonymous='甲乙丙'[index % 3], answer=answer, identity_warning=raw != answer,
                    outdated=row['rule'] is not None and row['rule'] != row['current_rule'],
                    run_status=json.loads(row['row'])['status'], rule=rule, revision=row['revision'] or 0,
                    state=row['state'] if detail else '未判', detail=detail, position=index+1,
                    total=len(rows), current=position(index), previous=position(index-1), next=position(index+1))

    @serialized
    def save_review(self, ident, body):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM returns WHERE id=? AND active=1', (ident,)).fetchone()
            rows = self._rows(db, row['phase']) if row else []
            if len(rows) != 150:
                raise ReviewError('stale_review', '原件已变更或回传尚未收齐，请重新打开')
            current = next(r for r in rows if r['id'] == ident)
            if 'cursor' in body and body['cursor'] != self._cursor(current):
                raise ReviewError('stale_review', '本题答卷或评审版本已变化，请重新打开')
            rule = db.execute('SELECT * FROM rules WHERE qid=? ORDER BY version DESC LIMIT 1', (row['qid'],)).fetchone()
            if not rule or body.get('rule') != rule['version'] or body.get('revision') != (current['revision'] or 0):
                raise ReviewError('stale_review', '规则或草稿版本已变化，请重新打开')
            criteria = json.loads(rule['criteria'])
            checks = body.get('checks', {})
            state = body.get('state')
            if not isinstance(checks, dict) or not all(isinstance(body.get(k, ''), str) for k in ('evidence', 'reason')):
                raise ValueError('五项判断、证据或理由格式错误')
            reason = body.get('reason', '').strip()
            reviewer = body.get('reviewer')
            reviewer = reviewer.strip() if isinstance(reviewer, str) else ''
            evidence = body.get('evidence', '').strip()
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
            detail = dict(checks=checks, reason=reason, evidence=evidence, reviewer=reviewer)
            previous = json.loads(current['detail']) if current['detail'] and current['rule'] == rule['version'] else {}
            for field in ('reason', 'evidence'):
                if field in previous and detail[field] == self._redact(previous[field]):
                    detail[field] = previous[field]
            if self._final(current):
                review_reason = body.get('review_reason')
                if (body.get('reopen') is not True or not isinstance(review_reason, str)
                        or not review_reason.strip() or review_reason.strip() in
                        (previous.get('reason'), previous.get('review_reason'),
                         self._redact(previous.get('reason', '')), self._redact(previous.get('review_reason', '')))):
                    raise ValueError('修改既有定稿须明确发起复核并填写新理由')
                detail['review_reason'] = review_reason.strip()
            elif previous.get('review_reason'):
                detail['review_reason'] = previous['review_reason']
            db.execute('INSERT INTO grades VALUES (?,?,?,?,?,?,?)',
                       (ident, (current['revision'] or 0)+1, rule['version'], state, score, encode(detail), now()))
        return dict(state=state, score=score)

    @serialized
    def comparison(self, phase):
        progress = self.progress(phase)
        if not progress['reveal']:
            return dict(**progress, modules=[], answers={})
        with self.db() as db:
            rows = self._rows(db, phase)
        return self._comparison(progress, rows, self.rules(phase))

    @staticmethod
    def _comparison(progress, rows, rules):
        modules = []
        groups = {t['module'] for t in progress['matrix']}
        for label in sorted(groups) + ['附表', '无附件']:
            group = [r for r in progress['matrix'] if r['module'] == label or
                    (label == '附表' and r['attached']) or (label == '无附件' and not r['attached'])]
            modules.append(dict(label=label, total=len(group), correct={s: sum(r['cells'][s]['score'] for r in group) for s in OWNERS}))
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
        return dict(**progress, modules=modules, answers=answers, rules=rules,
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
        confirmer = self.members().get('C')
        if confirmer:
            lines.append(f'第 {phase} 批判分依据确认人　{confirmer}')
        for t in phase_tasks(phase):
            qid = t['qid']
            lines += [f'## {qid} {t["skill"]}', '### 题目和标准答案', t['question'], comparison['rules'][qid]['reference']]
            for system in ('BASE1','BASE2','SELF'):
                a = comparison['answers'][qid][system]
                lines += [f'### {system} · {a["score"]} 分', a['answer'], encode(a['detail'])]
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
