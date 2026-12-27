import re

from data_plans import adjacent_returns_request, compound_request, data_plan, endpoint_codes, series_fields

def grouped_total(q):
    """Identify the explicit '按字段汇总数值字段' request without inferring other operations."""
    match=re.search(r'按\s*`?([A-Za-z_]\w*)`?\s*(?:分组\s*)?(?:汇总|求和|求合计)\s*`?([A-Za-z_]\w*)`?',q,flags=re.ASCII)
    if match and not (re.search(r'均值|平均值|中位数',q) and not re.search(r'合计|求和|总和|总额',q)):
        return match.groups()
    return None

def explicit_exclusion(q):
    """Recognize a directly specified equality exclusion, without inventing filters."""
    match=re.search(r'(?:剔除|排除|去掉|删除|删去)\s*`?([A-Za-z_]\w*)`?\s*(?:等于|=|为|＝)\s*[`\"\']?([A-Za-z0-9_.-]+)',q,flags=re.ASCII)
    return match.groups() if match else None


def index_endpoints(q):
    return bool('相邻收盘' not in q and not compound_request(q) and
            re.search(r'收盘|价格|点数|收市|区间收益', q) and
            re.search(r'首个交易日|首日|末日|首尾|起止|期初|期末|最后一个交易日|第一个交易日|区间收益', q))


def covers_data_operation(call, spec):
    if any(call.get(k) != spec.get(k) for k in ('file', 'right', 'op')):
        return False
    if sample_scope(call) != sample_scope(spec):
        return False
    if spec['op'] == 'series':
        return (call.get('by') == spec['by'] and call.get('cols') == spec['cols']
                and call.get('annual_days', 252) == spec.get('annual_days', 252))
    if spec.get('detail'):
        return all(call.get(k) == spec.get(k) for k in ('keys','by','cols','detail','label'))
    # Extra summaries do not invalidate the joint-key evidence returned by audit.
    return (set(call.get('keys', [])) == set(spec['keys'])
            and bool(call.get('dedup')) == bool(spec.get('dedup')))


def sample_scope(call):
    return tuple(tuple(sorted((name, str(value)) for name, value in call.get(kind, {}).items()))
                 for kind in ('where', 'exclude'))

def linear_formula(q):
    match = re.search(r'(\w+)\s*~\s*(\w+²?(?:\s*\+\s*\w+²?)*)\s*(?=[，。；,）)]|$)', q, re.ASCII)
    if not match:
        return None
    y, rhs = match.groups()
    terms = [t.strip() for t in rhs.split('+')]
    return y, [t[:-1]+':'+t[:-1] if t.endswith('²') else t for t in terms]


def validate(q, calls, catalog=None):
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
        for key in ('where','exclude'):
            if not isinstance(c.get(key,{}),dict):raise ValueError(key+' 必须是字段与取值的对象')
    if re.search(r'检查是否有名为\s*\w+\s*的', q, re.ASCII):
        require(any(c.get('op') == 'schema' and c.get('file') in q for c in calls),
                '先用 schema 核对指定文件的完整字段列表')
    grouped=grouped_total(q)
    if grouped:
        by,value=grouped
        require(any(c['op']=='audit' and c.get('by')==[by] and value in c.get('cols',[])
                    and ('全表' not in q or not (c.get('where') or c.get('exclude'))) for c in calls),
                f'按 {by} 分组汇总 {value}，使用 audit，by=["{by}"], cols=["{value}"]；全表合计不得筛除记录')
    if catalog:
        # Reject summaries that lack the rows, grouping or second table needed by the question.
        for spec in data_plan(q, catalog) or []:
            require(any(covers_data_operation(c, spec) for c in calls),
                    f'核对必需操作、字段和样本范围 {spec}')
    if index_endpoints(q):
        require(not re.search(r'20\d{2}[-/年]\d{1,2}.*(?:至|到|—|~|～).*20\d{2}', q),
                '指定日期区间需要先提供对应切片，不能直接使用全表')
        if catalog is None:
            from course_v4 import DICT
            catalog = DICT
        series = [c for c in calls if c.get('op') == 'series']
        require(len(series) == 1, '首尾收盘须按交易日期取整行，使用 series，不能用极值或众数替代')
        call = series[0]
        name = call.get('file')
        require(name in catalog and ('.csv' not in q or name in q), '使用题目指定文件及字段字典')
        meta = catalog[name]
        group, columns = series_fields(meta)
        require(call.get('by') == [group] and call.get('cols') in (columns, columns[:2]),
                f'使用 series，by={[group]}，cols={columns}，日收益列可省略')
        codes = endpoint_codes(q, meta, group)
        filters = call.get('where', {})
        if re.search('各指数|各自|两个指数|各组|全部|每个|所有', q) or len(codes) != 1:
            require(not filters, '保留全部指数及分组')
        elif filters:
            require(filters == {group: next(iter(codes))}, '使用指定代码，保留全时段')
        require(not call.get('exclude'), '保留完整日期窗口')
    if adjacent_returns_request(q) and not catalog:
        require(any(c.get('op')=='series' and c.get('by')==['Indexcd']
                    and c.get('cols')==['Trddt','Clsindex','Retindex'] and not any(sample_scope(c))
                    for c in calls),'使用 series，by=["Indexcd"]，cols=["Trddt","Clsindex","Retindex"]，不筛除样本；分别读取 adjacent_returns 和 returns')
    exclusion=explicit_exclusion(q)
    if exclusion:
        key,value=exclusion
        require(all(str(c.get('exclude',{}).get(key,''))==value for c in calls if c.get('op') in ('ols','did','raw_did'))
                and any(c.get('op') in ('ols','did','raw_did') for c in calls),f'估计前排除 {key}={value} 的记录')
    if '固定效应' in q and 'firm_id' in q:
        required={'firm_id','year'} if re.search(r'firm_id\s*(?:与|和|、)\s*year',q) else {'firm_id'}
        fits=[c for c in calls if c.get('op')=='ols']
        require(any(set(c.get('fe',[]))==required for c in fits),'按题意控制固定效应 '+', '.join(sorted(required)))
        if re.search(r'再加入|再加',q):
            require(any(not c.get('fe') for c in fits),'同时估计未加固定效应的基准模型')
    extreme=re.search(r'定位\s*`?([A-Za-z_]\w*)`?\s*最大记录',q,flags=re.ASCII)
    if extreme:
        require(any(c['op']=='audit' and c.get('extreme')==extreme[1] for c in calls),'定位最大值对应的完整记录')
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
        wage_models=[set(c.get('x',[])) for c in calls if c.get('op')=='ols' and c.get('y')=='log_wage']
        require(base|{'ability'} in wage_models,'长模型包含完整控制项')
        if '拐点' not in q:require(base in wage_models,'同时估计短模型')
    if '原始 DID' in q and 'treat_city' in q and 'post' in q:
        ys=set(re.findall(r'g_[a-z0-9_]+',q))
        require(ys<={c.get('y') for c in calls if c.get('op')=='raw_did' and c.get('cols')==['treat_city','post']},'各因变量均计算四格双差')
    if '样本最小值' in q and 'z_raw' in q:
        require(any(c['op'] in ('describe','audit') and 'z_raw' in c.get('cols',[]) for c in calls),'核对样本范围')
    models=[c for c in calls if c.get('op')=='ols']
    formula=linear_formula(q)
    if formula:
        y, terms = formula
        terms = set(terms)
        def matching(xs):
            return [c for c in models if c.get('y')==y and set(c.get('x',[]))==xs
                    and not c.get('fe') and not c.get('cluster')]
        removed = re.search(r'(?:再|随后|然后)?\s*(?:仅|只)?(?:删除|删去|去掉|移除|剔除)\s*([A-Za-z_]\w*)', q, re.ASCII)
        if removed and removed[1] in terms and re.search(r'系数|点估计', q):
            require(any(a.get('file') == b.get('file') and sample_scope(a) == sample_scope(b)
                        for a in matching(terms) for b in matching(terms - {removed[1]})),
                    '用同一文件和筛选条件比较完整模型及仅删除 '+removed[1]+' 的模型')
        extra=re.search(r'长模型另加\s*(\w+)',q,re.ASCII)
        if extra:
            long=matching(terms|{extra[1]})
            require(bool(long),'长模型保留原解释变量并加入 '+extra[1])
            if '短模型' in q:
                require(any(a.get('file')==b.get('file') and sample_scope(a)==sample_scope(b)
                            for a in matching(terms) for b in long),
                        '用同一数据文件和筛选条件估计短模型和长模型')
            if '拐点' in q and '常规协方差' in q:
                require(any(c.get('peak') and c['peak']+':'+c['peak'] in terms
                            and c.get('se',['classic'])==['classic'] for c in long),
                        '用长模型的常规协方差计算拐点')
        elif 'pagan' in q.lower() or re.search('HC[0-3]',q):
            models=matching(terms)
    if '对撞点' in q and formula:
        require(len(models) == 1 and any(not c.get('where') and not c.get('exclude') for c in matching(terms)),
                '按完整样本估计指定的含截距回归')
    if 'pagan' in q.lower() or 'Breusch' in q:
        require(any(c.get('bp') is True for c in models),'在指定模型上执行 Breusch–Pagan 检验')
    hc=set(re.findall('HC[0-3]',q))
    if hc:
        if '常规' in q:hc.add('classic')
        groups={}
        for c in models:
            key=(c.get('file'),c.get('y'),frozenset(c.get('x',[])),frozenset(c.get('fe',[])),sample_scope(c))
            if not c.get('cluster'):
                groups.setdefault(key,set()).update(c.get('se',['classic']))
        require(any(hc<=types for types in groups.values()),'同一模型覆盖标准误 '+', '.join(sorted(hc)))
    if '均值' in q and 'log_wage' in q and '~' not in q:
        require(any(c.get('op')=='describe' and 'log_wage' in c.get('cols',[]) for c in calls),'统计 log_wage')
    return list(dict.fromkeys(checked))
