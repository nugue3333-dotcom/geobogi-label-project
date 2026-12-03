import json
import os
def record(*parts):
    with open(os.environ['QA_JOURNAL'], 'a', encoding='utf-8') as stream:
        stream.write(json.dumps(parts) + '\n')

def pytest_runtest_logstart(nodeid, location):
    record(nodeid, 'start', '')

def pytest_runtest_logreport(report):
    if report.failed or report.skipped or report.when == 'call':
        status = 'error' if report.failed and report.when != 'call' else report.outcome
        detail = str(report.longrepr or '')[-1100:]
        record(report.nodeid, status, detail)
