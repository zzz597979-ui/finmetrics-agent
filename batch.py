"""Dry runs never touch team records. Live runs require an explicit switch."""
import argparse,csv,json,hashlib
from agent import run,config,dump
from metrics import ROOT

def batch(owner,live=False,stop=None):
    path=ROOT/(owner+'_SELF.csv')
    with path.open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
    base,model,_=config()
    if live:
        if not base or not model:raise SystemExit("未配置模型，正式表未改动")
        lock=ROOT/'version.json'
        info=dict(model=model,endpoint=base.split('?')[0],code={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in ROOT.glob('*.py')})
        if lock.exists() and json.loads(lock.read_text(encoding='utf8'))!=info:raise SystemExit('版本变化，请另建测试副本')
        lock.write_text(dump(info),encoding='utf8')
    for row in rows:
        if stop and stop.is_set():break
        q=row['qid']
        if row['status']!='待测':continue
        target=(ROOT/row['answer_path']).resolve()
        if not q[1:].isdigit() or q[0]!='Q' or target!=ROOT/'answers'/'SELF'/(q+'.txt'):raise ValueError("记录表路径异常")
        if live and target.exists():raise FileExistsError(target)
        question=(ROOT/'questions'/(q+'.txt')).read_text(encoding='utf-8-sig')
        if not live and not row['data_file']:continue
        result=run(question,allowed=[row['data_file']],live=live,tag=owner+"_"+q)
        directory=ROOT/'logs'/('formal' if live else 'offline')
        directory.mkdir(exist_ok=True,parents=True)
        (directory/(q+'.json')).write_text(dump(result),encoding='utf8')
        print(q,result['status'],result['reply'][:55],flush=True)
        if live:
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_text(result['reply'],encoding='utf8')
            row.update(model=model,status=result['status'],seconds=result['seconds'],tokens=result['tokens'])
            tmp=path.with_suffix('.tmp')
            with tmp.open('w',encoding='utf-8-sig',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=list(row))
                writer.writeheader();writer.writerows(rows)
            tmp.replace(path)
            if result['status']!='完成':break

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--owner',choices=['A','C'],default='A')
    ap.add_argument('--live',action='store_true')
    args=ap.parse_args()
    batch(args.owner,args.live)
