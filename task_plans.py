"""Deterministic plans for explicit operations. Ambiguous requests use the normal planner."""
import math
import re
from collections import Counter
from itertools import product

from checks import explicit_exclusion, linear_formula
from data_plans import compound_request, data_plan, fields_in, return_statistics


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
            pair = re.search(r'按\s*(\w+)\s*(?:与|和|、)\s*(\w+)\s*(?:计算|算出|求)', q, re.ASCII)
            if not pair or not re.search(r'处理组[（(]\s*' + re.escape(pair[1]) + r'\s*=\s*1[）)]', q):
                return None
            groups = list(pair.groups())
            if not isinstance(fields, dict) or not re.search('政策后|处理后|干预后', fields.get(groups[1], '')):
                return None
            if not set(groups) <= set(mentioned) or len(set(groups)) != 2:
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


def paired_slopes(q, name, fields):
    """Two explicit, additive OLS formulas with a shared complete-case sample."""
    if q.count('~') != 2 or not re.search('共同完整|共同样本|同一样本|相同样本', q):
        return None
    if re.search('固定效应|聚类|标准误|检验|筛选|剔除|限定|保留样本|加权|无截距|不含截距|解释|差值|系数差|显著|分别使用|交互|置信|原因|偏误|截距值', q):
        return None
    formulas = re.findall(r'(\w+)\s*~\s*(\w+(?:\s*\+\s*\w+)*)\s*(?=与|和|以及|及|[，。；,、]|$)', q, re.ASCII)
    target = re.search(r'(\w+)\s*的?\s*(?:斜率|系数)', q, re.ASCII)
    if len(formulas) != 2 or formulas[0][0] != formulas[1][0] or not target:
        return None
    y = formulas[0][0]
    xs = [[col.strip() for col in rhs.split('+')] for _, rhs in formulas]
    if any(target[1] not in x or len(set(x)) != len(x) or y in x for x in xs):
        return None
    cols = list(dict.fromkeys(xs[0] + xs[1]))
    if {y, *cols} != set(fields_in(q, fields)) or set(xs[0]) == set(xs[1]):
        return None
    return [dict(op='ols', file=name, y=y, x=x, cols=cols, detail='paired_slopes',
                 target=target[1]) for x in xs]


def regression_plan(q, name, fields):
    pair = paired_slopes(q, name, fields)
    if pair:
        return pair
    if '固定效应' in q and '偏误' in q and '比较' in q and not re.search(
            '聚类|稳健|标准误|显著|检验|加权|剔除|筛选|仅保留|解释变量变化|无截距|不含截距|系数差|置信|交互|控制变量', q):
        formula = linear_formula(q)
        unit = re.search(r'(?:再加(?:入)?|再控制|再引入)\s*([A-Za-z_]\w*)\s*(?:的)?固定效应', q, re.ASCII)
        target = re.search(r'比较\s*([A-Za-z_]\w*)\s*的?系数', q, re.ASCII)
        if formula and unit and target and target[1] in formula[1] and unit[1] not in formula[1]:
            y, x = formula
            if {y, *x, unit[1]} <= set(fields) and set(fields_in(q, fields)) == {y, *x, unit[1]}:
                base = dict(op='ols', file=name, y=y, x=x, detail='fixed_contrast', target=target[1])
                return [dict(base, cols=[unit[1]]), dict(base, fe=[unit[1]])]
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


def audit_answer(q, call, result, digits):
    detail = call['detail']
    if detail == 'subgroups':
        field = call['by'][0]
        sizes = {k.removesuffix('.0'): group['n'] for k, group in result['groups'].items()}
        if result['missing'][field] or set(sizes) != {'0','1'} or sum(sizes.values()) != result['n']:
            raise ValueError('分组变量须为完整的二元变量，且两组都要有样本')
        return (f"全样本 n={result['n']}，{field}=0 有 {sizes['0']} 条，{field}=1 有 {sizes['1']} 条。"
                "各组分别检验系数是否为零，一组显著而另一组不显著，不能据此判定组间差异显著。"
                f"应直接检验两组处理系数之差等于零，或在等价规格下检验处理变量与 {field} 的交互项系数是否为零。"
                "样本量本身不足以计算该检验的显著性。"), {'分组':field, '样本量':'groups.*.n'}
    if detail in ('unit_mean','share'):
        cols = call['cols']
        if any(result['missing'][k] for k in cols + call.get('by', [])):
            raise ValueError('计算合计比值前须明确缺失值处理方式')
        totals = result['summary']
        amount = totals[cols[0]]['total']
        if detail == 'unit_mean':
            count = totals[cols[1]]['total']
            if count <= 0 or totals[cols[1]]['min'] <= 0:
                raise ValueError('数量必须为正，请先核对零销量或退货记录')
            text = (f"全表 {result['n']} 行，总销量 {count:.12g}，总收入 {amount:.12g}。"
                    f"每件均价 = {amount:.12g} / {count:.12g} = {amount/count:.{digits}f}。"
                    "各行单价按销量加权。各行等权忽略销量差异，通常无法代表每件平均成交价格。")
            return text, {'分子':f'summary.{cols[0]}.total','分母':f'summary.{cols[1]}.total'}
        label = call['label']
        if label not in result['groups'] or amount == 0:
            raise ValueError('指定组不存在或全表总额为零')
        part = result['groups'][label][cols[0]]['total']
        pct = re.search(r'百分数\s*保留\s*(\d+)\s*位', q)
        places = min(int(pct[1]),12) if pct else digits
        return (f"按 {call['by'][0]} 分组，{label} 的 {cols[0]} 合计 {part:.{digits}f}，"
                f"全表合计 {amount:.12g}。用未舍入金额计算占比，"
                f"{part:.12g} / {amount:.12g} × 100% = {100*part/amount:.{places}f}%。"), {
                    '分子':f'groups.{label}.{cols[0]}.total', '分母':f'summary.{cols[0]}.total'}
    if detail == 'missing':
        key, col = call['by'][0], call['cols'][0]
        count, n = result['missing'][col], result['n']
        by = {k:v[col]['missing'] for k,v in result['groups'].items() if v[col]['missing']}
        if sum(by.values()) != count:
            raise ValueError('分组与全表缺失数不一致')
        dates = '、'.join(f'{k}（{v} 条）' for k, v in sorted(by.items())) or '无'
        reply = (f'按 {key} 定位 {col} 的缺失记录，{dates}。'
                 f'全表占比 {count}/{n} = {100*count/n:.{digits}f}%。')
        if re.search('填|替代|补|置为', q):
            reply += '缺失表示取值未知，无法仅据此判断原因。直接填 0 会把未知当成实际零值，应先核查来源。'
        return reply, {'缺失':'missing', '分组':'groups', '分母':'n'}
    if detail == 'means':
        a, b = call['cols']
        p = result['paired']
        reply = (f"按两列共同非缺失样本 n={p['n']}，{a} 算术平均为 {p['arithmetic']:.{digits}f}，"
                 f"exp(mean({b})) = exp({p['log_mean']:.10g}) = {p['geometric']:.{digits}f}。"
                 f"逐行还原的最大绝对差为 {p['max_error']:.5g}。")
        if not p['compatible']:
            raise ValueError(reply + '原值与对数列未能对应，不能直接解释为同一变量的几何平均。')
        return reply + ("按同一变量的自然对数口径，后者为几何平均。由指数函数的凸性和 Jensen 不等式，"
                        "未舍入时它不超过算术平均，在正值样本有差异时严格较小。"), {'同样本均值':'paired'}
    joint = result['joint']
    keys = call['keys']
    complete = joint['rows'] == result['n']
    unique = joint['unique'] == joint['rows']
    counts = '，'.join(f'{k} 不同取值 {v} 个' for k, v in joint['marginal'].items())
    verdict = '唯一' if unique else '不唯一'
    reply = (f"总行数 {result['n']}，{counts}。完整键 {joint['rows']} 行，"
             f"去重后 {joint['unique']} 组，{'、'.join(keys)} 在完整记录中联合{verdict}。")
    if not complete:
        reply += '存在缺失键，不能确认全表的联合唯一性。'
    if detail == 'panel':
        reply += (f"按 {keys[0]} 统计不同 {keys[1]} 数，最少 {joint['min_periods']} 期，"
                  f"最多 {joint['max_periods']} 期。")
        if unique and complete:
            reply += ('每个个体覆盖所有观测期，属于平衡面板。'
                      if joint['min_periods'] == joint['marginal'][keys[1]]
                      else '存在缺期，属于非平衡面板。')
        else:
            reply += '需先处理缺失或重复键，无法直接认定为平衡面板。'
    return reply, {'联合键':'joint', '行数':'n'}


def dimension_answer(q, call, result):
    keys = call['keys']
    joint = result['joint']
    n, count = joint['rows'], joint['unique']
    missing = result['n'] - n
    counts = [joint['marginal'][k] for k in keys]
    lines = ['各列非缺失的不同取值数为 ' + '，'.join(f'{k} {v}' for k, v in zip(keys, counts)) + '。',
             f"全表缺失单元格 {sum(result['missing'].values())} 个，实际 {result['n']} 行，"
             f"键列完整 {n} 行，去重后有 {count} 个不同组合。"]
    if '一一对应' in q:
        lines.append('仅凭两列取值数相等不能断言一一对应。去重配对数须同时等于两列各自的不同值数，'
                     '即按任一列分组，另一列都恰有一个取值。')
        if n:
            a, b = joint['counts'].values()
            verdict = '满足' if a == b == count else '不满足'
            lines.append(f'完整记录中两列分别有 {a}、{b} 个取值，{count} 个配对，{verdict}取值级一一对应。')
    else:
        total = math.prod(counts)
        factors = ' × '.join(map(str, counts))
        lines.append(f'按各列已观测的非缺失取值，理论组合数 {factors} = {total}。'
                     '只比较行数可能漏掉重复与缺组相抵，还须检查联合键唯一性。')
        unique = '唯一' if n == count else '有重复'
        coverage = '组合齐全' if total == count and total else f'缺少 {total-count} 种组合'
        if total:
            lines.append(f'完整记录的联合键{unique}，重复的额外行有 {n-count} 行，{coverage}。')
        else:
            lines.append('存在全空维度，无法确定组合范围。')
    if missing:
        lines.append(f'另有 {missing} 行键值缺失，未参与联合核验，无法据此确认全表。')
    return '\n'.join(lines)


def exact_plan(q, catalog):
    required = data_plan(q, catalog)
    if required or len(catalog) != 1:
        return required
    name, meta = next(iter(catalog.items()))
    fields = meta['fields']
    return regression_plan(q, name, fields) or panel_plan(q, name, fields) or coverage_plan(q, name, fields)


def join_answer(q, fits):
    call, result = fits[0]
    if len(fits) == 2:
        second, full = fits[1]
        if len(second['keys']) <= 1 or second['keys'][0] != call['keys'][0]:
            raise ValueError('无法确认两种匹配键的包含关系')
        difference = result['inner'] - full['inner']
        return (f"两表均保留原始行。按 {call['keys'][0]} 内连接为 {result['inner']} 行，"
                f"按 {'、'.join(second['keys'])} 内连接为 {full['inner']} 行，前者多 {difference} 行。"
                f"单键允许同一键下不同记录交叉匹配，增加匹配条件后只保留各键一致的配对。"
                f"两次连接分别有 {result['multiplicity']['many_to_many']}、{full['multiplicity']['many_to_many']} 个键在两侧均重复。"
                "每个键贡献左右频数的乘积，重复配对会改变权重，均值变化的方向取决于记录取值。")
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
    monthly = bool(re.search('月收益|月回报|共同月份|个月年化', q))
    period, unit, returns = ('共同月份','个月','月收益') if monthly else ('共同交易日','天','日收益')
    stats = return_statistics(q)
    if stats:
        if len(groups) > 1 and not re.search('各指数|分别|每个|各组', q):
            raise ValueError('请明确指定代码或分组范围')
        def display(value):
            return f'{value*100:.{digits}f}%' if '百分' in q or '%' in q else f'{value:.{digits}f}'
        rows = []
        for code, item in groups.items():
            if item['returns'] < 2 or item['returns'] != item['n']:
                raise ValueError(f'{code} 的完整{returns}样本不足，请核对缺失和窗口')
            prefix = f"{code} {returns} n={item['returns']}，样本标准差 s（分母 n−1）= {display(item['std'])}。"
            if stats[0] == 'annual':
                rows.append(prefix + f"年化波动率 s × √{stats[1]} = {display(item['annual'])}。")
            else:
                rows.append(prefix + f"算术均值 {display(item['mean'])}，均值标准误 s/√n = {display(item['se'])}。")
        return '\n'.join(rows)
    if compound_request(q):
        if len(groups) > 1 and not re.search('各指数|分别|每个|各组', q):
            raise ValueError('有多个序列，请明确指定代码或分组范围')
        lines = []
        percent = bool(re.search(r'百分|[%％]', q))
        def fmt(value):
            return f'{value*100:.{digits}f}%' if percent else f'{value:.{digits}f}'
        for code, v in groups.items():
            if v['returns'] != v['n']:
                raise ValueError(f"{code} 有 {v['n']-v['returns']} 期收益缺失，无法计算全期连乘")
            lines.append(f"{code} 按日期升序，{v['start']} 至 {v['end']} 共 {v['n']} 期，"
                         f"∏(1+r) − 1 = {fmt(v['compound'])}。")
            if re.search('首尾|首末|收盘比|持有', q):
                if v['n'] < 2:
                    raise ValueError('首尾比较至少需要两期')
                lines.append(f"末收盘 {v['last']:.12g} / 首收盘 {v['first']:.12g} − 1 = {fmt(v['simple'])}，"
                             f"仅跨 {v['adjacent_returns']} 个区间。按相邻收盘口径，全期连乘还包括"
                             f"首行收益 {v['first_return']:.8g}，其基期在切片外。"
                             f"去掉首行后连乘为 {fmt(v['after_first'])}。")
                if fmt(v['after_first']) != fmt(v['simple']):
                    lines.append('去掉首行后仍有差异，需核对收益定义、精度与数据缺口。')
        return '\n'.join(lines)
    if len(groups) != 2:
        raise ValueError('需要恰好两个序列')
    a, b = groups
    if '相关' in q:
        value = result['corr'][a][b]
        if value is None:
            raise ValueError('共同样本不足或收益为常数')
        return (f"按 {result['fields']['date']} 对齐 {a} 和 {b}，{period} {result['common_dates']} {unit}，"
                f"两组均非缺失 {result['common']} {unit}，"
                f"{returns} Pearson 相关系数 {value:.{digits}f}。")
    if any(not v['returns'] for v in groups.values()):
        raise ValueError(f'缺少有效{returns}，无法比较最低日期')
    lines = [f"{k} 按日期核对 {v['returns']} 个有效{returns}，最低值 {v['minimum']:.{digits}f}，"
             f"日期 {'、'.join(v['worst_dates'])}。" for k, v in groups.items()]
    common = set(groups[a]['worst_dates']) & set(groups[b]['worst_dates'])
    lines.append('最低值出现在同一天，共同日期为 ' + '、'.join(sorted(common)) + '。' if common
                 else '最低值出现在不同日期。')
    return '\n'.join(lines)
