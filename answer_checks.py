"""Rebuild supported causal claims from the question and the actual fit."""
import re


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
