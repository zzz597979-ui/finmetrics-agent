"""Run a sealed, trusted local course experiment. No requests without --live."""
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path


def read(p):
    return json.loads(p.read_text(encoding='utf8'))


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def require(ok):
    if not ok:
        raise ValueError('题包、程序或数据与封存版本不一致')


def validate(root):
    for f, h in read(root/'seal.json').items():
        require(digest(root/f) == h)
    tasks = read(root/'tasks.json')
    versions = read(root/'versions.json')
    require(len(tasks) == 24 and {t['qid'] for t in tasks} == {g+str(i) for g in 'ABCD' for i in range(1,7)})
    cat = read(root/'frozen/old/dictionary.json')
    for label in ['old', 'new']:
        folder = root/'frozen'/label
        require(read(folder/'dictionary.json') == cat and read(folder/'bank_v4.json') == [])
        for f, h in versions[label].items():
            require(digest(folder/f) == h)
        for f, meta in cat.items():
            data = (folder/'data'/f).read_bytes()
            require(hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest() == meta['sha256'])
    for t in tasks:
        require(set(t['files']) <= cat.keys())
    return tasks, cat, versions


def signature_for(task, cat):
    inputs = dict(**task, tables={n: cat[n] for n in task['files']})
    return hashlib.sha256(json.dumps(inputs, ensure_ascii=False).encode()).hexdigest()


def verify_records(root, tasks, cat):
    records = read(root/'record_hashes.json')
    require(len(records) == 2 * len(tasks))
    for task in tasks:
        for label in ('old', 'new'):
            name = f"records/{task['qid']}-{label}.json"
            require(digest(root/name) == records[name])
            record = read(root/name)
            require(record['input_sha256'] == signature_for(task, cat)
                    and record['qid'] == task['qid'] and record['version'] == label
                    and record['question'] == task['question']
                    and record['model'] == 'deepseek-flash' and len(record['requests']) <= 3)
    print(f'已核对 {len(records)} 份配对首答')


def run(root, live=False):
    tasks, cat, versions = validate(root)
    print('已核对封存题包', len(tasks), '题，', len(cat), '表', flush=True)
    if (root/'record_hashes.json').is_file():
        verify_records(root, tasks, cat)
        return
    if not live:
        return
    import local_credential
    os.environ.update(FIN_BASE='https://api.deepseek.com', FIN_MODEL='deepseek-flash',
                      FIN_KEY=local_credential.read())
    if not os.environ['FIN_KEY']:
        raise ValueError('未配置凭证')
    target = root/'records'
    target.mkdir(exist_ok=True)
    if __name__ != '__main__':
        raise RuntimeError('请使用独立命令行进程运行，避免覆盖当前程序模块')
    modules = {}
    for label in ('old', 'new'):
        folder = root/'frozen'/label
        sys.path.insert(0, str(folder))
        import agent
        require(agent.ROOT == folder)
        modules[label] = {Path(f).stem: sys.modules.pop(Path(f).stem) for f in versions[label]}
        sys.path.pop(0)
    for i, t in enumerate(tasks):
        signature = signature_for(t, cat)
        for label in (['old','new'] if i % 2 == 0 else ['new','old']):
            name = t['qid']+'-'+label
            marker = target/(name+'.start')
            if marker.exists():
                if not (target/(name+'.json')).is_file():
                    raise RuntimeError(f'{name} 已启动但缺少首答，为防重复付费已停止')
                continue
            sys.modules.update(modules[label])
            agent = modules[label]['agent']
            calls = []
            ask = agent.ask

            def counted(messages):
                if len(calls) >= 3:
                    raise RuntimeError('达到单题 3 次请求上限')
                event = dict(ok=False, phase='plan' if messages[0]['content'] == agent.SCHEMA else 'answer')
                calls.append(event)
                reply, tokens = ask(messages)
                event.update(ok=True, tokens=tokens)
                return reply, tokens

            with marker.open('x') as f:
                f.write(datetime.now().astimezone().isoformat())
            agent.ask = counted
            try:
                r = agent.run(t['question'], allowed=t['files'], live=True)
            finally:
                agent.ask = ask
            r.update(qid=t['qid'], version=label, input_sha256=signature, requests=calls)
            with (target/(name+'.json')).open('x',encoding='utf8') as f:
                json.dump(r, f, ensure_ascii=False, default=str, indent=2)
            print(name, r['status'], len(calls), r['tokens'], flush=True)
    validate(root)


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve(), sys.argv[2:] == ['--live'])
