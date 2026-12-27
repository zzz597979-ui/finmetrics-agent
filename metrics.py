"""Controlled numerical tools. No eval, shell, or formula interpreter."""
import hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

def location(name=""):
    if DATA.is_symlink() or DATA.resolve().parent != ROOT:
        raise ValueError("数据目录不能重定向")
    p = (DATA / name).resolve()
    if not p.is_relative_to(DATA.resolve()) or not p.is_dir():
        raise ValueError("仅可访问项目 data 目录")
    return p

def tables(folder="", allowed=None):
    p = location(folder)
    return {x.name:x for x in p.glob("*.csv") if x.is_file() and x.resolve().parent==p
            and (allowed is None or x.name in allowed)}

def load(path, text_columns=()):
    if path.stat().st_size > 15_000_000:
        raise ValueError("CSV 超过 15 MB")
    return pd.read_csv(path,encoding="utf-8-sig",dtype={name: str for name in ("Indexcd", *text_columns)})

def fit(frame, spec):
    op=spec['op']
    y=spec.get("y","")
    terms=spec.get("x",[])
    fe=spec.get("fe",[])
    group=spec.get("cluster","")
    cols=spec.get("cols",[])
    if op=="did":
        terms=[spec.get("treat","")+":"+spec.get("post","post")]
        if len(fe)!=2 or not group:
            raise ValueError("DID 需要单位、时间固定效应和聚类列")
    factors=[f for term in terms for f in term.split(":")]
    needed=list(dict.fromkeys(cols+fe+factors+([group] if group else [])+([y] if y else [])))
    missing=[c for c in needed if c not in frame]
    if missing: raise ValueError(f"找不到列 {missing}。可用字段为 {', '.join(frame.columns)}")
    if op=="describe":
        if not cols: raise ValueError("请指定统计列")
        return {c:{**{k:(None if pd.isna(v) else v) for k,v in frame[c].describe().to_dict().items()},"unique":int(frame[c].nunique()),
                   "missing":int(frame[c].isna().sum())} for c in cols}
    if op=="corr":
        if len(cols)<2: raise ValueError("相关分析至少需要两列")
        if not all(pd.api.types.is_numeric_dtype(frame[c]) for c in cols):
            raise ValueError('相关分析的字段必须为数值列')
        corr=frame[cols].corr()
        return corr.astype(object).where(pd.notna(corr),None).to_dict()
    df=frame[needed].dropna()
    n=len(df)
    if op=="vif":
        if len(cols)<2: raise ValueError("VIF 至少需要两列")
        r=df[cols].corr().to_numpy()
        if np.linalg.matrix_rank(r)<len(cols): raise ValueError("完全共线或常数列")
        return {"n":n,"VIF":dict(zip(cols,np.diag(np.linalg.inv(r)))),"corr":df[cols].corr().to_dict()}
    if op=="raw_did":
        if len(cols)!=2 or len(set(cols))!=2 or not y or y in cols:
            raise ValueError("双差需要两个不同的分组字段和一个因变量")
        t,s=cols
        if any(set(df[c])!={0,1} for c in cols):
            raise ValueError("双差分组必须为 0/1，且两组均有记录")
        m=df.groupby([t,s])[y].mean().unstack()
        if m.isna().any().any():raise ValueError("双差缺少有效分组均值")
        effect=(m.loc[1,1]-m.loc[1,0])-(m.loc[0,1]-m.loc[0,0])
        return {"n":n,"means":m.to_dict(),"DID":effect,"DID_x100":100*effect}
    if op not in ("ols","did") or not terms or not y:
        raise ValueError("回归须指定 y 和 x")
    if len(set(terms))!=len(terms) or len(terms)>32 or len(fe)>2 or sum(df[c].nunique() for c in fe)>350:
        raise ValueError("重复变量或模型维度超出限制")
    def col(c):return df[c].to_numpy(float)
    z=np.column_stack([np.ones(n)]+[np.prod([col(c) for c in term.split(":")],axis=0) for term in terms]
        +[pd.get_dummies(df[c],drop_first=True,dtype=float).to_numpy() for c in fe])
    v=col(y)
    k=z.shape[1]
    if n<=k or not np.isfinite(z).all() or not np.isfinite(v).all() or np.linalg.matrix_rank(z)<k:
        raise ValueError("样本不足、非有限值或完全共线")
    pinv=np.linalg.pinv(z)
    b=pinv@v
    e=v-z@b
    rss=e@e
    inv=pinv@pinv.T
    hat=(pinv.T*z).sum(axis=1)
    out={"n":n,"excluded":len(frame)-n,"FE":fe,"R2":1-rss/np.sum((v-v.mean())**2),"estimates":{}}
    out["sample_id"] = hashlib.sha256(df.index.to_numpy(dtype="<i8").tobytes()).hexdigest()
    if spec.get('association'):
        target, control = spec['association']
        if target == control or any(c not in terms or ':' in c for c in (target, control)):
            raise ValueError('关联核验需要两个不同的主效应变量')
        # Regress the added control on the reduced design, including its intercept.
        reduced = np.delete(z, terms.index(control) + 1, axis=1)
        slope = np.linalg.lstsq(reduced, col(control), rcond=None)[0][terms.index(target) + 1]
        out['association'] = dict(target=target, control=control,
                                  pearson=float(df[target].corr(df[control])), slope=float(slope))
    for method in (["cluster"] if group else spec.get("se",["classic"])):
        if method=="classic":cov=inv*rss/(n-k)
        elif method in ("HC0","HC1","HC2","HC3"):
            w={"HC0":1,"HC1":n/(n-k),"HC2":1/(1-hat),"HC3":1/(1-hat)**2}[method]
            cov=(pinv*(e**2*w))@pinv.T
        elif method=="cluster" and group:
            scores=pd.DataFrame(z*e[:,None]).groupby(df[group].to_numpy()).sum().to_numpy()
            g=len(scores)
            if g<2:raise ValueError("聚类数不足")
            out["clusters"]=g
            cov=inv@scores.T@scores@inv*(g/(g-1))*((n-1)/(n-k))
        else:raise ValueError("不支持的标准误类型")
        estimates={}
        for i,c in enumerate(["const"]+terms):
            se=np.sqrt(max(cov[i,i],0))
            t=b[i]/se
            p=2*(stats.norm.sf(abs(t)) if method!="classic" else stats.t.sf(abs(t),n-k))
            estimates[c]={"coef":b[i],"se":se,"t":t,"p":p}
        out["estimates"][method]=estimates
        if spec.get("peak"):
            c=spec["peak"]
            i,j=terms.index(c)+1,terms.index(c+":"+c)+1
            a,h=b[i],b[j]
            grad=np.array([-1/(2*h),a/(2*h*h)])
            delta_se=np.sqrt(grad@cov[np.ix_([i,j],[i,j])]@grad)
            margin=1.96*delta_se
            out["peak_details"]={"se_method":method,"delta_se":delta_se,"critical":1.96,"margin":margin}
            out["peak"]=[-a/(2*h),-a/(2*h)-margin,-a/(2*h)+margin]
    if spec.get("bp"):
        u=e**2
        lm=n*(1-np.sum((u-z@(pinv@u))**2)/np.sum((u-u.mean())**2))
        out["BP"]={"aux_R2":lm/n,"df":k-1,"LM":lm,"p":stats.chi2.sf(lm,k-1)}
    if not out["estimates"]:raise ValueError("需要至少一种标准误")
    return out
