import re

def validate(q, calls):
    checked=[]
    def require(ok,message):
        if not ok: raise ValueError('题意校验失败 · '+message)
        checked.append(message)
    for c in calls:
        if not isinstance(c,dict):raise ValueError('工具参数必须为对象')
        for key in ('x','cols','se','fe'):
            v=c.get(key,[])
            if not isinstance(v,list) or not all(isinstance(x,str) for x in v):raise ValueError(key+' 必须是字符串数组')
        for key in ('y','op','file','cluster','treat','post'):
            if not isinstance(c.get(key,''),str):raise ValueError(key+' 必须是字符串')
    if '聚类' in q and any(x in q for x in ['城市','省份']) and '不聚类' not in q:
        city='城市' in q
        units={'city','citycode'} if city else {'prov','provcode'}
        outcomes=set(re.findall(r'\bg_[a-z0-9_]+',q,re.ASCII))
        fitted=set()
        for c in calls:
            if c.get('op') not in ('ols','did'):continue
            fitted.add(c.get('y'))
            fe=set(c.get('fe',[]))
            require(c.get('cluster') in units,'按'+('城市' if city else '省份')+'聚类')
            if '固定效应' in q and '年月' in q:
                require(bool(fe & units) and 'ymstr' in fe,'同时控制单位与年月 ymstr 固定效应')
            t='treat_city' if city else 'treat_prov'
            if t in q and 'post' in q:
                ok=c.get('treat')==t and c.get('post','post')=='post' if c['op']=='did' else any(set(x.split(':'))=={t,'post'} for x in c.get('x',[]))
                require(ok,'使用 '+t+' 与 post 的交互项')
        require(bool(fitted) and outcomes<=fitted,'覆盖指定因变量 '+', '.join(sorted(outcomes)))
    if '不含 ability' in q and 'log_wage' in q:
        require(any(c.get('op')=='ols' and c.get('y')=='log_wage' and set(c.get('x',[]))=={'educ','exper','exper:exper','female','urban'} for c in calls),'短回归含经验平方项且排除 ability')
    models=[c for c in calls if c.get('op')=='ols']
    formula=re.search(r'(\w+)\s*~\s*(\w+²?(?:\s*\+\s*\w+²?)*)\s*(?=[，。；,）)]|$)',q,re.ASCII)
    if formula:
        y,rhs=formula.groups()
        terms={t.strip() for t in rhs.split('+')}
        terms={t[:-1]+':'+t[:-1] if t.endswith('²') else t for t in terms}
        def matching(xs):
            return [c for c in models if c.get('y')==y and set(c.get('x',[]))==xs
                    and not c.get('fe') and not c.get('cluster')]
        extra=re.search(r'长模型另加\s*(\w+)',q,re.ASCII)
        if extra:
            long=matching(terms|{extra[1]})
            require(bool(long),'长模型保留原解释变量并加入 '+extra[1])
            if '短模型' in q:
                require(any(a.get('file')==b.get('file') for a in matching(terms) for b in long),
                        '用同一数据文件估计短模型和长模型')
            if '拐点' in q and '常规协方差' in q:
                require(any(c.get('peak') and c['peak']+':'+c['peak'] in terms
                            and c.get('se',['classic'])==['classic'] for c in long),
                        '用长模型的常规协方差计算拐点')
        elif 'pagan' in q.lower() or re.search('HC[0-3]',q):
            models=matching(terms)
    if 'pagan' in q.lower() and formula:
        require(any(c.get('bp') is True for c in models),'在指定模型上执行 Breusch–Pagan 检验')
    hc=set(re.findall('HC[0-3]',q))
    if hc:
        if '常规' in q:hc.add('classic')
        groups={}
        for c in models:
            key=(c.get('file'),c.get('y'),frozenset(c.get('x',[])),frozenset(c.get('fe',[])))
            if not c.get('cluster'):
                groups.setdefault(key,set()).update(c.get('se',['classic']))
        require(any(hc<=types for types in groups.values()),'同一模型覆盖标准误 '+', '.join(sorted(hc)))
    if '均值' in q and 'log_wage' in q and '~' not in q:
        require(any(c.get('op')=='describe' and 'log_wage' in c.get('cols',[]) for c in calls),'统计 log_wage')
    return list(dict.fromkeys(checked))
