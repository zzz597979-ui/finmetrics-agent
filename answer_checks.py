"""Compute supported contrasts and bound interpretations to the available evidence."""
import math
import re


def serial_mean(question):
    """Recognize an explicit sequence with an equal-weight mean and independent-SE question."""
    if not (re.search('自相关|序列相关', question) and '独立' in question and '标准误' in question
            and re.search('均值|平均值', question)):
        return None
    # A risk question may describe calculating an SE without asking for its value.
    # Only consume the SE reference inside the risk clause. A second reference
    # may request an actual estimate, which this local calculation cannot supply.
    risk = r'标准误(?:时|会|可能|有|的|带来|导致|存在|，|,|\s)*(?:有何|有什么|什么|哪些|何种)?(?:风险|问题|后果|影响)'
    intent, matched = re.subn(risk, '', question)
    if not matched or '标准误' in intent:
        return None
    if re.search(r'加权|百分|%|％|置信区间|检验统计量|正自相关|负自相关|协方差为|正序列相关|负序列相关', intent):
        return None
    number = r'[+\-−]?(?:\d+(?:\.\d+)?|\.\d+)'
    sequences = list(re.finditer(
        r'(?:(\d+|[一二三四五六七八九十])期(?:分别)?)?(?:为|是|[:：])\s*(' +
        number + r'(?:\s*[、,，]\s*' + number + r')+)\s*(?=[。；，,？]|$)', question))
    if len(sequences) != 1:
        return None
    seq = sequences[0]
    values = [float(x.replace('−', '-')) for x in re.findall(number, seq[2])]
    if seq[1]:
        expected = int(seq[1]) if seq[1].isdigit() else '一二三四五六七八九十'.index(seq[1]) + 1
        if expected != len(values):
            raise ValueError('题中期数与列出的数值数量不符')
    mean = math.fsum(values) / len(values)
    return dict(values=values, periods=len(values), mean=mean)


def serial_mean_answer(item, digits):
    values = ' + '.join(f'({v})' if v < 0 else str(v) for v in item['values'])
    mean = f"{item['mean']:.{digits}f}"
    return (f"时间均值 = ({values}) / {item['periods']} = {mean}。"
            "均值方差为 [Σ Var(bₜ) + 2Σ_{s<t} Cov(bₛ,bₜ)] / T²。"
            "按各期独立计算标准误会漏掉跨期协方差，可能使显著性判断失真。"
            "协方差总和为正时会低估标准误，为负时会高估，总和为零时该项抵消。"
            "仅知存在自相关，不能确定方向。")


def nested_comparison(question, fits):
    """Keep the subtraction order, the displayed sign and the interpretation together."""
    if len(fits) != 2 or not any(call.get('association') for call, _ in fits):
        return None
    (short_call, short), (long_call, long) = sorted(fits, key=lambda pair: len(pair[0]['x']))
    if short['sample_id'] != long['sample_id'] or short['n'] != long['n']:
        raise ValueError('两次回归的实际样本不同，无法核对系数变化')
    association = long['association']
    target, control = association['target'], association['control']
    reduced = short['estimates']['classic'][target]['coef']
    full = long['estimates']['classic'][target]['coef']
    effect = long['estimates']['classic'][control]['coef']
    if not math.isclose(reduced - full, association['slope'] * effect, rel_tol=1e-7, abs_tol=1e-10):
        raise ValueError('系数差与辅助回归的分解不一致')
    short_first = fits[0][0] == short_call
    short_minus_long = not short_first
    order = re.search(r'(短模型|长模型|第一次|第二次|前者|后者|加入前|加入后|删除前|删除后)\s*(?:系数)?\s*(?:减去?|[-−])', question)
    if order:
        first = order[1]
        if first in ('短模型', '加入前', '删除后'):
            short_minus_long = True
        elif first in ('长模型', '加入后', '删除前'):
            short_minus_long = False
        else:
            short_minus_long = short_first == (first in ('第一次', '前者'))
    return dict(term=target, control=control, y=long_call['y'], n=long['n'],
                short_x=short_call['x'], long_x=long_call['x'], short_coef=reduced, long_coef=full,
                short_minus_long=reduced-full, short_first=short_first, short_on_left=short_minus_long,
                difference=(reduced-full if short_minus_long else full-reduced),
                control_coef=effect, pearson=association['pearson'], partial_slope=association['slope'])


def nested_answer(question, item, digits):
    target, control = item['term'], item['control']
    short, long = item['short_coef'], item['long_coef']
    short_label, long_label = f'不含 {control}', f'含 {control}'
    models = [(short_label, short), (long_label, long)]
    if not item['short_first']:
        models.reverse()
    lines = [f"在相同的 {item['n']} 个观测上估计含截距 OLS。{target} 的系数" +
             '，'.join(f'{label} 时为 {value:.{digits}f}' for label, value in models) + '。']
    left, right = (short_label, long_label) if item['short_on_left'] else (long_label, short_label)
    delta = item['difference']
    displayed = round(delta, digits) or 0.0
    lines.append(f"按未舍入估计值计算，{left}的系数 − {right}的系数 = {displayed:.{digits}f}。")
    if re.search(r'解释|原因|为什么|为何|变化|升降|增减', question):
        r, slope, effect = item['pearson'], item['partial_slope'], item['control_coef']
        relation = '正相关' if r > 0 else '负相关' if r < 0 else '线性相关为零'
        direction = '正向' if effect > 0 else '负向' if effect < 0 else '零'
        change = '偏高' if short > long else '偏低' if short < long else '相同'
        lines.append(f"{control} 与 {target} 在样本中{relation}（Pearson r={r:.4f}）。"
                     f"控制其他变量后，{control} 对 {item['y']} 的估计系数为 {effect:.6f}，呈{direction}关系。")
        lines.append(f"将 {control} 对短模型的解释变量回归，{target} 的系数为 {slope:.6f}。"
                     f"该系数与 {control} 在长模型中的系数相乘，等于短模型系数减长模型系数。"
                     f"因此，遗漏 {control} 时，{target} 的估计相对长模型{change}。")
    if '总体偏误' in question:
        lines.append('不能直接称为总体偏误。两次估计的差异反映样本中模型设定的变化，判断总体偏误还需明确真实模型和估计目标。')
    theory = re.search(r'理论偏误\s*([+-]?\d+(?:\.\d+)?)', question)
    if theory:
        value = float(theory[1])
        lines.append(f"与理论偏误 {value:.{digits}f} 相比，计算值减理论值为 {delta-value:.{digits}f}。")
    return '\n'.join(lines)


def collider_answer(question, fits, digits):
    if '对撞点' not in question:
        return None
    target = re.search(r'([a-zA-Z_]\w*)\s*(?:的\s*)?系数', question, re.ASCII)
    truth = re.search(r'真值\s*(?:为|=|是)?\s*([+-]?\d+(?:\.\d+)?)', question)
    if not target or not truth:
        return None
    term = target[1]
    matches = [(c, r) for c, r in fits if c['op'] == 'ols' and term in c['x']]
    if len(matches) != 1:
        raise ValueError('缺少唯一的目标系数估计')
    call, result = matches[0]
    method, estimates = next(iter(result['estimates'].items()))
    value = estimates[term]['coef']
    reference = float(truth[1])
    diff = value - reference
    direction = '高于' if diff > 0 else '低于' if diff < 0 else '等于'
    model = call['y'] + ' ~ ' + ' + '.join(call['x'])
    lines = [f"含截距回归 {model}（N={result['n']}）中，{term} 的系数为 {value:.{digits}f}，"
             f"{direction}模拟真值 {reference:.{digits}f}，估计值减真值为 {diff:.{digits}f}。",
             "题设给定对撞点。控制共同结果可能打开原本阻断的非因果路径，偏误方向取决于具体机制。"]
    sources = {'结果': f"estimates.{method}.{term}.coef", '比较': truth[0], '解读': '对撞点'}
    # Only a stated equation for a control may supply named parents.
    equations = re.findall(r'([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*(?:\s*[+-]\s*[A-Za-z_]\w*)+)', question, re.ASCII)
    for name, rhs in equations:
        if name in call['x'] and name != term and term in re.findall(r'\w+', rhs, re.ASCII):
            sources['生成式'] = f'{name} = {rhs}'
            lines.append(f"题设生成式为 {sources['生成式']}。")
            break
    else:
        lines.append("仅凭这次回归无法确定对撞点的具体父变量。")
    return '\n'.join(lines), sources
