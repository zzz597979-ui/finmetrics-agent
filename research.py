"""Persistent local research conversations, separate from benchmark records."""
import base64
import hashlib
import io
import json
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from data_plans import data_plan
from task_plans import paired_slopes
from answer_checks import serial_mean
from agent import exact_answer, dump, offline, run, summarize, comparison_values, summarize_comparisons
from course_v4 import DICT, dictionary, execute
from checks import validate
from metrics import ROOT, tables, load


class Research:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.path = self.root / 'workspace.json'

    def read(self):
        return json.loads(self.path.read_text('utf8')) if self.path.exists() else {'conversations': [], 'datasets': []}

    def write(self, state):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(dump(state), encoding='utf8')
        tmp.replace(self.path)

    def listing(self):
        with self.lock:
            state = self.read()
        course = [dict(id='course:'+n, name=n, source='课程数据', notes=DICT.get(n, {}).get('notes',''),
                       available=n in tables()) for n in DICT]
        return dict(**state, course=course)

    def conversation(self, ident, body):
        with self.lock:
            state = self.read()
            if ident:
                item = next(c for c in state['conversations'] if c['id'] == ident)
                for field in ('title', 'draft', 'pinned', 'archived'):
                    if field in body:
                        item[field] = body[field]
                if 'datasets' in body:
                    for data in body['datasets']:
                        self.snapshot(state, data)
                    item['datasets'] = list(dict.fromkeys(body['datasets']))
            else:
                item = dict(id=uuid.uuid4().hex, title='新对话', datasets=[], turns=[], draft='', pinned=False, archived=False)
                state['conversations'].insert(0, item)
                if 'datasets' in body:
                    for data in body['datasets']:
                        self.snapshot(state, data)
                    item['datasets'] = list(dict.fromkeys(body['datasets']))
            self.write(state)
            return item

    def delete_conversation(self, ident):
        """Only archived conversations may be deleted; referenced datasets remain available."""
        with self.lock:
            state = self.read()
            item = next((c for c in state['conversations'] if c['id'] == ident), None)
            if item is None:
                raise ValueError('对话不存在')
            if not item['archived']:
                raise ValueError('请先归档对话，再删除')
            state['conversations'].remove(item)
            self.write(state)
            return {'deleted': ident}

    def snapshot(self, state, ident):
        if ident.startswith('course:'):
            name = ident.removeprefix('course:')
            if name not in DICT or name not in tables():
                raise ValueError('课程数据缺失或未授权')
            path = tables()[name]
            dictionary({name:path})
            return path
        item = next((d for d in state['datasets'] if d['id'] == ident), None)
        if not item:
            raise ValueError('数据版本不存在')
        path = self.root / (ident + '.csv')
        if not path.is_file():
            raise ValueError('本地数据副本已丢失，请重新导入')
        return path

    def import_data(self, body):
        name = str(body['name'])
        if Path(name).name != name or '/' in name or '\\' in name:
            raise ValueError('文件名非法')
        raw = base64.b64decode(body['content'], validate=True)
        if not raw or len(raw) > 15_000_000:
            raise ValueError('文件为空或超过 15 MB')
        stream = io.BytesIO(raw)
        suffix = Path(name).suffix.lower()
        if suffix == '.xlsx':
            with pd.ExcelFile(stream, engine='openpyxl') as book:
                if not body.get('sheet') and len(book.sheet_names) > 1:
                    return dict(sheets=book.sheet_names)
                sheet = body.get('sheet') or book.sheet_names[0]
                frame = pd.read_excel(book, sheet_name=sheet, nrows=100001)
        elif suffix == '.csv':
            for encoding in ('utf-8-sig','gb18030'):
                try:
                    frame = pd.read_csv(io.BytesIO(raw), encoding=encoding, nrows=100001)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                raise ValueError('无法识别 CSV 编码')
            sheet = ''
        else:
            raise ValueError('仅支持 CSV 与 XLSX')
        if frame.empty or len(frame) > 100000 or len(frame.columns)>200 or frame.memory_usage(deep=True).sum()>80_000_000:
            raise ValueError('表为空或超过 100,000 行、200 列或 80 MB 解析限制')
        content = frame.to_csv(index=False).encode('utf8')
        if len(content)>15_000_000:
            raise ValueError('解析后的 CSV 超过 15 MB')
        info = dict(id=hashlib.sha256(name.encode()+sheet.encode()+content).hexdigest(), name=name,
                    source='本地导入', sheet=sheet, version=hashlib.sha256(content).hexdigest(), available=True)
        with self.lock:
            state = self.read()
            if not any(d['id'] == info['id'] for d in state['datasets']):
                (self.root/(info['id']+'.csv')).write_bytes(content)
                state['datasets'].append(info)
                self.write(state)
        return info

    def detail(self, ident):
        with self.lock:
            state = self.read()
            path = self.snapshot(state, ident)
            frame = load(path)
        name = ident.removeprefix('course:') if ident.startswith('course:') else next(d['name'] for d in state['datasets'] if d['id']==ident)
        fields = DICT.get(name, {}).get('fields', {}) if ident.startswith('course:') else {}
        return dict(id=ident, name=name, version=hashlib.sha256(path.read_bytes()).hexdigest(), rows=len(frame),
                    columns=len(frame.columns), duplicates=int(frame.duplicated().sum()),
                    fields=[dict(name=c, type=str(frame[c].dtype), description=fields.get(c,'待补充'),
                                 missing=int(frame[c].isna().sum())) for c in frame],
                    preview=frame.head(20).astype(object).where(pd.notna(frame.head(20)),None).to_dict('records'))

    def turn(self, ident, body):
        question = body['question'].strip()
        if not question:
            raise ValueError('问题不能为空')
        with self.lock:
            state = self.read()
            conversation = next(c for c in state['conversations'] if c['id']==ident)
            ids = conversation['datasets']
            paths = {i:self.snapshot(state,i) for i in ids}
            start = time.perf_counter()
            result = dict(question=question, reply='', steps=[], errors=[], checks=[], model='offline', status='运行失败', tokens=None)
            try:
                if body.get('model','offline') != 'offline':
                    if not body.get('authorize') or any(not i.startswith('course:') for i in ids):
                        raise ValueError('在线分析需要明确授权；自导数据目前仅支持本地试算')
                    names = [p.name for p in paths.values()]
                    query = question + ('\n已授权课程文件：'+', '.join(names) if names else '')
                    result = run(query, allowed=names, live=True, logdir=None)
                    result['question'] = question
                elif not paths and serial_mean(question):
                    result = run(question, allowed=[], live=False)
                else:
                    if len(paths) != 1:
                        raise ValueError('离线自由分析需要一份已选数据和明确的统计方法；概念题请使用已配置的在线模型')
                    data_id, path = next(iter(paths.items()))
                    # The tool file key is the snapshot ID, so same-name imports cannot alias one another.
                    frame = load(path)
                    cols = list(frame.columns)
                    name = path.name if data_id.startswith('course:') else next(d['name'] for d in state['datasets'] if d['id']==data_id)
                    catalog = dictionary({name: path})
                    required = data_plan(question, catalog) or paired_slopes(
                        question, name, catalog[name]['fields'])
                    previous = None
                    for t in reversed(conversation['turns']):
                        if t.get('datasets') == ids and t['result']['status']=='完成':
                            candidates = [json.loads(s['code']) for s in t['result']['steps']]
                            if candidates and candidates[-1]['op']=='ols' and candidates[-1]['y']=='log_wage' and 'educ' in candidates[-1]['x']:
                                previous = candidates[-1]
                                break
                    if required:
                        calls = required
                    elif previous and re.search(r'再加入|另加|增加|加入', question) and ('ability' in question or '能力' in question):
                        if 'ability' not in cols or 'ability' in previous['x']:
                            raise ValueError('能力列不存在或已在基准模型中')
                        call = dict(previous, file=name, x=previous['x']+['ability'])
                        calls = [call]
                        result['parent'] = t['id']
                    elif all(word in question for word in ('工资对数','教育年限','回归','经验','平方','性别','城乡')) and not any(word in question for word in ('能力','ability','不控制','不含')) and all(c in cols for c in ('log_wage','educ','exper','female','urban')):
                        calls = [dict(file=name, op='ols', y='log_wage', x=['educ','exper','exper:exper','female','urban'], se=['HC1'] if 'HC1' in question else ['classic'])]
                    elif '缺失' in question and not any(word in question for word in ('DID','定位','分组','比例','联合','核对','×','固定效应','收益','相邻','连接','匹配','排序')):
                        if any(word in question for word in ('回归','删除','填补','插补','去重')):
                            raise ValueError('请先单独检查缺失，再明确回归或处理方案')
                        calls = [dict(file=name, op='audit', cols=[])]
                        if '均值' in question:
                            targets = [c for c in cols if c in question or (c=='log_wage' and '工资对数' in question)]
                            if not targets:
                                raise ValueError('请指定需要计算均值的字段')
                            calls.append(dict(file=name, op='describe', cols=targets))
                    else:
                        calls = offline(question+' '+name, {name:path},strict=True)
                        if '回归' in question and not any(c['op'] in ('ols','did','raw_did') for c in calls):
                            raise ValueError('请使用明确的回归公式，例如 y ~ x1 + x2，并注明标准误类型')
                    result['checks'] = validate(question,calls,catalog)
                    replies = []
                    fits = []
                    for call in calls:
                        output = execute({name:path}, call)
                        fits.append((call,output))
                        result['steps'].append(dict(code=dump(call), output=dump(output)))
                        if required:
                            continue
                        elif call['op']=='audit' and not any(call.get(k) for k in ('by','cols','keys','right','extreme')):
                            replies.append(f"样本 {output['n']} 行，{len(cols)} 列；缺失单元格 {sum(output['missing'].values())} 个。")
                        else:
                            replies.append(summarize(call,output,question))
                    contrasts = comparison_values(question,fits)
                    if required:
                        answer, evidence = exact_answer(question, fits, contrasts)
                        result['verification'] = dict(status='已核验', evidence=evidence, missing=[])
                        replies.append(answer)
                    elif contrasts:
                        result['comparisons'] = contrasts
                        replies.append(summarize_comparisons(question,contrasts))
                    if result.get('parent'):
                        prior = json.loads(t['result']['steps'][-1]['output'])
                        latest = json.loads(result['steps'][-1]['output'])
                        covariance = next(iter(latest['estimates']))
                        a,b = prior['estimates'][covariance]['educ'],latest['estimates'][covariance]['educ']
                        result['comparison'] = dict(old=a,new=b,old_n=prior['n'],new_n=latest['n'],old_r2=prior['R2'],new_r2=latest['R2'],variable='educ',covariance=covariance)
                        replies.append(f"教育系数由 {a['coef']:.4f} 变为 {b['coef']:.4f}；样本量 {prior['n']} → {latest['n']}。" + (' 样本发生变化，需在共同样本上重新估计。' if prior['n'] != latest['n'] or prior.get('sample_id') != latest.get('sample_id') else '') + ' 该变化本身无法证明因果关系。')
                    result.update(status='完成', reply='\n\n'.join(replies))
            except Exception as exc:
                result.update(reply='运行失败 · '+str(exc), steps=[])
            result['seconds'] = round(time.perf_counter()-start,3)
            turn = dict(id=uuid.uuid4().hex, created_at=datetime.now(timezone.utc).isoformat(), datasets=list(ids), versions={i:hashlib.sha256(p.read_bytes()).hexdigest() for i,p in paths.items()}, result=result)
            conversation['turns'].append(turn)
            conversation['draft'] = ''
            if conversation['title']=='新对话':
                conversation['title'] = question[:28]
            self.write(state)
        return conversation
