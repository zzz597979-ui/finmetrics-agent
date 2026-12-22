from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
import json,webbrowser,sys,mimetypes,desk
from agent import config,run,dump
from metrics import ROOT,location,tables
from pathlib import Path
from course_v4 import BANK,resolve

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
        try:
            if self.command=='GET':
                if u.path.startswith('/static/') or u.path=='/A_SELF.csv':
                    file=(ROOT/u.path[1:]).resolve()
                    if file==ROOT/'A_SELF.csv' or (file.is_relative_to(ROOT/'static') and file.is_file() and file.suffix in ('.woff2','.js','.css')):
                        self.send_response(200)
                        self.send_header('Content-Type',mimetypes.guess_type(str(file))[0] or 'application/octet-stream')
                        self.send_header('Cache-Control','no-store')
                        self.end_headers();self.wfile.write(file.read_bytes());return
                if u.path=='/api/bank':return self.reply(list(BANK.values()))
                if u.path=='/api/task':return self.reply(resolve(parse_qs(u.query)['qid'][0]))
                if u.path=='/api/history':return self.reply(desk.history())
                if u.path=='/api/report':return self.reply(desk.report())
                if u.path=='/':return self.reply((ROOT/'index.html').read_bytes())
                if u.path=='/api/config':return self.reply(dict(model=model if base else '',provider='compatible'))
                if u.path=='/api/models':return self.reply(dict(models=['offline']+([model] if base and model else [])))
                if u.path=='/api/dirs':
                    folder=parse_qs(u.query).get('path',[''])[0]
                    d=location(folder)
                    name=d.relative_to(location()).as_posix()
                    return self.reply(dict(path='' if name=='.' else name,parent=Path(name).parent.as_posix() if name!='.' else '',dirs=[x.name for x in d.iterdir() if x.is_dir() and x.resolve().parent==d],files=list(tables(folder))))
            if self.command=='POST':
                if self.headers.get_content_type()!='application/json':raise ValueError('要求 JSON')
                size=int(self.headers.get('Content-Length',0))
                if not 0<size<64000:raise ValueError('请求长度超限')
                body=json.loads(self.rfile.read(size))
                if u.path=='/api/start':return self.reply(desk.start(body))
                if u.path=='/api/stop':
                    desk.stop.set();return self.reply({'message':'当前题后暂停'})
                if u.path=='/api/grade':return self.reply(desk.grade(body))
                mode=body.get('model','offline')
                if mode!='offline' and (not model or not base or model!=mode):raise ValueError('请在本机配置模型')
                if u.path=='/api/config':return self.reply(dict(model=mode))
                if u.path=='/api/chat':
                    if body.get('qid'):
                        task,_=resolve(body['qid'])
                        return self.reply(run(task['question'],allowed=task['files'],live=mode!='offline',logdir=ROOT/'logs'/'preview',tag='V4_'+task['qid']))
                    q=body['messages'][-1]['content'].strip()
                    if not q:raise ValueError('问题不能为空')
                    return self.reply(run(q,body.get('dir') or '',live=mode!='offline',logdir=ROOT/'logs'/'preview'))
            self.reply({'error':'没有此接口'},404)
        except Exception as exc:self.reply({'error':str(exc)},400)

    do_GET=do_POST=handle_api

if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',0 if '--open' in sys.argv else 8765),Handler)
    url=f'http://127.0.0.1:{server.server_port}'
    print('FinMetrics | '+url,flush=True)
    if '--open' in sys.argv:
        import os
        key=os.environ.pop("FIN_KEY",None)
        try:webbrowser.open(url)
        finally:
            if key:os.environ['FIN_KEY']=key
    server.serve_forever()
