import sys,os,traceback
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from barcode_label_automation.workflow_probe import run_workflow_probe
out=Path(os.environ['RUNNER_TEMP'])/'qa'/'source'
out.mkdir(parents=True,exist_ok=True)
def trace(frame,event,arg):
    if frame.f_code.co_filename.endswith('workflow_probe.py'):
        if event=='line':
            print('TRACE',frame.f_code.co_name,frame.f_lineno,flush=True)
        elif event=='exception':
            print('EXCEPTION',frame.f_lineno,arg[0].__name__,str(arg[1]),flush=True)
    return trace
sys.settrace(trace)
status=run_workflow_probe(out)
sys.exit(status)
