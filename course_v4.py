"""V4 题库与受限的数据工具。只加载题目、数据及中性字段说明。"""
import hashlib
import json
import pandas as pd
import numpy as np
from metrics import ROOT, load, tables, fit


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf8"))


BANK = {t["qid"]: t for t in read_json("bank_v4.json")}
DICT = read_json("dictionary.json")


def digest(p):
    return hashlib.sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def dictionary(paths):
    result = {}
    for name, path in paths.items():
        fields = list(load(path).columns)
        if name in DICT and path.parent == ROOT / "data":
            meta = DICT[name]
            if fields != list(meta["fields"]) or digest(path) != meta["sha256"]:
                raise ValueError(f"{name} 与课程数据版本不一致")
            result[name] = meta
        else:
            result[name] = {"fields": fields}
    return result


def resolve(qid):
    t = BANK[qid]
    paths = tables(allowed=t["files"])
    missing = set(t["files"]) - paths.keys()
    if missing:
        raise ValueError("缺少课程数据，请运行 prepare_v4.py：" + str(sorted(missing)))
    return t, dictionary(paths)


EXTRA = """
可补充下列 op。每次调用必须含 file。可用 where、exclude 字典按列与值等于或不等于筛选。
schema 返回字段用于检查缺列。audit 用 keys 数组检查联合键，cols 指定统计列，by 数组分组，
可选 extreme 为数值列名返回极值记录，双表左连接审计加 right 文件名及 dedup 布尔值（先对右表整行去重）。
分组求和、分组均值、各组和全表合计请用 audit，by 填分组字段、cols 填数值字段。audit 同时返回 groups 与 summary，total 表示数值列合计；describe 仅返回各列的整体描述统计，不能完成分组。不同取值数用 audit 的 summary 中的 unique，联合唯一性同时指定 keys。示例：{"file":"example.csv","op":"audit","by":["date"],"cols":["revenue"]}。
series 用 cols=[时间列,收盘列,可选日收益列]、by=[代码列] 计算首尾点数、区间收益、波动、日收益相关等。compound 是日收益连乘减一，worst_dates 保留全部最低收益日期。若询问切片内相邻收盘收益条数与原表日收益非缺失条数，使用 series，adjacent_returns 为切片内相邻收盘收益条数，returns 为原表日收益非缺失条数。
按日期定位首尾收盘时用 series，从同一行取日期和价格，禁止用统计众数或极值替代。
describe 可用于取范围。多问必须覆盖全部输出，涉及两个回归时应分别拟合。
"""


def execute(paths, call):
    path = paths[call["file"]]
    frame = load(path, call["by"]) if call["op"] == "series" else load(path)
    for kind in ("where", "exclude"):
        for col, val in call.get(kind, {}).items():
            mask = frame[col].astype(str).eq(str(val))
            frame = frame[mask if kind == "where" else ~mask]
    if frame.empty:
        raise ValueError("筛选后无样本")
    op = call["op"]
    if op == "schema":
        return {"fields": list(frame.columns)}
    if op not in ("audit", "series"):
        return fit(frame, call)
    cols = call.get("cols", [])
    by = call.get("by", [])
    keys = call.get("keys", [])
    if op == "series":
        if len(cols) not in (2, 3) or len(by) != 1 or len(set(by + cols)) != len(cols) + 1:
            raise ValueError("需要代码、日期、收盘及可选日收益列")
        annual_days = call.get('annual_days', 252)
        if type(annual_days) is not int or not 0 < annual_days <= 100000:
            raise ValueError('无效的年化期数')
        group, = by
        dt, price = cols[:2]
        frame = frame.copy()
        frame[group] = frame[group].astype("string").str.strip()
        dates = pd.to_datetime(frame[dt].astype("string"), errors="coerce", format="mixed")
        invalid = frame[group].isna() | frame[group].eq("") | dates.isna()
        if invalid.any():
            row = frame.loc[invalid].iloc[0]
            raise ValueError(f"代码 {row[group]} 日期 {row[dt]} 缺失或无效，无法确定时间窗口")
        frame[dt] = dates
        repeated = frame.duplicated([group, dt])
        if repeated.any():
            row = frame.loc[repeated].iloc[0]
            raise ValueError(f"重复时间键 {row[group]} {row[dt]}，无法确定唯一收盘")
        if frame[group].nunique() > 12:
            raise ValueError("组数超限")
        if len(cols) == 3:
            returns = pd.to_numeric(frame[cols[2]], errors="coerce")
            if (frame[cols[2]].notna() & ~np.isfinite(returns)).any():
                raise ValueError("日收益含无效数值")
            frame[cols[2]] = returns
        out = {}
        for code, part in frame.sort_values(dt).groupby(group):
            prices = pd.to_numeric(part[price], errors="coerce")
            first, last = prices.iloc[0], prices.iloc[-1]
            start, end = str(part[dt].iloc[0])[:10], str(part[dt].iloc[-1])[:10]
            for date, value in ((start, first), (end, last)):
                if not np.isfinite(value):
                    raise ValueError(f"{code} {date} 端点缺价，无法计算区间收益")
            if first == 0:
                raise ValueError(f"{code} {start} 首价为零，无法计算区间收益")
            ratio = last / first
            stats = dict(start=start, end=end, first=float(first), last=float(last), n=len(part),
                         first_key={group: code, dt: start}, last_key={group: code, dt: end},
                         adjacent_returns=int((np.isfinite(prices) & np.isfinite(prices.shift())
                                               & prices.shift().ne(0)).sum()), simple=float(ratio-1),
                         log=float(np.log(ratio)) if min(first, last) > 0 else None)
            out[code] = stats
            if len(cols) == 3:
                values = part[cols[2]].dropna()
                stats["returns"] = len(values)
                if len(values):
                    dates = part.loc[part[cols[2]].eq(values.min()), dt].dt.strftime("%Y-%m-%d").tolist()
                    stats.update(minimum=float(values.min()), worst=dates[0], worst_dates=dates,
                                 mean=float(values.mean()))
                if len(values) == len(part):
                    stats.update(compound=float((1 + values).prod() - 1),
                                 first_return=float(values.iloc[0]),
                                 after_first=float((1 + values.iloc[1:]).prod() - 1))
                if len(values) >= 2:
                    stats.update(std=float(values.std()), annual=float(values.std()*np.sqrt(annual_days)),
                                 se=float(values.sem()))
        result = dict(groups=out, fields=dict(group=group, date=dt, price=price))
        if len(cols) == 3:
            wide = frame.pivot(index=dt, columns=group, values=cols[2]).dropna()
            corr = wide.corr()
            common_dates = int(frame.groupby(dt)[group].nunique().eq(len(out)).sum())
            result.update(common_dates=common_dates, common=len(wide), corr=corr.astype(object).where(corr.notna(), None).to_dict())
        return result
    result = {"n": len(frame), "missing": frame.isna().sum().to_dict()}
    if call.get("detail") == "means":
        pair = frame[cols].dropna()
        if len(pair) == 0 or (pair[cols[0]] <= 0).any():
            raise ValueError('需要成对非缺失的正数及对应自然对数')
        restored = np.exp(pair[cols[1]])
        if not np.isfinite(restored).all():
            raise ValueError('对数还原值超出计算范围')
        error = float((restored - pair[cols[0]]).abs().max())
        # Check whether rounding the recovered levels reproduces the stored values.
        scale = next((d for d in range(9) if (pair[cols[0]].round(d) == pair[cols[0]]).all()), None)
        match = np.allclose(restored, pair[cols[0]], rtol=1e-6, atol=1e-10)
        if scale is not None:
            match = match or (restored.round(scale) == pair[cols[0]]).all()
        result['paired'] = dict(n=len(pair), arithmetic=float(pair[cols[0]].mean()),
                                compatible=bool(match), max_error=error,
                                log_mean=float(pair[cols[1]].mean()), geometric=float(np.exp(pair[cols[1]].mean())))
    if keys:
        def inspect(df):
            return dict(rows=len(df), unique=len(df.drop_duplicates(keys)),
                        examples=df.loc[df.duplicated(keys),keys].head(4).to_dict("records"))
        result["left"] = inspect(frame)
        if not call.get("right"):
            complete = frame[keys].dropna()
            result["joint"] = dict(rows=len(complete), unique=len(complete.drop_duplicates()),
                                   marginal={k: int(frame[k].nunique()) for k in keys},
                                   counts={k: int(complete[k].nunique()) for k in keys})
            if call.get("detail") == "panel":
                counts = complete.groupby(keys[0])[keys[1]].nunique()
                if counts.empty:
                    raise ValueError('没有完整的面板键')
                result['joint'].update(min_periods=int(counts.min()), max_periods=int(counts.max()))
        if call.get("right"):
            right = load(paths[call["right"]])
            if frame[keys].isna().any().any() or right[keys].isna().any().any():
                raise ValueError('匹配键存在缺失，请明确缺失键的处理方式后再连接')
            result["right"] = inspect(right)
            if call.get("dedup"):
                right = right.drop_duplicates()
            # 汇总键频次，避免真的生成多对多连接的大表。
            left_n = frame.groupby(keys, dropna=False).size()
            right_n = right.groupby(keys, dropna=False).size().reindex(left_n.index, fill_value=0)
            result['multiplicity'] = dict(
                matched_keys=int((right_n > 0).sum()),
                many_to_many=int(((left_n > 1) & (right_n > 1)).sum()),
                max_pairs=int((left_n * right_n).max()))
            result.update(right_used=len(right), unmatched=int(left_n[right_n==0].sum()),
                          inner=int(left_n @ right_n), left_join=int(left_n @ right_n.clip(lower=1)))
    def summary(part):
        result = {"n": len(part)}
        for c in cols:
            v = part[c].dropna()
            info = {"unique": v.nunique(), "missing": len(part)-len(v)}
            if len(v) and pd.api.types.is_numeric_dtype(v):
                info.update(total=float(v.sum()), mean=float(v.mean()), median=float(v.median()),
                            min=float(v.min()), max=float(v.max()))
            if v.nunique() <= 8:
                info["values"] = list(map(str, v.unique()))
            result[c] = info
        return result
    result["summary"] = summary(frame)
    if by:
        groups = frame.groupby(by[0] if len(by)==1 else by, dropna=False)
        if groups.ngroups > 150:
            raise ValueError("分组超过 150 组")
        result["groups"] = {str(k): summary(part) for k, part in groups}
    if call.get("extreme"):
        c = call["extreme"]
        if not pd.api.types.is_numeric_dtype(frame[c]) or frame[c].notna().sum()==0:
            raise ValueError(f'{c} 没有可定位的数值极值')
        maximum = frame[frame[c]==frame[c].max()]
        if len(maximum)>150:raise ValueError('并列极值记录超过 150 条，请先筛选范围')
        result["maximum"] = maximum.astype(object).where(pd.notna(maximum),None).to_dict("records")
    return result
