"""Ten-question pilot. Never writes formal answers, scores or version lock."""
import csv
import getpass
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import agent
from metrics import ROOT

IDS = (32, 45, 47, 49, 50, 54, 57, 65, 72, 75)
MODEL = 'deepseek-flash'


def prepare():
    with (ROOT/'A_SELF.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = {r['qid']: r['data_file'] for r in csv.DictReader(f)}
    tasks = []
    for i in IDS:
        qid = f'Q{i}'
        q = (ROOT/'questions'/f'{qid}.txt').read_text(encoding='utf-8-sig')
        files = [rows[qid]] if rows[qid] else []
        tables = agent.select_tables(q, allowed=files, live=True)
        for path in tables.values():
            agent.load(path)
        if not q.strip() or not q.startswith(qid):
            raise ValueError(qid + ' 题干异常')
        tasks.append((qid, q, files))
    return tasks


def pilot(tasks, folder):
    folder.mkdir(parents=True, exist_ok=False)
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in [ROOT/n for n in ('agent.py','checks.py','metrics.py','pilot_a.py')]}
    (folder/'manifest.json').write_text(agent.dump(dict(code=hashes, model=MODEL,
        questions=[t[0] for t in tasks], purpose='A 试测，独立于正式评分')), encoding='utf8')
    with (folder/'summary.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['题号','状态','耗时秒','Token','重试','工具数','判分','备注'])
        for i, (qid, q, files) in enumerate(tasks, 1):
            print(f'{i}/{len(tasks)}  {qid}  请求中…', flush=True)
            r = agent.run(q, allowed=files, live=True)
            (folder/f'{qid}.json').write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding='utf8')
            ok = r['status'] == '完成'
            writer.writerow([qid,r['status'],r['seconds'],r['tokens'],r['retries'],
                             len(r['steps']),'','待复核' if ok else '查看本题 JSON'])
            f.flush()
            print(r['status'],r['seconds'],'秒', r['tokens'],'Tokens',flush=True)
            if not ok:
                print(r['reply'])
                if not r['tokens']:
                    print('未获取有效用量，停止后续请求以免重复扣费。')
                    break


def check(tasks):
    from tempfile import TemporaryDirectory
    def mock(messages):
        if messages[0]['content'] != agent.SCHEMA:
            return 'mock', 1
        q = messages[1]['content'].split('\n可用字段')[0]
        files = agent.select_tables(q, live=True)
        return agent.dump({'calls': agent.offline(q, files)} if files else {'text':'mock'}), 1
    with TemporaryDirectory() as tmp, patch.object(agent, 'ask', side_effect=mock):
        folder = Path(tmp)/'mock'
        pilot(tasks, folder)
        for qid, _, files in tasks:
            r = json.loads((folder/f'{qid}.json').read_text(encoding='utf8'))
            assert r['status']=='完成' and bool(r['steps'])==bool(files), qid
    print('模拟流程通过，未联网。')


def authenticate():
    candidate = os.getenv('DEEPSEEK_API_KEY', '')
    while True:
        key = (candidate or getpass.getpass(
            '请粘贴完整 DeepSeek API Key（输入隐藏，回车验证并开始，留空退出）> ')).strip()
        candidate = ''
        if not key:
            raise SystemExit('已取消')
        if (not key.isascii() or not key.isprintable() or ' ' in key
                or '*' in key or '...' in key or key.startswith(('"', "'"))):
            print('输入包含遮挡符、引号、空格或异常字符。请只复制完整密钥。')
            continue
        print('正在验证 DeepSeek 身份，尚未发送题目…', flush=True)
        req = urllib.request.Request('https://api.deepseek.com/models',
                                     headers={'Authorization': 'Bearer ' + key})
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                data = json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                print('401 认证失败。请检查完整密钥，或前往 https://platform.deepseek.com/api_keys 创建新密钥。')
                continue
            raise SystemExit(f'验证请求返回 HTTP {exc.code}，已停止，未发送题目。') from None
        except (OSError, ValueError):
            raise SystemExit('无法连接 DeepSeek 或响应格式异常，请检查网络。未发送题目。') from None
        if not isinstance(data, dict) or not isinstance(data.get('data'), list):
            raise SystemExit('模型列表格式异常，未发送题目。')
        print('认证通过。')
        if not any(isinstance(m, dict) and m.get('id') == MODEL for m in data['data']):
            print('模型列表未列出当前名称，将按原配置尝试，不自动切换模型。')
        return key


if __name__ == '__main__':
    tasks = prepare()
    if sys.argv[1:] == ['--check']:
        check(tasks)
    elif sys.argv[1:] == ['--live']:
        print('FinMetrics / A 组 DeepSeek 10 题试测   ',MODEL)
        print(' '.join(t[0] for t in tasks))
        print('将发送题干、相关字段和工具结果，产生 API 费用。只写 logs/pilot。')
        if not sys.stdin.isatty():
            raise SystemExit('请从本机终端启动')
        key = authenticate()
        os.environ.update(FIN_BASE='https://api.deepseek.com', FIN_MODEL=MODEL, FIN_KEY=key)
        folder = ROOT/'logs'/'pilot'/datetime.now().strftime('%Y%m%d_%H%M%S')
        pilot(tasks, folder)
        print('试测记录已保存到', folder)
    else:
        print('使用 --check 离线检查或 --live 真实试测')
