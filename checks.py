import re

def validate(q, calls):
    checked=[]
    def require(ok,message):
        if not ok: raise ValueError('题意校验失败 · '+message)
        checked.append(message)
    for c in calls:
        if not isinstance(c,dict):raise ValueError('工具参数必须为对象')
        for key in ('x','cols','se','fe','by','keys'):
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
                ok=c.get('treat')==t and c.get('post','post')==('post2' if 'post2' in q else 'post') if c['op']=='did' else any(set(x.split(':'))=={t,'post2' if 'post2' in q else 'post'} for x in c.get('x',[]))
                require(ok,'使用 '+t+' 与政策期的交互项')
        require(bool(fitted) and outcomes<=fitted,'覆盖指定因变量 '+', '.join(sorted(outcomes)))
    if '不含 ability' in q and 'log_wage' in q:
        require(any(c.get('op')=='ols' and c.get('y')=='log_wage' and set(c.get('x',[]))=={'educ','exper','exper:exper','female','urban'} for c in calls),'短回归含经验平方项且排除 ability')
    if '长模型' in q and '另加 ability' in q:
        require(any('ability' in c.get('x',[]) for c in calls),'长模型加入 ability')
    if '另加 ability' in q and 'log_wage' in q:
        base={'educ','exper','exper:exper','female','urban'}
        models=[set(c.get('x',[])) for c in calls if c.get('op')=='ols' and c.get('y')=='log_wage']
        require(base|{'ability'} in models,'长模型包含完整控制项')
        if '拐点' not in q:require(base in models,'同时估计短模型')
    if 'Breusch' in q:
        require(any(c.get('bp') is True and c.get('op')=='ols' for c in calls),'执行 BP 检验')
    if '原始 DID' in q:
        ys=set(re.findall(r'g_[a-z0-9_]+',q))
        require(ys<={c.get('y') for c in calls if c.get('op')=='raw_did' and c.get('cols')==['treat_city','post']},'各因变量均计算四格双差')
    if '样本最小值' in q and 'z_raw' in q:
        require(any(c['op'] in ('describe','audit') and 'z_raw' in c.get('cols',[]) for c in calls),'核对样本范围')
    hc=set(re.findall('HC[0-3]',q))
    if hc:
        types={s for c in calls if c.get('op')=='ols' for s in c.get('se',['classic'])}
        if '常规' in q:hc.add('classic')
        require(hc<=types,'覆盖标准误 '+', '.join(sorted(hc)))
    if '均值' in q and 'log_wage' in q and '~' not in q:
        require(any(c.get('op')=='describe' and 'log_wage' in c.get('cols',[]) for c in calls),'统计 log_wage')
    return list(dict.fromkeys(checked))
