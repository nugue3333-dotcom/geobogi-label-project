"""Route legacy UI tests through the current visible advanced-editing button.

The original product tree and test assertions are retained. Only the shared
test helper used to open the editor is updated in this disposable runner.
"""
from pathlib import Path
import os,sys,subprocess
root=Path.cwd()
helper=root/'tests/test_barcode_first_ui.py'
original=helper.read_text(encoding='utf-8')
old='''    app.open_element_editor(element)
    settle(app)
    editor = next'''
new='''    app.open_element_editor(element)
    settle(app)
    basic = next(widget for widget in descendants(app)
                 if isinstance(widget, tk.Toplevel) and widget.title() in {"요소 편집", "바코드 속성"})
    advanced = next((widget for widget in descendants(basic)
                     if isinstance(widget, ttk.Button)
                     and str(widget.cget("text")) == "고급 바코드 편집 (GS1 / UDI)"), None)
    if advanced is not None:
        advanced.invoke()
        settle(app)
    editor = next'''
assert original.count(old)==1
helper.write_text(original.replace(old,new),encoding='utf-8')
try:
    script=Path('../.github/qa/source_audit.py')
    text=script.read_text()
    modules=('tests/test_barcode_first_ui.py','tests/test_barcode_editor_r4_ui.py',
             'tests/test_barcode_editor_r5_ui.py','tests/test_ai_udi_workflow_ui.py')
    text=text.replace("files = collections.defaultdict(list)", "nodes = [n for n in nodes if n.split('::')[0] in "+repr(modules)+"]\nfiles = collections.defaultdict(list)")
    text=text.replace('groups[shard::6]','groups[shard::1]')
    runner=script.with_name('adapted_generated.py')
    runner.write_text(text)
    result=subprocess.run([sys.executable,str(runner),'0'])
    sys.exit(result.returncode)
finally:
    helper.write_text(original,encoding='utf-8')
