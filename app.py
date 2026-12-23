from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
import json,webbrowser,sys,mimetypes,os
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
from agent import config,run,dump
from metrics import ROOT,location,tables
from pathlib import Path
from course_v4 import BANK,resolve
from research import Research
from trial_records import trial_records, summary as trial_summary, export_trials
from run_v4 import formal_progress

class Handler(BaseHTTPRequestHandler):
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
                if u.path=='/api/formal-progress':
                    if reviewer:return self.reply({'error':'正式运行进度在研究工作区查看'},403)
                    return self.reply(formal_progress(int(parse_qs(u.query).get('phase',['1'])[0])))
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
                    return self.reply(dict(enabled=enabled,configured=configured,verified=configured and getattr(self.server,'deepseek_verified',False)))
                if u.path=='/api/dirs':
                    folder=parse_qs(u.query).get('path',[''])[0]
                    d=location(folder)
                    name=d.relative_to(location()).as_posix()
                    return self.reply(dict(path='' if name=='.' else name,parent=Path(name).parent.as_posix() if name!='.' else '',dirs=[x.name for x in d.iterdir() if x.is_dir() and x.resolve().parent==d],files=list(tables(folder))))
                if u.path.startswith('/api/v4/'):
                    store=review_store
                    if not store:return self.reply({'error':'评分接口只在评审工作区启用'},403)
                    query=parse_qs(u.query)
                    phase=int(query.get('phase',['1'])[0])
                    if u.path=='/api/v4/progress':return self.reply(store.progress(phase))
                    if u.path=='/api/v4/rules':return self.reply(store.rules(phase))
                    if u.path=='/api/v4/rules/drafts':return self.reply(store.drafts(phase))
                    if u.path=='/api/v4/review/next':return self.reply(store.next_review(phase,query.get('qid',[None])[0] or None,query.get('dispute',['0'])[0]=='1',int(query['slot'][0]) if 'slot' in query and query['slot'][0] else None))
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
                if u.path=='/api/trials/export':
                    if reviewer:return self.reply({'error':'试跑记录在研究工作区导出'},403)
                    phase=int(body['phase'])
                    records=trial_records(research_store,ROOT/'logs'/'preview',phase)
                    return self.reply(export_trials(records,body.get('ids'),phase))
                if u.path=='/api/providers/deepseek':
                    if reviewer:return self.reply({'error':'评审工作区仅允许本地试算'},403)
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
                        return self.reply({'error':f'DeepSeek 连接验证失败（HTTP {exc.code}）'},400)
                    except (URLError,TimeoutError,ValueError,KeyError,TypeError):
                        return self.reply({'error':'无法访问 DeepSeek 模型列表，请检查网络后重试'},400)
                    if 'deepseek-flash' not in available:raise ValueError('当前 API Key 无法访问 deepseek-flash')
                    os.environ.update(FIN_BASE='https://api.deepseek.com',FIN_MODEL='deepseek-flash',FIN_KEY=key)
                    self.server.deepseek_verified=True
                    return self.reply(dict(enabled=True,configured=True,verified=True,model='deepseek-flash'))
                if u.path.startswith('/api/v4/'):
                    store=review_store
                    if not store:return self.reply({'error':'评分接口只在评审工作区启用'},403)
                    if u.path=='/api/v4/imports/preview':return self.reply(store.preview(int(body['phase']),body['files']))
                    if u.path=='/api/v4/imports/confirm':return self.reply(store.confirm(body['token'],body.get('resolutions')))
                    if u.path=='/api/v4/rules':return self.reply(store.save_rule(body['qid'],body['reference'],body['criteria'],body['reviewer'],body['version']))
                    if u.path=='/api/v4/rules/drafts':return self.reply(store.save_drafts(body['drafts']))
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
        except Exception as exc:self.reply({'error':str(exc)},400)

    do_GET=do_POST=do_PUT=do_DELETE=handle_api

if __name__=='__main__':
    port=int(os.environ.get('FIN_PORT',0 if '--open' in sys.argv else 8765))
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    local=Path(os.environ.get('FIN_WORKSPACE',ROOT/'local_workspace'))
    server.research=Research(local/'research')
    server.review_research=Research(local/'review_research')
    from review_v4 import ReviewStore
    server.review=ReviewStore(local/'review')
    server.default_workspace='review' if '--review' in sys.argv else 'research'
    url=f'http://127.0.0.1:{server.server_port}'
    print('FinMetrics | '+url,flush=True)
    if '--open' in sys.argv:
        key=os.environ.pop("FIN_KEY",None)
        try:webbrowser.open(url)
        finally:
            if key:os.environ['FIN_KEY']=key
    server.serve_forever()
