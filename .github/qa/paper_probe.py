import sys,shutil,tempfile
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from tkinter import ttk,Toplevel
from barcode_label_automation import label_designer_app as d
def children(w):
    for child in w.winfo_children():
        yield child
        yield from children(child)
def select(w, cls, text):
    return next(v for v in children(w) if isinstance(v,cls) and str(v.cget('text'))==text)
reports=[]
def error(*args, **kwargs):
    reports.append([str(x) for x in args])
d.messagebox.showerror=error
with tempfile.TemporaryDirectory() as temp:
    base=Path(temp)
    shutil.copyfile('config.example.ini',base/'config.ini')
    app=d.LabelDesignerApp(base,register_file_association=False)
    app._recovery_prompt_pending=False
    try:
        app.show_app_info()
        info=next(x for x in app.winfo_children() if isinstance(x,Toplevel))
        print('ABOUT', [str(x.cget('text')) for x in children(info) if isinstance(x,ttk.Label)])
        info.destroy()
        outcomes=[]
        for medium,button in [('연속','취소'),('연속','확인'),('검정 마크','확인')]:
            app.open_paper_settings()
            dialog=next(x for x in app.winfo_children() if isinstance(x,Toplevel) and x.title()=='라벨 기본 설정')
            notebook=next(x for x in children(dialog) if isinstance(x,ttk.Notebook))
            notebook.select(1)
            select(dialog,ttk.Radiobutton,medium).invoke()
            selected=[x.cget('text') for x in children(dialog) if isinstance(x,ttk.Radiobutton) and x.instate(('selected',)) and x.cget('text') in ('연속','검정 마크','간격')]
            select(dialog,ttk.Button,button).invoke()
            print('MEDIA',selected,button,'closed',not dialog.winfo_exists(),'persisted',d.load_config(base/'config.ini').label.media_type,'errors',reports)
            outcomes.append(d.load_config(base/'config.ini').label.media_type)
            if dialog.winfo_exists(): dialog.destroy()
        app.add_element('text')
        one=app.elements[-1]['id']
        app.new_label()
        next(x for x in app.winfo_children() if isinstance(x,Toplevel) and x.title()=='라벨 기본 설정').destroy()
        app.add_element('multiline_text')
        two=app.elements[-1]['id']
        app._switch_document_tab(0)
        check1=any(e['id']==one for e in app.elements) and not any(e['id']==two for e in app.elements)
        app._switch_document_tab(1)
        print('TABS',len(app._document_tabs),check1,any(e['id']==two for e in app.elements) and not any(e['id']==one for e in app.elements))
        assert outcomes == ['gap','continuous','black_mark'], outcomes
    finally: app.destroy()
