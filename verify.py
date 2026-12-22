"""Repeatable local integration checks, including a fake model endpoint."""
from agent import run,config,dump
from metrics import ROOT,location
from batch import batch
import os,json,csv,threading
from http.server import BaseHTTPRequestHandler,HTTPServer
from unittest.mock import patch

def test():
    from checks import validate
    q=(ROOT/'questions/Q70.txt').read_text(encoding='utf-8-sig')
    c=dict(op='did',y='g_2nd',treat='treat_city',post='post',fe=['city','ymstr'],cluster='city')
    assert validate(q,[c])
    for flaw in [dict(cluster=''),dict(fe=['city']),dict(y='g_new'),dict(post='post2')]:
        try:validate(q,[{**c,**flaw}])
        except ValueError:pass
        else:raise AssertionError(flaw)
    before=[(ROOT/f"{o}_SELF.csv").read_bytes() for o in "AC"]
    for o in "AC":batch(o)
    assert before==[(ROOT/f"{o}_SELF.csv").read_bytes() for o in "AC"]
    def read(i):
        return json.loads((ROOT/'logs'/'offline'/f'Q{i}.json').read_text(encoding='utf8'))
    for owner in "AC":
        with (ROOT/f"{owner}_SELF.csv").open(encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                if row['data_file']:
                    item=read(row['qid'][1:])
                    assert item['status']=='完成' and item['steps']
    def result(i):return json.loads(read(i)['steps'][0]['output'])
    assert result(11)['log_wage']['count']==2000
    assert result(43)['n']==2000 and result(70)['clusters']==70
    assert len(result(48)['estimates'])==5
    assert result(50)['BP']['LM']>0
    assert len(result(57)['VIF'])==4
    assert result(70)['estimates']['cluster']['treat_city:post']['se']>0
    assert run('读取 d1_wage.csv，求列 missing_col 均值')['status']=='运行失败'
    assert run('读取 d1_wage.csv，求 educ 均值',allowed=[])['status']=='运行失败'
    try:location('..')
    except ValueError:pass
    else:raise AssertionError("directory traversal")

    class Mock(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path=='/v1/chat/completions'
            self.rfile.read(int(self.headers['Content-Length']))
            text=outputs.pop(0)
            obj={'choices':[{'message':{'content':text}}],'usage':{'total_tokens':10}}
            self.send_response(200);self.end_headers();self.wfile.write(dump(obj).encode())
    def command(name):return dump({'calls':[{'file':name,'op':'describe','cols':['educ']}]})
    outputs=[command('../outside.csv'),command('d1_wage.csv'),'mock tool reply',dump({'text':'mock concept reply'})]
    with HTTPServer(('127.0.0.1',0),Mock) as srv:
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        with patch.dict(os.environ,FIN_BASE=f'http://127.0.0.1:{srv.server_port}/v1',FIN_MODEL='mock',FIN_KEY=''):
            a=run('d1_wage.csv',allowed=['d1_wage.csv'],live=True)
            assert a['tokens']==30 and a['reply']=='mock tool reply' and len(a['steps'])==1 and len(a['errors'])==1
            assert run('concept',allowed=[],live=True)['reply']=='mock concept reply'
        srv.shutdown()
    print('PASS: numerical tools, access limits, mock endpoint, retry and unchanged scoring sheets')

if __name__=='__main__':test()
