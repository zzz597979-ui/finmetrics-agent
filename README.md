# FinMetrics 金融计量分析 Agent

本仓库整理自小组长交给 C 的 FinMetrics 程序包。它是一个在本机运行的计量分析助手：模型负责理解题目、选择受限的统计工具和组织中文回答；NumPy、pandas、SciPy 负责实际计算。当前版本包含网页界面、离线计算、DeepSeek 接口、批量评测和运行记录。

## V4 课程评测分支

本分支的当前题库是 `bank_v4.json`，字段说明和数据摘要位于 `dictionary.json`。两批各 50 题，各含 30 道附表任务。题目结构、评分和对照实验见组内实施方案。旧版 `questions/`、`evaluation/`、`*_SELF.csv` 和原批量按钮仅供 V3 追溯。请勿将整个仓库交给外部系统。

使用 Python 3.12，安装 requirements.txt 中的依赖。指数切片仅在本地生成，首次恢复可使用课程原表及 `python -m pip install openpyxl==3.1.5`，再运行 `python prepare_v4.py "老师资料根目录"`。该步骤重新生成新增的五份输入，需使用同一版原始资料。

- `python test_v4.py` 检验题库、分工、工具、字典和模拟接口。原 `python verify.py` 保留 V3 回归测试。
- `python app.py --open` 可浏览 V4 题目、资料和离线示例。完整选题试跑使用已配置的在线模型，可能产生费用。
- `python run_v4.py --phase 1 --owner A` 默认只校验。批次可选 1、2，A 在固定环境独立完成整批 50 题，B、D 分别用各自固定的对照系统跑相同 50 题，C 只汇总。使用 --export 从已有 SELF 记录重建 A_SELF.csv，不要在程序导出表上直接判分。仅在冻结版本和确认费用后附加 `--live`，再按本机提示确认。保留 runs_v4 中的首次记录。
- `python collect_v4.py "三张记录表及原答目录" 1 --save` 校验本批分工，输出合并表与分歧题号。用前需有相应的组内记录表。

### 实验设计和结果状态

三方接收相同的题干、按题授权的数据和字段字典。以单题独立会话比较两套现成工具和自研系统，同时追踪选表、变量处理、估计、检验、解释和异常识别。如使用不同底层模型，比较对象为系统组合。正式成绩及分歧分析尚待实测，离线测试不能计入测评得分。

## V3 历史版本说明

- `A_SELF.csv` 有 38 道题，`C_SELF.csv` 有 12 道题；交接包中的 50 行均为“待测”，并非正式测评结果。
- `questions/` 是程序当前批量评测使用的 50 道题；`evaluation/` 是 C 已完成的独立 50/100 题 Markdown 题库。两者的编号和数据路径不同，**Markdown 题库尚未自动接入程序**。
- `data/` 含 7 个随交接包提供的 CSV。使用和对外提交前应复核每份数据的来源与授权。
- `verify.py` 提供离线数值、权限限制、模拟模型接口与重试检查。运行它会在本机生成 `logs/offline/`，不会改写两张基线记录表。

## 本地启动

使用 Python 3.12。在本机 `python` 指向 3.12；若你的机器使用 `py` 启动器，可相应替换：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe verify.py
.venv\Scripts\python.exe app.py --open
```

最后一条命令启动本地网页。离线模式可以试算包含 CSV 文件名的数据题；概念题需要连接模型。联网运行可使用 `启动DeepSeek.bat`，在本机输入 API Key。`正式测试C.bat` 是 C 的 12 题正式测试入口，会产生 API 费用并写入本地记录；运行前应确认题目、模型、评分规则和授权数据版本。不要把密钥写进代码、题目、日志或提交记录。

## 程序流程

1. `app.py` 在 `127.0.0.1` 提供网页和 API；`index.html` 是当前界面。
2. `agent.py` 读取允许使用的数据文件和字段，请求模型给出 JSON 工具计划；离线模式用规则识别有限的题型。
3. `checks.py` 检查工具参数与题目约束；`metrics.py` 执行描述统计、相关系数、VIF、OLS、稳健/聚类标准误、DID 等计算。
4. 模型根据工具的实际输出形成答案。工具计划无效时最多修正一次；运行结果记录耗时、Token、错误和步骤。
5. `batch.py` 处理 A/C 的基线记录表；`desk.py` 提供 A 的网页批量任务、记录查看和人工评分。

## 目录

| 路径 | 作用 |
| --- | --- |
| `agent.py`, `checks.py`, `metrics.py` | Agent 编排、约束检查与计量计算 |
| `app.py`, `desk.py`, `index.html`, `static/` | 本地网页 |
| `batch.py`, `run_c.py`, `*.bat` | 批量及启动入口 |
| `questions/`, `data/` | 程序当前题目与随包数据 |
| `evaluation/` | C 的独立 50/100 题题库 |
| `A_SELF.csv`, `C_SELF.csv` | 未测试的基线记录表 |

## 已知边界

这是课程实验原型，不是通用的自动科研系统。离线解析只支持部分数据题；概念题依赖模型。当前程序没有自动核对 Markdown 标准答案或自动评分，评分仍需统一规则和人工复核。网页可见 A 的批量记录，C 的正式测试通过独立脚本进行。正式日志、答案和本机配置已由 `.gitignore` 排除，提交实验材料前需单独检查隐私、密钥和数据授权。
