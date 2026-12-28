"""Shared plans for keyed audits, joins and return series, independent of the LLM."""
import re


def adjacent_returns_request(q):
    return '相邻收盘' in q and 'Retindex' in q and '非缺失' in q


def compound_request(q):
    return bool(re.search(r'连乘|复利累计|累计收益|累积收益', q)
                and re.search(r'日收益|日回报|月收益|月回报|逐期|各期|连乘|复利|Retindex', q, re.I))


def series_fields(meta):
    fields = meta.get('fields', {})
    if not isinstance(fields, dict):
        raise ValueError('缺少字段角色说明，请提供代码、日期和收盘列的字典')
    roles = []
    for role, pattern in [('代码', '代码|标识|证券编号|分组键'), ('日期', '日期|交易日|交易时间|时间戳'),
                          ('收盘', '收盘|收市'), ('收益', '[日月](?:回报|收益)')]:
        names = [name for name, description in fields.items() if re.search(pattern, description)
                 and (role != '收盘' or not re.search('收益|回报|涨跌', description))]
        if len(names) > 1 or (not names and role != '收益'):
            raise ValueError(f'字段字典缺少唯一的{role}列')
        roles.extend(names)
    return roles[0], roles[1:]


def endpoint_codes(q, meta, group):
    description = meta['fields'][group]
    codes = set(re.findall(r'(?<![a-zA-Z\d])\d{3,}(?!\d)', re.sub(r'\d+\s*(?:日年化|个交易日|年|期)', '', q)))
    for code, label in re.findall(r'(\d+)([^、，,）)]+)', description):
        if label in q:
            codes.difference_update(re.findall(r'\d+', label))
            codes.add(code)
    return codes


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


def dimension_plan(q, name, fields):
    """Only resolve explicitly named dimensions or unique dictionary labels."""
    pair = '一一对应' in q and re.search('不同取值|去重数|唯一值|不同值', q)
    grid = re.search(r'组合(?:是否)?(?:齐全|完整)|全组合|笛卡尔积', q)
    if not (pair or grid) or re.search('筛选|剔除|排除|仅保留|均值|合计|分组求', q):
        return None
    text = q.replace(name, '')
    keys = fields_in(text, fields)
    if grid and not keys and isinstance(fields, dict):
        # 日期数 × 地区数 × 产品数, including labels like 销售日期.
        match = re.search(r'[\u4e00-\u9fff]+?数(?:\s*[×*]\s*[\u4e00-\u9fff]+?数)+', text)
        if match:
            for part in re.split(r'\s*[×*]\s*', match[0]):
                matches = []
                for size in range(len(part) - 1, 1, -1):
                    matches = [k for k, label in fields.items() if label.endswith(part[:-1][-size:])]
                    if matches:
                        break
                if len(matches) != 1:
                    raise ValueError('无法唯一确定组合维度，请写出各列名')
                keys.append(matches[0])
    if (pair and len(keys) != 2) or len(set(keys)) < 2 or len(set(keys)) != len(keys):
        raise ValueError('请明确列出要核验的各维度字段')
    return [dict(op='audit', file=name, keys=keys, cols=keys)]


def return_statistics(q):
    """Only accept an explicit annualization factor or a stated mean-SE calculation."""
    if re.search('加权|滚动|对数收益|总体标准差|最大|最低|最高|相关系数|首尾|连乘|中位数|置信区间', q):
        return None
    annual = re.search(r'(\d+)\s*(?:个)?(?:交易)?[日月]\s*年化', q)
    if annual and '标准差' in q and '标准误' not in q:
        if int(annual[1]) <= 0:
            raise ValueError('每年交易日数须为正')
        return 'annual', int(annual[1])
    if '均值' in q and '标准误' in q and re.search(r'独立同分布|根号|√|sqrt', q):
        return 'mean_se', None
    return None


def audit_request(q, name, fields):
    text = q.replace(name, '').replace('请用随题数据计算，列出可核查的依据。', '')
    if re.search('筛选|剔除|排除|仅保留|删除|加权|回归|相关系数', text):
        return None
    mentioned = fields_in(text, fields)
    # A binary subgroup count plus a question about a difference in treatment effects.
    binary = re.search(r'([A-Za-z_]\w*)\s*=\s*([01])\s*(?:与|和|、|,|，|及|或)\s*(?:\1\s*=\s*)?([01])(?![\d.])', text, re.ASCII)
    if (binary and binary[1] in fields and binary[2] != binary[3] and mentioned == [binary[1]]
            and re.search('样本量|记录数|观测数', text) and '显著' in text and '检验' in text
            and re.search('处理系数|处理效应', text) and not re.search('估计|报告|给出|计算|标准误|系数值|置信区间|限定|仅对', text)):
        return dict(op='audit', file=name, by=[binary[1]], detail='subgroups')
    if isinstance(fields, dict) and not re.search('分组|各地区|逐月|各月|分别|限定|仅计算|只计算', text):
        money = [k for k, label in fields.items() if re.fullmatch('收入金额|销售额|销售收入|成交金额', label)]
        quantity = [k for k, label in fields.items() if re.fullmatch('销售件数|销量|销售数量|成交数量', label)]
        product = [k for k, label in fields.items() if re.fullmatch('产品|品种|商品|型号', label)]
        if len(money) == len(quantity) == 1 and re.search(r'总(?:收入|销售额|金额)\s*(?:除以|÷|/)\s*总(?:销量|件数|数量)', text):
            return dict(op='audit', file=name, cols=[money[0],quantity[0]], detail='unit_mean')
        label = re.search(r'(?<![A-Za-z0-9_-])([A-Za-z0-9_-]+款)的?\s*([A-Za-z_]\w*)', text, re.ASCII)
        if (label and len(product) == 1 and money == [label[2]] and '合计' in text
                and re.search('占全部收入|占总收入|占总销售额', text) and len(re.findall('款',text)) == 1):
            return dict(op='audit', file=name, by=product, cols=money, detail='share', label=label[1])
    if len(mentioned) == 2 and '缺失' in text and re.search(r'比例|占比|占全表', text):
        by = re.search(r'按\s*([A-Za-z_]\w*)', text, re.ASCII)
        if by and by[1] in mentioned:
            value = next(x for x in mentioned if x != by[1])
            return dict(op='audit', file=name, by=[by[1]], cols=[value], detail='missing')
    if len(mentioned) >= 2 and re.search(r'联合(?:是否)?唯一|组合(?:是否)?唯一', text):
        if '平衡' in text and len(mentioned) == 2:
            time = [k for k in mentioned if re.search(r'year|month|period|date|time|年期|年月|日期',
                    k + ' ' + (fields[k] if isinstance(fields, dict) else ''), re.I)]
            if len(time) == 1:
                unit = next(k for k in mentioned if k != time[0])
                return dict(op='audit', file=name, keys=[unit,time[0]], detail='panel')
        if '平衡' not in text and '总行数' in text:
            return dict(op='audit', file=name, keys=mentioned, detail='keys')
    log = re.search(r'exp\s*\(\s*mean\s*\(\s*([A-Za-z_]\w*)\s*\)\s*\)', text, re.ASCII | re.I)
    if log and '算术' in text and len(mentioned) == 2 and log[1] in mentioned:
        level = next(x for x in mentioned if x != log[1])
        return dict(op='audit', file=name, cols=[level, log[1]], detail='means')
    return None


def data_plan(q, catalog):
    if len(catalog) == 2:
        return join_plan(q, catalog)
    if len(catalog) != 1:
        return None
    name, meta = next(iter(catalog.items()))
    fields = meta['fields']
    audit = audit_request(q, name, fields)
    if audit:
        return [audit]
    dimensions = dimension_plan(q, name, fields)
    if dimensions:
        return dimensions
    if adjacent_returns_request(q):
        group, cols = series_fields(meta)
        if len(cols) != 3:
            raise ValueError('请提供日收益列')
        return [dict(op='series', file=name, by=[group], cols=cols)]
    if isinstance(fields, dict):
        monthly = any(re.search('月收益|月回报', d) for d in fields.values())
        daily = any(re.search('日收益|日回报', d) for d in fields.values())
        if (monthly and not daily and re.search('日收益|日回报|日年化', q)) or (
                daily and not monthly and re.search('月收益|月回报|月年化', q)):
            raise ValueError('收益频率与字段说明不一致，请核对日度或月度口径')
    stats = return_statistics(q)
    if stats and isinstance(fields, dict) and any(re.search('[日月](?:回报|收益)', d) for d in fields.values()):
        group, cols = series_fields(meta)
        if len(cols) == 3 and (cols[2] in q or re.search('[日月](?:收益|回报)', q)):
            if re.search(r'最近|筛选|剔除|排除|\d{4}[-/年]|前\s*\d+\s*(期|日|天|个月|月)', q):
                raise ValueError('请先提供所需时间窗口的切片')
            codes = endpoint_codes(re.sub(r'\d+\s*(?:个)?(?:交易)?日\s*年化', '', q), meta, group)
            if len(codes) > 1:
                raise ValueError('请指定一个代码或按各组分别计算')
            where = {group: next(iter(codes))} if codes else {}
            return [dict(op='series', file=name, by=[group], cols=cols, where=where,
                         annual_days=stats[1] or 252)]
    if compound_request(q):
        if re.search(r'对数收益|年化|波动率|滚动|标准差|加权', q):
            raise ValueError('请分开指定简单收益连乘与其他运算')
        group, cols = series_fields(meta)
        if len(cols) != 3:
            raise ValueError('缺少逐期收益列，无法计算连乘收益')
        if re.search(r'\d{4}[-/年]|最近|[前后]\s*[\d一二三四五六七八九十]+\s*(期|天|日|个月|月)|剔除|排除|筛选', q):
            raise ValueError('请先提供指定日期窗口的切片，不能用全表连乘')
        codes = endpoint_codes(q, meta, group)
        if len(codes) > 1:
            raise ValueError('累计收益代码有歧义，请逐一指定')
        where = {group: next(iter(codes))} if codes else {}
        return [dict(op='series', file=name, by=[group], cols=cols, where=where)]
    if re.search(r'共同交易日|共同月份|对齐|最低的?交易日|最差交易日|最低.*日期|最低.*月份', q) and re.search(r'相关|最低|最差', q):
        try:
            group, cols = series_fields(meta)
        except ValueError:
            return None
        if len(cols) == 3 and (cols[2] in q or re.search('[日月](?:收益|回报)', q)):
            if re.search('斯皮尔曼|Spearman|秩相关|肯德尔|Kendall', q, re.I):
                raise ValueError('当前日期对齐工具仅支持 Pearson 相关')
            if re.search(r'最近|筛选|剔除|排除|\d{4}[-/年]|前\s*\d+\s*(期|日|个月|月|天)', q):
                raise ValueError('请先提供指定日期窗口的切片，不能用全表计算')
            return [dict(op='series', file=name, by=[group], cols=cols)]
    return None
