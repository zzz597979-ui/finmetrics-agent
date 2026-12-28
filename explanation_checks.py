"""Narrow checks for unsupported inferences in generated explanations."""
import re


def explanation_check(question, reply):
    """Return a revised draft and explicit edits. Never assert full verification."""
    edits = []
    # Pin each edit to an identifiable claim. Leave conditional statements alone.
    def revise(pattern, replacement, reason):
        nonlocal reply
        def sub(match):
            prior = reply[:match.start()]
            fragment = re.split(r'[。！？；\n]', prior)[-1]
            if re.search(r'(?:不会|不必|没有|不可|不应当|不意味着|不能得出|无法断定|举例|除非|并非|不能说|不能认为|并不意味着|不代表|不意味着|错误说法|假设|例如|如果|当|若|可能|未必|并不|不一定|只有|不是|并非只要|不应|不能|不足以|无论|反例|正时|负时|为正|为负|正相关|负相关|正自相关|负自相关|正的|负的|仅当|则|不必然|并不一定)', fragment):
                return match[0]
            edits.append(dict(reason=reason, original=match[0], correction=replacement))
            return replacement
        reply = re.sub(pattern, sub, reply)

    if (re.search('合并|连接|匹配键|多对多', question) and re.search('风险|一定|必然|多对多', question)
            and not re.search('高值|低值|仅重复|举例|假设|举一个|若|如果', question)):
        revise(r'(?<!不)(?:均值|平均值)(?:、合计等统计量)?(?:必然|一定|都会|会|均会|总是|将|必然会|一定会)?(?:被放大|变大|增大|上升|升高|提高|增加)(?=[。；，！\n]|$)',
               '均值可能上升、下降或不变，方向取决于各记录的重复权重',
               '重复配对改变权重，不能由行数推出均值方向')
    if re.search(r'DID|双重差分|平行趋势|政策前|处理前', question, re.I):
        revise(r'(?:政策|处理|干预)(?:时点)?前(?:至少有|只有|仅有|只需|仅需|有)?(?:一|1)(?:个)?(?:期|时点)(?:数据|观测)?(?:就|即|也|便|已经)?(?:可以|足以|可|能)检验(?:政策前|处理前|前|平行)趋势',
               '检验前趋势至少需要两个可比的处理前时点，单个时点只能比较水平',
               '一个时点不能识别变化')
    if '截距' not in question and '斜率' in question and 'Cov(' in question:
        revise(r'若\s*E\([εϵ]\)\s*=\s*0\s*则截距也偏离',
               '当 E(ε)=0 时，截距是否偏离还取决于斜率偏差与 E(X) 的乘积',
               '截距极限还依赖解释变量的均值')
    if re.search(r'自相关|序列相关', question) and '标准误' in question:
        if not re.search('正相关|负相关|正自相关|负自相关|正序列|负序列|协方差|相关系数', question):
            revise(r'(?<![不会])(?:会|必然会?|一定会?|总是|将)(?:低估|高估)(?:真实)?(?:标准误|均值方差|方差)(?=[。；，！\n]|$)(?:[，、](?:导致|使)[^。；\n]+)?',
                   '遗漏跨期协方差。总和为正时低估标准误，为负时高估，总和为零时抵消。仅凭自相关无法确定方向',
                   '题干未限定协方差方向')
    return reply, edits


def evidence_conflicts(question, reply, fits):
    """Flag explicit contradictory point estimates. Never infer an unstated model or unit."""
    text = reply.replace('−', '-').replace('**', '').replace(chr(96), '')
    number = r'([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d+)?)(?![\d.eE%％])'
    issues = []
    if '标准误' in question and re.search('协方差|自相关', question):
        opening = re.match(r'\s*(?:结论[：:]\s*)?(偏大|偏小)[。！]', text)
        if opening:
            other = '偏小' if opening[1] == '偏大' else '偏大'
            if re.search(r'(?:独立标准误|独立公式算出的标准误|按独立假设计算的标准误)(?:相对真实值)?[，,]?(?:则|会)?' + other, text):
                issues.append('首句与正文对独立公式标准误的方向判断相反，请核对协方差项')

    def check(label, pattern, expected):
        for match in re.finditer(pattern + number, text):
            before = re.split(r'[。；！？\n]', text[:match.start()])[-1]
            if re.search(r'假设|如果|例如|并非|不是|不能|反例|若|假如', before):
                continue
            literal = match[1]
            try:
                value = float(literal)
                mantissa, _, exponent = literal.lower().partition('e')
                precision = len(mantissa.partition('.')[2]) - int(exponent or 0)
                tolerance = 0.5 * 10.0 ** (-precision)
            except (ValueError, OverflowError):
                continue
            if abs(expected - value) > tolerance + 1e-12:
                issues.append(f'{label} 原答写作 {literal}，工具结果为 {expected:.10g}，请核对取值和符号')
                break

    regressions = [(c, r) for c, r in fits if c.get('op') == 'ols']
    if len(regressions) > 1 and re.search('共同完整|共同样本|同一样本|相同样本', question):
        sizes = {r.get('n') for _, r in regressions}
        samples = {r['sample_id'] for _, r in regressions if 'sample_id' in r}
        if len(sizes) > 1 or len(samples) > 1:
            issues.append('要求共同样本，但两式实际估计行不同，需统一排缺后重新估计')
    if re.search('共同交易日|共同月份|按日期对齐', question) and '相关系数' in question:
        if (re.search(r'相关系数\s*(?:为|是|=|约为)\s*' + number, text)
                and fits and all(c['op'] in ('audit', 'describe') for c, _ in fits)):
            issues.append('现有工具只有汇总统计，无法核验共同日期上成对收益的相关系数')
    if len(fits) == 1:
        spec, result = fits[0]
        did_request = not re.search(r'百分点|百分|乘以|×|倍|标准化', question)
        did_pattern = r'原始\s*DID\s*(?:为|等于|=|约为)\s*'
        if spec['op'] == 'raw_did' and did_request:
            check('原始 DID', did_pattern, result['DID'])
        if (spec['op'] == 'audit' and did_request and len(spec.get('by', [])) == 2
                and len(spec.get('cols', [])) == 1 and '四格' in question
                and re.search(r'处理组[（(]\s*\w+\s*=\s*1[）)]前后变化减对照组', question, re.ASCII)):
            # Only use an explicit 0/1 treatment-by-period layout, never assume missing cells are zero.
            treatment, period = spec['by']
            y = spec['cols'][0]
            groups = result.get('groups', {})
            keys = ('(1, 1)', '(1, 0)', '(0, 1)', '(0, 0)')
            if (set(keys) == set(groups) and re.search('处理组[（(]\\s*' + re.escape(treatment) + r'\s*=\s*1', question)
                    and re.fullmatch(r'post\d*|after|later', period, re.I)):
                means = [groups[k].get(y, {}).get('mean') for k in keys]
                if all(isinstance(x, (int, float)) for x in means):
                    a, b, c, d = means
                    check('原始 DID', did_pattern, (a - b) - (c - d))
        if spec['op'] == 'ols' and not spec.get('fe') and result.get('estimates'):
            estimates = next(iter(result['estimates'].values()))
            for term in spec.get('x', []):
                if term in estimates:
                    pattern = (r'(?<![a-zA-Z0-9_:])' + re.escape(term)
                               + r'\s*(?:的)?(?:回归)?(?:系数|斜率)\s*(?:为|等于|=|约为)\s*')
                    check(term + ' 系数', pattern, estimates[term]['coef'])
    return issues
