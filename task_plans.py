"""Deterministic plans for explicit operations. Ambiguous requests use the normal planner."""
import re
from collections import Counter
from itertools import product

from checks import explicit_exclusion, linear_formula, series_fields


def fields_in(text, fields):
    words = re.findall(r'[A-Za-z_][A-Za-z0-9_]*', text)
    return list(dict.fromkeys(w for w in words if w in fields))


def join_plan(q, catalog):
    if len(catalog) != 2 or not re.search(r'连接|联结|合并|join|merge', q, re.I):
        return None
    names = list(catalog)
    common = set(catalog[names[0]]['fields']) & set(catalog[names[1]]['fields'])
    if not common:
        return None
    # Resolve table aliases from the data dictionary, keeping the longest match.
    aliases = {name: name for name in names}
    for name in names:
        fields = catalog[name]['fields']
        if isinstance(fields, dict):
            for field in fields.keys() - common:
                label = re.match(r'(.+?)(?:同比|指数|价格|增长率)', fields[field])
                if label:
                    aliases[label[1] + '表'] = name
    left, right = names
    named_left = set()
    named_right = set()
    for alias, name in aliases.items():
        for side, matches in [('左', named_left), ('右', named_right)]:
            role = side + r'(?:表|侧|边)'
            if (re.search(re.escape(alias) + r'\s*(?:作为|为|作|是|放在|当作|在)?\s*' + role, q)
                    or re.search(role + r'\s*(?:为|是|用|选|[:：])?\s*' + re.escape(alias), q)):
                matches.add(name)
    if len(named_left) > 1 or len(named_right) > 1 or named_left & named_right:
        raise ValueError('左右表指定冲突')
    if named_left or named_right:
        left = next(iter(named_left or (set(names) - named_right)))
        right = next(n for n in names if n != left)
    keys = fields_in(q, common)
    if isinstance(catalog[left]['fields'], dict):
        for field, desc in catalog[left]['fields'].items():
            if field in common and desc in q and field not in keys:
                keys.append(field)
    if not keys:
        return None
    base = dict(op='audit', file=left, right=right)
    if re.search(r'内连接|内联结|inner\s*join', q, re.I) and len(keys) > 1 and re.search(r'差|比较|对比', q):
        if not re.search(r'不去重|保留原|原始行|不删|所有记录', q):
            return None
        return [dict(base, keys=keys[:1]), dict(base, keys=keys)]
    if not re.search(r'左连接|左联结|left\s*join', q, re.I):
        return None
    if not re.search(r'去重|重复行|重复记录', q) or re.search(r'不去重|不删除|保留重复', q):
        return None
    if not re.search(r'整行|完全相同|完全重复|全行|所有字段|逐行|完全一致', q):
        return None
    if re.search(r'左表(?:整行)?去重|左表[^，。；]*?删除[^，。；]*?重复', q):
        return None
    if '右表' not in q and right not in q:
        return None
    if re.search(r'左表|右表|左侧|右侧', q) and not (named_left or named_right):
        return None
    return [dict(base, keys=keys, dedup=True)]


def panel_plan(q, name, fields):
    mentioned = fields_in(q, fields)
    if re.search(r'四组|四格|四个组|四种组合|双差|双重差分|差分中的差分|DID', q, re.I):
        if re.search(r'固定效应|回归|聚类|交互', q):
            return None
        if not re.search(r'均值|平均|双差|双重差分|差分中的差分|原始\s*DID', q, re.I):
            return None
        if len(mentioned) < 3:
            return None
        groups = [v for v in mentioned if re.search(r'^(?:treat\w*|post\d*|policy|after|treated)$', v, re.I)]
        if len(groups) != 2:
            group_text = re.search(r'(?:按|以|用|根据)([^，。；]+?)(?:分组|划分|交叉|划组)', q)
            groups = fields_in(group_text[1], fields) if group_text else []
        if len(groups) != 2:
            return None
        if re.search(r'筛选|剔除|排除|删除|仅保留|只保留|限定|加权', q):
            return None
        outcomes = [v for v in mentioned if v not in groups]
        if re.search(r'DID|双差|双重差分|差分中的差分|增量减|变化减', q, re.I):
            if re.match(r'post|after', groups[0], re.I):
                groups.reverse()
            return [dict(op='raw_did', file=name, y=y, cols=groups) for y in outcomes]
        return [dict(op='audit', file=name, by=groups, cols=outcomes)]
    return None


def coverage_plan(q, name, fields):
    if not re.search(r'覆盖|齐全|完整|满足|保留|达标|达到|至少|不少于', q):
        return None
    mentioned = fields_in(q, fields)
    if re.search(r'每城|每个城市|各城市|逐城', q) and re.search(r'\d+\s*个月', q):
        if len(mentioned) == 2 and re.search(r'不同|去重|唯一', q):
            return [dict(op='audit', file=name, by=mentioned[:1], cols=mentioned[1:])]
    threshold = re.search(r'(?:全部|至少|达到|满|不少于|恰好|等于|覆盖|≥|>=)\s*(\d+)\s*(?:个)?(?:城|地区|单位|企业|机构)', q)
    if not threshold or not re.search(r'逐月|每月|各月|按月|分月|逐期|每期|月份', q):
        return None
    filters = re.findall(r'([A-Za-z_]\w*)\s*(?:=|＝|等于|为)\s*([01])\b', q, re.ASCII)
    where = dict(filters)
    if any(k not in fields for k in where):
        return None
    columns = [col for col in mentioned if col not in where]
    if len(columns) == 2:
        time, unit = columns
        if re.search(r'城市|单位|机构|代码|city|unit|firm', time, re.I) and re.search(r'period|month|date|time|ym', unit, re.I):
            time, unit = unit, time
    elif isinstance(fields, dict):
        times = [k for k, desc in fields.items() if desc == '年月']
        units = [k for k, desc in fields.items() if desc in ('城市代码', '省级代码')]
        if len(times) != 1 or len(units) != 1:
            return None
        time, unit = times[0], units[0]
    else:
        return None
    return [dict(op='audit', file=name, by=[time], cols=[unit], where=where)]


def nested_plan(q, name, fields):
    """Compare two nested models only when the changed control and target are explicit."""
    formula = linear_formula(q)
    if not formula or re.search(r'百分比|拐点|固定效应|聚类|标准误|筛选|加权|置信区间|显著|无截距|不含截距|不加截距|仅保留|只保留|排除|样本限制', q):
        return None
    y, terms = formula
    change = re.search(r'(?:另加|再加(?:入)?|加入|增加|纳入|添加|删除|删去|去掉|移除|剔除)\s*([A-Za-z_]\w*)', q, re.ASCII)
    target = re.search(r'([A-Za-z_]\w*)\s*(?:的\s*)?(?:两次|两个模型的|两组)?\s*(?:点估计|系数)', q, re.ASCII)
    if not change or not target or target[1] not in terms or target[1] == change[1]:
        return None
    if not re.search(r'比较|变化|差异|差值|两次|系数差|偏误|前后|升降|增减|相差|对比', q):
        return None
    control = change[1]
    if control not in fields or y not in fields or any(v not in fields for t in terms for v in t.split(':')):
        return None
    removing = change[0].startswith(('删除', '删去', '去掉', '移除', '剔除'))
    if removing != (control in terms) or any(control in t.split(':') for t in terms if ':' in t):
        return None
    short = [t for t in terms if t != control]
    long = terms if removing else terms + [control]
    reduced = dict(op='ols', file=name, y=y, x=short, cols=[control])
    full = dict(op='ols', file=name, y=y, x=long, association=[target[1], control])
    return [full, reduced] if removing else [reduced, full]


def regression_plan(q, name, fields):
    nested = nested_plan(q, name, fields)
    if nested:
        return nested
    if not isinstance(fields, dict):
        return None
    mentioned = fields_in(q, fields)
    if '固定效应' in q and '聚类' in q and '交互' in q:
        units = [k for k, desc in fields.items() if desc in ('城市代码', '省级代码')]
        treat = [v for v in mentioned if v.startswith('treat')]
        post = [v for v in mentioned if re.fullmatch(r'post\d*', v)]
        time = [v for v in mentioned if '年月' in fields[v]]
        if not all(len(v) == 1 for v in (units, treat, post, time)):
            return None
        outcomes = [v for v in mentioned if v not in units + treat + post + time]
        if not outcomes or re.search(r'控制变量|额外|另加|加权|交互项以外|筛选|仅保留|只保留', q):
            return None
        if '显著' in q and not re.search(r'\d+(?:\.\d+)?\s*%', q):
            return None
        exclusion = explicit_exclusion(q)
        if re.search(r'剔除|排除|去掉|删去', q) and not exclusion:
            return None
        calls = [dict(op='did', file=name, y=y, treat=treat[0], post=post[0],
                      cluster=units[0], fe=[units[0], time[0]]) for y in outcomes]
        if exclusion:
            for call in calls:
                call['exclude'] = dict([exclusion])
        return calls
    if '交互' not in q or '~' not in q:
        return None
    formula = re.search(r'(\w+)\s*~\s*([\w:+ \t]+)', q, re.ASCII)
    if not formula:
        return None
    y, rhs = formula.groups()
    x = [term.strip() for term in rhs.split('+')]
    terms = [term for term in x if ':' in term]
    if len(terms) != 1 or y not in fields:
        return None
    if '真值' in q and re.search(r'效应函数为\s*[-+]?\d+(?:\.\d+)?\s*[+-]\s*\d+(?:\.\d+)?\s*' + re.escape(terms[0].split(':')[1]), q):
        return [dict(op='ols', file=name, y=y, x=x)]
    if re.search(r'中心化|先用|分别用', q) and '比较' in q:
        variable = terms[0].split(':')[1]
        variants = [col for col in mentioned if col.startswith(variable + '_')]
        if len(variants) == 2:
            return [dict(op='ols', file=name, y=y, x=[v if term == variable else
                         ':'.join(v if part == variable else part for part in term.split(':')) for term in x])
                    for v in variants]
    return None


def exact_plan(q, catalog):
    if len(catalog) == 2:
        return join_plan(q, catalog)
    if len(catalog) != 1:
        return None
    name, meta = next(iter(catalog.items()))
    fields = meta['fields']
    if re.search(r'共同交易日|对齐|最低的交易日|最差交易日', q) and re.search(r'相关|最低|最差', q):
        try:
            group, cols = series_fields(meta)
        except ValueError:
            return None
        if len(cols) == 3 and cols[2] in q:
            return [dict(op='series', file=name, by=[group], cols=cols)]
    return regression_plan(q, name, fields) or panel_plan(q, name, fields) or coverage_plan(q, name, fields)


def join_answer(q, fits):
    call, result = fits[0]
    if len(fits) == 2:
        second, full = fits[1]
        difference = result['inner'] - full['inner']
        return (f"两表均保留原始行。按 {call['keys'][0]} 内连接为 {result['inner']} 行，"
                f"按 {'、'.join(second['keys'])} 内连接为 {full['inner']} 行，前者多 {difference} 行。"
                "单键允许同一键下不同记录交叉匹配，增加第二个键后只保留双键一致的配对。")
    before, after = result['right']['rows'], result['right_used']
    answer = (f"右表 {call['right']} 整行去重，{before} → {after} 行，删除 {before-after} 行。"
              f"以 {call['file']} 为左表，按 {'、'.join(call['keys'])} 左连接，得到 {result['left_join']} 行，"
              f"未匹配左表记录 {result['unmatched']} 行。")
    if '冲突' in q:
        answer += '\n同键数值冲突时保留原始记录并标记差异，核对数据来源或按预先确定的规则处理。'
    return answer


def group_answer(q, call, result, digits):
    groups = result['groups']
    if len(call['by']) == 2:
        pairs = re.findall(r'\(([01])\s*[,，]\s*([01])\)', q)
        order = pairs if len(pairs) == 4 and len(set(pairs)) == 4 else product('01', repeat=2)
        lines = [f"按 {'、'.join(call['by'])} 分组，依次列出均值。"]
        for a, b in order:
            row = groups[f'({a}, {b})']
            values = '，'.join(f"{col}={row[col]['mean']:.{digits}f}" for col in call['cols'])
            lines.append(f"({a},{b}) n={row['n']}，{values}")
        return '\n'.join(lines)
    col = call['cols'][0]
    counts = {k: v[col]['unique'] for k, v in sorted(groups.items())}
    if re.search(r'每城|每个城市|各城市|逐城', q):
        sizes = Counter(counts.values())
        targets = [int(n) for n in re.findall(r'(\d+)\s*(?=、|,|，|个月)', q)]
        lines = [f"按 {call['by'][0]} 统计不同 {col} 数。" +
                 '，'.join(f'{n} 个月有 {sizes[n]} 城' for n in dict.fromkeys(targets))]
        if '保留' in q:
            target = int(re.search(r'保留\s*(\d+)\s*个月', q)[1])
            n = sum(groups[k]['n'] for k, count in counts.items() if count == target)
            lines.append(f"仅保留覆盖 {target} 个月的城市，剩余 {n} 行。")
        return '\n'.join(lines)
    target = int(re.search(r'(\d+)\s*(?:个)?(?:城|地区|单位|企业|机构)', q)[1])
    at_least = bool(re.search(r'至少|不少于|达到|≥|>=', q))
    selected = [k for k, n in counts.items() if n == target or (at_least and n > target)]
    unit = '城' if '城' in q else '个'
    details = '，'.join(f'{k} 为 {n} {unit}' for k, n in counts.items())
    filters = '、'.join(f'{k}={v}' for k, v in call.get('where', {}).items())
    prefix = f'筛选 {filters}，' if filters else ''
    return (f"{prefix}按 {call['by'][0]} 统计不同 {col} 数。{details}。\n"
            f"满足覆盖要求的月份为 {'、'.join(selected) or '无'}。")


def regression_answer(q, fits, digits):
    lines = []
    for call, result in fits:
        if call['op'] == 'did':
            term = call['treat'] + ':' + call['post']
            est = result['estimates']['cluster'][term]
            line = (f"{call['y']}，{term} 系数 {est['coef']:.{digits}f}，n={result['n']}。"
                    f"控制 {'、'.join(call['fe'])} 固定效应，按 {call['cluster']} 聚类。")
            if call.get('exclude'):
                line += '剔除 ' + '、'.join(f'{k}={v}' for k, v in call['exclude'].items()) + '。'
            if '显著' in q:
                level = float(re.search(r'(\d+(?:\.\d+)?)\s*%', q)[1])
                verdict = '显著' if est['p'] < level/100 else '不显著'
                line += f"聚类标准误 {est['se']:.6f}，p={est['p']:.6g}，在 {level:g}% 水平{verdict}。"
        else:
            term = next(x for x in call['x'] if ':' in x)
            est = result['estimates']['classic'][term]
            line = (f"含截距 OLS，{call['y']} ~ {' + '.join(call['x'])}，n={result['n']}。"
                    f"交互项 {term} 估计值 {est['coef']:.{digits}f}。")
        lines.append(line)
    if '消费数量' in q:
        lines.append("价格指数增长率的变化无法单独推断消费数量的变化。")
    if '真值' in q:
        slope = re.search(r'效应函数为\s*[-+]?\d+(?:\.\d+)?\s*([+-])\s*(\d+(?:\.\d+)?)\s*' + re.escape(term.split(':')[1]), q)
        if not slope:
            raise ValueError('无法确定交互项真值')
        lines.append(f"处理效应函数中调节变量的斜率即交互项真值，为 {float(slope[1]+slope[2]):g}。")
    if len(fits) == 2 and fits[0][0]['op'] == 'ols':
        lines.append("中心化只改变调节变量的零点。含截距与两个主效应时，乘积项的变化由处理主效应吸收，交互系数保持不变。")
    return '\n'.join(lines)


def series_answer(q, result, digits):
    groups = result['groups']
    if len(groups) != 2:
        raise ValueError('需要恰好两个序列')
    a, b = groups
    if '相关' in q:
        value = result['corr'][a][b]
        if value is None:
            raise ValueError('共同样本不足或收益为常数')
        return (f"按 {result['fields']['date']} 对齐 {a} 和 {b}，共同非缺失交易日 {result['common']} 天，"
                f"日收益 Pearson 相关系数 {value:.{digits}f}。")
    lines = [f"{k} 按交易日核对 {v['returns']} 个有效日收益，最低值 {v['minimum']:.{digits}f}，日期 {v['worst']}。"
             for k, v in groups.items()]
    lines.append('最低值出现在同一天。' if groups[a]['worst'] == groups[b]['worst'] else '最低值出现在不同日期。')
    return '\n'.join(lines)
