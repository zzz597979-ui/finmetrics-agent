"""课程原表 → 测评输入。python prepare_v4.py 老师资料根目录（另需 openpyxl）。"""
import sys,shutil,csv
from pathlib import Path
from openpyxl import load_workbook
src=Path(sys.argv[1])
dst=Path(__file__).resolve().parent/'data'
for name in ['sales.csv','d3_panel.csv']:
    shutil.copyfile(next(src.rglob(name)),dst/name)
book=load_workbook(next(src.rglob('TRD_Index.xlsx')),read_only=True,data_only=True)
rows=book['sheet1'].iter_rows(max_col=8,values_only=True)
cols=next(rows)
assert cols[0]=='Indexcd' and cols[6]=='Clsindex'
next(rows)
next(rows)
subset=sorted((str(c).zfill(6),str(t)[:10],close,ret) for c,t,_,_,_,_,close,ret in rows
              if str(c).zfill(6) in ('000300','000001') and str(t).startswith('2023-01'))
book.close()
assert len(subset)>20 and len({r[:2] for r in subset})==len(subset)
def save(name,header,items):
    with (dst/name).open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(header)
        w.writerows(items)
save('index_jan.csv',['Indexcd','Trddt','Clsindex','Retindex'],subset)
with (dst/'city_panel.csv').open(encoding='utf-8-sig') as f:
    city=list(csv.DictReader(f))
for col,name in [('g_new','new_home'),('g_2nd','used_home')]:
    h=['citycode','ymstr',col]
    records=[[d[k] for k in h] for d in city]
    if col=='g_2nd':
        records.append(records[0])
    save(name+'.csv',h,records)
