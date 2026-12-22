import os,sys,runpy,getpass
from pathlib import Path
key=os.getenv("DEEPSEEK_API_KEY") or getpass.getpass("请在本机粘贴 DeepSeek API Key（输入不显示），按回车继续 > ").strip()
if not key:raise SystemExit("未输入密钥，已退出")
os.environ.pop("DEEPSEEK_API_KEY",None)
os.environ.update(FIN_BASE="https://api.deepseek.com",FIN_MODEL="deepseek-flash",FIN_KEY=key)
if "--formal" in sys.argv:
    if input("确认已获数据与费用授权，提交 A 的 38 题？输入 RUN 才开始 > ")=="RUN":
        from batch import batch
        batch("A",True)
else:
    sys.argv=["app.py","--open"]
    runpy.run_path(str(Path(__file__).with_name("app.py")),run_name="__main__")
