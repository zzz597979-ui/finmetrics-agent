from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
import json,webbrowser,sys,mimetypes,os
import local_credential
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
from agent import config,run,dump
from metrics import ROOT,location,tables
from pathlib import Path
from course_v4 import BANK,resolve
from research import Research
from trial_records import trial_records, summary as trial_summary, export_trials
from run_v4 import WebBatch
from review_v4 import ReviewError, review_selection

class Handler(BaseHTTPRequestHandler):
    def batches(self):
        if not hasattr(self.server, 'batches'):
            self.server.batches = WebBatch()
        return self.server.batches


    def reply(self,obj,status=200):
        html=isinstance(obj,bytes)
        blob=obj if html else dump(obj).encode()
        self.send_response(status)
        self.send_header('Content-Type',('text/html' if html else 'application/json')+'; charset=utf-8')
        self.send_header('Content-Length',str(len(blob)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.end_headers()
        self.wfile.write(blob)

    def handle_api(self):
        host='127.0.0.1:'+str(self.server.server_port)
        if self.headers.get('Host')!=host or self.headers.get('Origin','http://'+host)!='http://'+host:
            return self.reply({'error':'拒绝跨域请求'},403)
        u=urlsplit(self.path)
        base,model,_=config()
        default_workspace=getattr(self.server,'default_workspace','review' if self.server.review else 'research')
        workspace_mode=self.headers.get('X-FinMetrics-Workspace',default_workspace)
        if workspace_mode not in ('research','review'):
            return self.reply({'error':'未知工作区'},400)
        reviewer=workspace_mode=='review'
        review_store=self.server.review if reviewer else None
        if reviewer and review_store is None:
            return self.reply({'error':'评审工作区未启用'},403)
        research_store=getattr(self.server,'review_research',self.server.research) if reviewer else self.server.research
        try:
            if self.command=='GET':
                if u.path.startswith('/static/'):
                    file=(ROOT/u.path[1:]).resolve()
                    if file.is_relative_to(ROOT/'static') and file.is_file() and file.suffix in ('.woff2','.js','.css'):
                        self.send_response(200)
                        self.send_header('Content-Type',mimetypes.guess_type(str(file))[0] or 'application/octet-stream')
                        self.send_header('Cache-Control','no-store')
                        self.end_headers();self.wfile.write(file.read_bytes());return
                if u.path=='/api/bank':return self.reply(list(BANK.values()))
                if u.path=='/api/task':return self.reply(resolve(parse_qs(u.query)['qid'][0]))
                if u.path == '/api/retest/published':
                    if not self.headers.get('X-FinMetrics-Workspace'):
                        return self.reply({'error':'请从课程测评查看档案'},403)
                    if reviewer:
                        for phase in (1, 2):
                            progress = review_store.progress(phase, anonymous=True)
                            if progress['recorded'] and not progress['reveal']:
                                return self.reply({'error':'本机还有未揭盲的评审批次，暂不展示复测档案。'},403)
                    from evaluation import published
                    query = parse_qs(u.query, keep_blank_values=True)
                    if 'qid' in query:
                        local = Path(os.environ.get('FIN_WORKSPACE',ROOT/'local_workspace'))
                        return self.reply(published.evidence(query['qid'][0], local))
                    return self.reply(published.overview())
                if u.path in ('/api/retest/results', '/api/retest/zip', '/api/retest/csv'):
                    if reviewer or self.headers.get('X-FinMetrics-Workspace') != 'research':
                        return self.reply({'error':'请在研究工作区查看复测结果'},403)
                    from evaluation import retest
                    phase = int(parse_qs(u.query)['phase'][0])
                    rows = retest.results(phase, self.server.review)
                    kind = u.path.rsplit('/', 1)[-1]
                    if kind == 'results':
                        return self.reply(rows)
                    blob = retest.archive(phase, rows) if kind == 'zip' else retest.report_csv(rows)
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/zip' if kind == 'zip' else 'text/csv; charset=utf-8')
                    self.send_header('Content-Disposition', f'attachment; filename="FinMetrics-retest-P{phase}.{kind}"')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Content-Length', str(len(blob)))
                    self.end_headers()
                    self.wfile.write(blob)
                    return
                if u.path=='/api/formal-progress':
                    if reviewer:return self.reply({'error':'正式运行进度在研究工作区查看'},403)
                    params = parse_qs(u.query)
                    mode = params.get('retest', ['0'])[0]
                    if mode not in ('0','1'):
                        raise ValueError('请选择有效运行类型')
                    data = self.batches().progress(int(params.get('phase',['1'])[0]), mode == '1')
                    data['verified'] = getattr(self.server, 'deepseek_verified', False) and bool(config()[2])
                    data['model'] = data['model'] or model
                    members = self.server.review.members() if self.server.review else {}
                    data['operator'] = members.get('A', '')
                    data['coordinator'] = members.get('C', '')
                    return self.reply(data)
                if u.path=='/api/trials':
                    if reviewer:return self.reply({'error':'试跑记录在研究工作区查看'},403)
                    query=parse_qs(u.query)
                    records=trial_records(research_store,ROOT/'logs'/'preview',int(query.get('phase',['1'])[0]))
                    ident=query.get('id',[None])[0]
                    if ident:
                        record=next((r for r in records if r['id']==ident),None)
                        if record is None:raise ValueError('试跑记录不存在，请刷新列表')
                        return self.reply(record)
                    return self.reply([trial_summary(r) for r in records])
                if u.path=='/':return self.reply((ROOT/'index.html').read_bytes())
                if u.path=='/api/workspace':return self.reply(research_store.listing())
                if u.path=='/api/datasets/detail':return self.reply(research_store.detail(parse_qs(u.query)['id'][0]))
                if u.path=='/api/history':
                    import desk
                    return self.reply([r for r in desk.history() if r['group'] in ('preview','archive')])
                if u.path=='/api/config':return self.reply(dict(model=model if base and not reviewer else '',provider='compatible'))
                if u.path=='/api/models':return self.reply(dict(models=['offline']+([model] if base and model and not reviewer else []),review=reviewer,workspaces=['research','review'] if hasattr(self.server,'review_research') else [workspace_mode]))
                if u.path=='/api/providers/deepseek':
                    enabled=not reviewer
                    configured=enabled and base=='https://api.deepseek.com' and bool(config()[2])
                    return self.reply(dict(enabled=enabled, configured=configured,
                        verified=configured and getattr(self.server,'deepseek_verified',False),
                        remembered=enabled and getattr(self.server,'remembered',False),
                        can_remember=enabled and os.name=='nt', needs_update=enabled and getattr(self.server,'needs_update',False)))
                if u.path=='/api/dirs':
                    folder=parse_qs(u.query).get('path',[''])[0]
                    d=location(folder)
                    name=d.relative_to(location()).as_posix()
                    return self.reply(dict(path='' if name=='.' else name,parent=Path(name).parent.as_posix() if name!='.' else '',dirs=[x.name for x in d.iterdir() if x.is_dir() and x.resolve().parent==d],files=list(tables(folder))))
                if u.path.startswith('/api/v4/'):
                    store=review_store
                    if not store:return self.reply({'error':'评分接口只在评审工作区启用'},403)
                    query=parse_qs(u.query)
                    if u.path in ('/api/v4/review/next', '/api/v4/review/view'):
                        query = parse_qs(u.query, keep_blank_values=True)
                        if any(len(v) != 1 for v in query.values()):
                            raise ReviewError('duplicate_parameter', '评审参数不能重复')
                        params = {k: v[0] for k, v in query.items()}
                        if params.keys() - {'phase', 'qid', 'slot', 'dispute', 'cursor'}:
                            raise ReviewError('invalid_parameter', '未知评审参数')
                        if 'cursor' in params and u.path.endswith('/next'):
                            raise ReviewError('invalid_parameter', '浏览游标仅用于指定查阅')
                        batch = params.get('phase', '1')
                        if batch not in ('1', '2'):
                            raise ReviewError('invalid_phase', '请选择有效批次')
                        phase = int(batch)
                        slot = params.get('slot', '')
                        if slot not in ('', '0', '1', '2'):
                            raise ReviewError('invalid_slot', '请选择同题匿名答卷甲、乙或丙')
                        slot = int(slot) if slot else None
                        qid = params.get('qid') or None
                        if params.get('dispute', '0') not in ('0', '1'):
                            raise ReviewError('invalid_queue', '请选择有效评审队列')
                        dispute = params.get('dispute') == '1'
                        review_selection(phase, qid, slot, dispute)
                        if u.path.endswith('/view'):
                            if dispute:
                                raise ReviewError('invalid_queue', '指定查阅请使用匿名答卷浏览')
                            return self.reply(store.view_review(phase, qid, slot, params.get('cursor')))
                        return self.reply(store.next_review(phase, qid, dispute, slot))
                    phase=int(query.get('phase',['1'])[0])
                    if phase == 0 and u.path in ('/api/v4/progress','/api/v4/comparison'):
                        return self.reply(store.summary(compare=u.path.endswith('/comparison'),
                                                        anonymous=query.get('anonymous')==['1']))
                    if u.path=='/api/v4/members':return self.reply(store.members())
                    if u.path=='/api/v4/progress':return self.reply(store.progress(phase, anonymous=query.get('anonymous')==['1']))
                    if u.path=='/api/v4/rules/view':return self.reply(store.rule_view(phase, anonymous=query.get('anonymous')==['1']))
                    if u.path=='/api/v4/rules':return self.reply(store.rules(phase))
                    if u.path=='/api/v4/rules/drafts':return self.reply(store.drafts(phase))
                    if u.path=='/api/v4/comparison':return self.reply(store.comparison(phase))
            if self.command=='DELETE' and u.path.startswith('/api/conversations/'):
                parts=u.path.split('/')
                if len(parts)==4:
                    return self.reply(research_store.delete_conversation(parts[3]))
            if self.command in ('POST','PUT'):
                if self.headers.get_content_type()!='application/json':raise ValueError('要求 JSON')
                size=int(self.headers.get('Content-Length',0))
                limit=64_000_000 if u.path in ('/api/v4/imports/preview','/api/datasets') else 1_000_000
                if not 0<size<=limit:raise ValueError('请求长度超限')
                body=json.loads(self.rfile.read(size))
                if u.path == '/api/retest/grade':
                    if reviewer or self.headers.get('X-FinMetrics-Workspace') != 'research' or self.command != 'POST':
                        return self.reply({'error':'请在研究工作区评阅复测答卷'},403)
                    from evaluation import retest
                    return self.reply(retest.grade(body, self.server.review))
                if u.path in ('/api/formal/preflight', '/api/formal/start'):
                    if reviewer:
                        return self.reply({'error':'测评执行仅限研究工作区'},403)
                    if self.command != 'POST' or not isinstance(body,dict):
                        raise ValueError('请求格式错误')
                    batches = self.batches()
                    verified = getattr(self.server, 'deepseek_verified', False)
                    if u.path.endswith('/preflight'):
                        if set(body) != {'phase','retest'}:
                            raise ValueError('仅支持批次和运行类型')
                        return self.reply(batches.check(body['phase'], body['retest'], verified))
                    return self.reply(batches.start(body, verified))
                if u.path=='/api/trials/export':
                    if reviewer:return self.reply({'error':'试跑记录在研究工作区导出'},403)
                    phase=int(body['phase'])
                    records=trial_records(research_store,ROOT/'logs'/'preview',phase)
                    return self.reply(export_trials(records,body.get('ids'),phase))
                if u.path=='/api/providers/deepseek':
                    if reviewer:return self.reply({'error':'评审工作区仅允许本地试算'},403)
                    batches = self.batches()
                    if body.get('forget') is True:
                        with batches.lock:
                            if batches.running:
                                raise ValueError('批测期间不能切换密钥')
                            if os.name == 'nt':
                                local_credential.forget()
                            for name in ('FIN_KEY','FIN_MODEL','FIN_BASE'):
                                os.environ.pop(name, None)
                            self.server.deepseek_verified = self.server.remembered = self.server.needs_update = False
                        return self.reply(dict(enabled=True,configured=False,verified=False))
                    key=body.get('key','')
                    if not isinstance(key,str):raise ValueError('请输入有效的 DeepSeek API Key')
                    key=key.strip() or (config()[2] if base=='https://api.deepseek.com' else '')
                    if not key.startswith('sk-') or len(key)>256 or any(c.isspace() for c in key):
                        raise ValueError('请输入有效的 DeepSeek API Key')
                    request=Request('https://api.deepseek.com/models',headers={'Authorization':'Bearer '+key})
                    try:
                        with urlopen(request,timeout=15) as response:
                            available={item['id'] for item in json.load(response)['data']}
                    except HTTPError as exc:
                        if exc.code in (401,403) and key == config()[2]:
                            self.server.deepseek_verified = False
                            self.server.needs_update = True
                        return self.reply({'error':f'DeepSeek 连接验证失败（HTTP {exc.code}）'},400)
                    except (URLError,TimeoutError,ValueError,KeyError,TypeError):
                        return self.reply({'error':'无法访问 DeepSeek 模型列表，请检查网络后重试'},400)
                    if 'deepseek-flash' not in available:raise ValueError('当前 API Key 无法访问 deepseek-flash')
                    with batches.lock:
                        if batches.running:
                            raise ValueError('批测期间不能切换密钥')
                        if body.get('remember') is True:
                            local_credential.remember(key)
                            self.server.remembered = True
                        elif getattr(self.server,'remembered',False) and body.get('remember') is False:
                            local_credential.forget()
                            self.server.remembered = False
                        self.server.needs_update = False
                        os.environ.update(FIN_BASE='https://api.deepseek.com',FIN_MODEL='deepseek-flash',FIN_KEY=key)
                        self.server.deepseek_verified=True
                    return self.reply(dict(enabled=True,configured=True,verified=True,model='deepseek-flash'))
                if u.path.startswith('/api/v4/'):
                    store=review_store
                    if not store:return self.reply({'error':'评分接口只在评审工作区启用'},403)
                    if u.path=='/api/v4/imports/preview':return self.reply(store.preview(int(body['phase']),body['files']))
                    if u.path=='/api/v4/imports/confirm':return self.reply(store.confirm(body['token'],body.get('resolutions')))
                    if u.path=='/api/v4/rules':return self.reply(store.confirm_rule(body))
                    if u.path=='/api/v4/rules/drafts':return self.reply(store.save_drafts(body['drafts'],body.get('phase')))
                    if u.path.startswith('/api/v4/reviews/') and self.command=='PUT':return self.reply(store.save_review(u.path.rsplit('/',1)[1],body))
                    if u.path=='/api/v4/exports':return self.reply(store.export(int(body['phase']),body.get('formal',False)))
                if u.path=='/api/datasets':return self.reply(research_store.import_data(body))
                if u.path=='/api/conversations':return self.reply(research_store.conversation(None,body))
                if u.path.startswith('/api/conversations/'):
                    parts=u.path.split('/')
                    if len(parts)==5 and parts[4]=='turns':
                        if reviewer and body.get('model','offline')!='offline':raise ValueError('评审工作区仅允许本地试算')
                        mode=body.get('model','offline')
                        if mode!='offline' and (not model or not base or mode!=model):raise ValueError('模型未配置')
                        return self.reply(research_store.turn(parts[3],body))
                    if len(parts)==4:return self.reply(research_store.conversation(parts[3],body))
                mode=body.get('model','offline')
                if reviewer and mode!='offline':raise ValueError('评审工作区仅允许本地试算')
                if mode!='offline' and (not model or not base or model!=mode):raise ValueError('请在本机配置模型')
                if u.path=='/api/config':return self.reply(dict(model=mode))
                if u.path=='/api/chat':
                    if mode!='offline' and not body.get('authorize'):raise ValueError('联网前请确认发送内容及费用')
                    if body.get('qid'):
                        task,_=resolve(body['qid'])
                        return self.reply(run(task['question'],allowed=task['files'],live=mode!='offline',logdir=ROOT/'logs'/'preview',tag='V4_'+task['qid']))
                    raise ValueError('自由分析请先创建会话并关联明确的数据版本')
            self.reply({'error':'没有此接口'},404)
        except ReviewError as exc:self.reply({'error':str(exc),'code':exc.code},400)
        except Exception as exc:self.reply({'error':str(exc)},400)

    do_GET=do_POST=do_PUT=do_DELETE=handle_api

if __name__=='__main__':
    port=int(os.environ.get('FIN_PORT',0 if '--open' in sys.argv else 8765))
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    local=Path(os.environ.get('FIN_WORKSPACE',ROOT/'local_workspace'))
    server.research=Research(local/'research')
    server.review_research=Research(local/'review_research')
    from review_v4 import ReviewStore
    server.review=ReviewStore(local/'review', ROOT/'local_members.json')
    server.default_workspace='review' if '--review' in sys.argv else 'research'
    server.batches = WebBatch(enabled='--execute-v4' in sys.argv and '--review' not in sys.argv)
    if os.name == 'nt' and not config()[2] and server.default_workspace == 'research':
        try:
            saved = local_credential.read()
            if saved:
                os.environ.update(FIN_BASE='https://api.deepseek.com',FIN_MODEL='deepseek-flash',FIN_KEY=saved)
                server.remembered = True
            del saved
        except ValueError:
            server.needs_update = True
    url=f'http://127.0.0.1:{server.server_port}'
    print('FinMetrics | '+url,flush=True)
    if '--open' in sys.argv:
        key=os.environ.pop("FIN_KEY",None)
        try:webbrowser.open(url)
        finally:
            if key:os.environ['FIN_KEY']=key
    server.serve_forever()
