"""Exercise the original workflow after navigating through the current basic editor."""
import sys
from pathlib import Path
from tkinter import Toplevel,ttk
sys.path.insert(0,str(Path.cwd()))
from barcode_label_automation.label_designer_app import LabelDesignerApp, _is_code_element
from barcode_label_automation.workflow_probe import run_workflow_probe
import os
original=LabelDesignerApp.open_element_editor
def all_widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from all_widgets(child)
def open_current_editor(self, element=None, **kwargs):
    result=original(self,element,**kwargs)
    if not kwargs.get('advanced') and _is_code_element(element or self.selected_element()):
        editor=next(x for x in self.winfo_children() if isinstance(x,Toplevel) and x.title()=='바코드 속성')
        button=next(w for w in all_widgets(editor) if isinstance(w,ttk.Button) and '고급 바코드 편집' in str(w.cget('text')))
        button.invoke()
    return result
LabelDesignerApp.open_element_editor=open_current_editor
folder=Path(os.environ['RUNNER_TEMP'])/'qa-advanced'
status=run_workflow_probe(folder)
print('ADVANCED', (folder/'workflow-result.json').read_text(encoding='utf-8')[-3500:])
sys.exit(status)
