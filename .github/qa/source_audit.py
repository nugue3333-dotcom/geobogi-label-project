"""Exercise all collected tests and retain results even if a GUI test hangs."""
import collections
import json
import os
from pathlib import Path
import subprocess
import sys

root = Path.cwd()
qa = Path(__file__).parent.resolve()
sys.path.insert(0, str(root / 'scripts'))
from verify_release_tests import NATIVE_GUI_MODULES

shard = int(sys.argv[1])
out = Path(os.environ['RUNNER_TEMP']) / 'qa'
out.mkdir(exist_ok=True)
env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONPATH=str(qa))
def pytest_command(*args):
    return [sys.executable, '-m', 'pytest', '-q', *args]
p = subprocess.run(pytest_command('--collect-only'), env=env, capture_output=True, encoding='utf-8')
if p.returncode:
    sys.exit(p.stdout + p.stderr)
nodes = [x.strip() for x in p.stdout.splitlines() if x.startswith('tests/') and '::' in x]
assert nodes and len(set(nodes)) == len(nodes)
files = collections.defaultdict(list)
for n in nodes:
    files[n.split('::')[0]].append(n)
groups = []
for file, tests in files.items():
    size = 1 if file in NATIVE_GUI_MODULES else 40
    groups.extend(tests[i:i+size] for i in range(0, len(tests), size))
report = {}
for group in groups[shard::6]:
    todo = group
    while todo:
        journal = out / 'journal'
        journal.write_text('', encoding='utf-8')
        env['QA_JOURNAL'] = str(journal)
        p = subprocess.run(pytest_command('-p', 'qa_record', '--timeout=35', '--timeout-method=thread', '--tb=short', *todo), env=env, capture_output=True)
        for line in journal.read_text(encoding='utf-8').splitlines():
            node, state, detail = json.loads(line)
            if state == 'start':
                report[node] = ['interrupted', 'Exited before returning a result']
            elif state in ('failed','error','skipped') or report[node][0] == 'interrupted':
                report[node] = [state, detail]
        remaining = [node for node in todo if node not in report]
        if remaining == todo:
            raise RuntimeError(p.stdout[-1800:])
        todo = remaining
summary = collections.Counter(item[0] for item in report.values())
for node, (status, detail) in report.items():
    if status != 'passed':
        print('CASE', json.dumps([node,status,detail],ensure_ascii=False))
for file in files:
    counts = collections.Counter(v[0] for n,v in report.items() if n.split('::')[0] == file)
    if counts:
        print('MODULE', file.split('/')[-1], json.dumps(counts))
print('AUDIT',len(nodes),len(files),json.dumps(summary), flush=True)
(out/'source.json').write_text(json.dumps(report,ensure_ascii=False), encoding='utf-8')
sys.exit(int(any(k not in ('passed','skipped') for k in summary)))
