from agent import config,dump
from batch import batch
from metrics import ROOT
import threading,csv,json,datetime,os
guard=threading.Lock()
stop=threading.Event()
state={'busy':False,'message':''}
def rows():
    with (ROOT/'A_SELF.csv').open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))
def report():
    records=[]
    for r in rows():
        p=ROOT/'logs'/'formal'/(r['qid']+'.json')
        if p.exists():
            try:
                item=json.loads(p.read_text('utf8'))
                r['retry']=item.get('retries',len(item.get('errors',[])))
            except ValueError:pass
        records.append(r)
    return dict(**state,rows=records)
def history():
    out=[]
    for f in sorted((ROOT/'logs').glob('*/*.json'),key=lambda f:f.stat().st_mtime,reverse=True):
        if f.parent.name not in ('preview','formal','archive'):continue
        try:
            r=json.loads(f.read_text('utf8'))
            r.update(group=f.parent.name,date=datetime.datetime.fromtimestamp(f.stat().st_mtime).strftime('%m-%d %H:%M'))
            out.append(r)
        except ValueError:continue
    return out[:200]
def start(body):
    if body.get('confirm')!='RUN' or not config()[1] or config()[0]!='https://api.deepseek.com' or not config()[2]:
        raise ValueError('请使用 DeepSeek 启动入口并确认 RUN')
    if not guard.acquire(False):raise ValueError('已有任务运行中')
    state.update(busy=True,message='正在逐题运行')
    stop.clear()
    def worker():
        try:
            batch('A',True,stop)
            state['message']='已停止，请核对失败和待测项' if any(r['status'] in ('待测','运行失败') for r in rows()) else '运行结束，请按统一规则判分'
        except Exception as e:state['message']=str(e)
        finally:
            state['busy']=False
            guard.release()
    threading.Thread(target=worker,daemon=False).start()
    return report()
def grade(body):
    if not guard.acquire(False):raise ValueError('请等批次停止后评分')
    try:
        table=rows()
        row=next(r for r in table if r['qid']==body['qid'])
        if row['status']=='待测' or body['score'] not in ('','0','1'):raise ValueError('只能评已运行的题')
        reason=body.get('reason','').strip()
        if body['score']=='0' and not reason:raise ValueError('请写扣分依据')
        if reason.startswith(('=','-','+','@')):reason="'"+reason
        row.update(score=body['score'],reason=reason)
        tmp=ROOT/'grades.tmp'
        with tmp.open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(row));w.writeheader();w.writerows(table)
        tmp.replace(ROOT/'A_SELF.csv')
        return report()
    finally:guard.release()
