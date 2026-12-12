"""Interactive position pilot for supported BTW archives. No vendor runtime required."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, font, messagebox, ttk

if __package__:
    from .bartender_document import MM, read_document, save_new
else:
    from bartender_document import MM, read_document, save_new


class BartenderEditor(ttk.Frame):
    def __init__(self, parent, on_import=None):
        super().__init__(parent, padding=15)
        self.parent, self.on_import = parent, on_import
        self.doc = self.original = self.saved = self.source = None
        self.selection = None
        self.undo = []
        self.drag = None
        parent.title('채움랩  |  BarTender 도안 이전 · 시험판')
        parent.minsize(790, 595)
        parent.protocol('WM_DELETE_WINDOW', self.close)
        self.pack(fill='both', expand=True)
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        head = ttk.Frame(self)
        head.grid(row=0, column=0, columnspan=2, sticky='ew', pady=(0,12))
        ttk.Button(head, text='BTW 도안 열기…', command=self.choose).pack(side='left')
        self.caption = tk.StringVar(self, 'BarTender 2016 R1 도안 중 일부 문자·직선·사각형을 지원합니다.')
        ttk.Label(head, textvariable=self.caption, width=1).pack(side='left', fill='x', expand=True, padx=12)
        self.back = ttk.Button(head, text='이동 취소', command=self.revert)
        self.back.pack(side='right')
        self.canvas = tk.Canvas(self, width=388, height=430, bg='#e8eff6', highlightthickness=0)
        self.canvas.grid(row=1, column=0, sticky='nsew', padx=(0,15))
        self.canvas.bind('<Configure>', self.draw)
        self.canvas.bind('<Button-1>', self.pick)
        self.canvas.bind('<ButtonRelease-1>', self.drop)
        side = ttk.Frame(self)
        side.grid(row=1, column=1, sticky='ns')
        ttk.Label(side, text='문자 선택').pack(anchor='w')
        self.objects = ttk.Combobox(side, state='readonly', width=36)
        self.objects.pack(fill='x', pady=(4,8))
        self.objects.bind('<<ComboboxSelected>>', self.select)
        self.value = tk.StringVar(self)
        ttk.Entry(side, state='readonly', textvariable=self.value).pack(fill='x')
        ttk.Label(side, text='원본에서 읽은 값입니다. 내용은 채움랩 도안으로\n저장한 뒤 라벨디자이너에서 수정하세요.',
                  foreground='#455e75').pack(anchor='w', pady=(6,12))
        ttk.Separator(side).pack(fill='x', pady=(0,10))
        ttk.Label(side, text='원본 문자 기준점 (mm)').pack(anchor='w')
        row = ttk.Frame(side)
        row.pack(fill='x', pady=8)
        self.fields = []
        for axis in ('X', 'Y'):
            ttk.Label(row, text=axis).pack(side='left')
            entry = ttk.Entry(row, width=11)
            entry.pack(side='left', padx=(3,12))
            entry.bind('<Return>', self.apply)
            self.fields.append(entry)
        self.apply_button = ttk.Button(side, text='위치 적용', command=self.apply)
        self.apply_button.pack(fill='x')
        self.delta = tk.StringVar(self)
        ttk.Label(side, textvariable=self.delta).pack(anchor='w', pady=(6,12))
        ttk.Separator(side).pack(fill='x', pady=(0,12))
        ttk.Label(side, text='왼쪽은 읽기 편하도록 90° 돌린 배치도입니다.\nX를 늘리면 아래로, Y를 늘리면 왼쪽으로\n움직입니다. 문자를 끌어서 옮길 수도 있습니다.',
                  foreground='#294866').pack(anchor='w')
        self.status = tk.StringVar(self, '원본에 쓰지 않습니다. 외부 데이터와 스크립트는 실행하지 않습니다.')
        ttk.Label(self, textvariable=self.status, wraplength=740).grid(row=2,column=0,columnspan=2,sticky='w',pady=(10,4))
        ttk.Label(self, text='BTW 시험본은 위치만 바꿉니다. 내장 미리보기는 원본 그대로이며 BarTender에서 검증이 필요합니다.',
                  foreground='#87470c', wraplength=740).grid(row=3,column=0,columnspan=2,sticky='w',pady=(0,12))
        foot = ttk.Frame(self)
        foot.grid(row=4, column=0, columnspan=2, sticky='ew')
        self.native = ttk.Button(foot, text='BTW 위치 시험본 저장…', command=lambda:self.save(True))
        self.native.pack(side='left')
        self.export = ttk.Button(foot, text='채움랩 도안 저장…', command=lambda:self.save(False))
        self.export.pack(side='right')
        parent.bind('<Control-KeyPress>', lambda _: 'break')
        parent.bind('<Control-o>', lambda _: self.choose() or 'break')
        parent.bind('<Control-z>', lambda _: self.revert() or 'break')
        parent.bind('<Control-s>', lambda _: self.save(False) or 'break')
        self.refresh()

    def discard(self):
        return self.doc == self.saved or messagebox.askyesno(
            '변경 내용 확인', '저장하지 않은 위치 변경을 버릴까요?', parent=self.parent)

    def close(self):
        if self.discard():
            self.parent.destroy()

    def choose(self):
        path = filedialog.askopenfilename(parent=self.parent, title='BarTender 도안 선택',
                                          filetypes=[('BarTender', '*.btw')])
        if path:
            self.load(Path(path))

    def load(self, path):
        try:
            doc = read_document(path)
        except (ValueError, OSError) as exc:
            messagebox.showerror('도안을 열 수 없습니다', str(exc), parent=self.parent)
            return
        if not self.discard():
            return
        self.doc = self.saved = self.original = doc
        self.source = path
        self.undo.clear()
        self.drag = None
        self.names = [i.name for i in doc.items if i.kind == 'text']
        self.objects.configure(values=[i.name + '    ' + i.value[:20] for i in doc.items if i.kind == 'text'])
        self.selection = self.names[0]
        self.caption.set(f'{path.name}    ·    {doc.width*MM:.2f} × {doc.height*MM:.2f} mm    ·    개체 {len(doc.items)}개')
        self.status.set(f'본문에서 문자 {len(self.names)}개와 도형 {len(doc.items)-len(self.names)}개를 읽었습니다. 글꼴과 문자 영역은 근사치입니다.')
        self.refresh()

    def item(self):
        return next(i for i in self.doc.items if i.name == self.selection)

    def select(self, event):
        if self.doc and self.objects.current() >= 0:
            self.selection = self.names[self.objects.current()]
            self.refresh()

    def refresh(self):
        self.back.configure(state='normal' if self.undo else 'disabled')
        self.native.configure(state='normal' if self.doc != self.original else 'disabled')
        self.objects.configure(state='readonly' if self.doc else 'disabled')
        for w in (self.apply_button, self.export, *self.fields):
            w.configure(state='normal' if self.doc else 'disabled')
        if self.doc:
            it = self.item()
            base = next(i for i in self.original.items if i.name == it.name)
            self.delta.set(f'이동량   X {(it.x-base.x)*MM:+.3f}    Y {(it.y-base.y)*MM:+.3f} mm')
            self.value.set(it.value)
            self.objects.current(self.names.index(it.name))
            for entry, n in zip(self.fields, (it.x,it.y)):
                entry.delete(0, 'end')
                entry.insert(0, f'{n*MM:.3f}')
        self.draw()

    def draw(self, event=None):
        c = self.canvas
        c.delete('all')
        self.fonts = []
        w, h = max(35,c.winfo_width()), max(35,c.winfo_height())
        if not self.doc:
            c.create_text(w/2,h/2,text='BTW 도안을 열면 문자와 표가 표시됩니다.',fill='#42657c')
            return
        self.scale = k = min((w-32)/self.doc.height,(h-32)/self.doc.width)
        a, b = (w-self.doc.height*k)/2, (h-self.doc.width*k)/2
        c.create_rectangle(a,b,w-a,h-b, fill='white',outline='#a1b9cd')
        for it in self.doc.items:
            x,y,dw,dh = it.rect()
            l,t = a+(self.doc.height-y-dh)*k, b+x*k
            r,u = l+dh*k, t+dw*k
            if it.kind == 'line':
                c.create_line(l,t,r,u, width=max(1,it.stroke*k),fill='#344557')
            elif it.kind == 'box':
                c.create_rectangle(l,t,r,u, width=max(1,it.stroke*k),outline='#344557')
            else:
                tag = 'i'+str(self.names.index(it.name))
                active = it.name == self.selection
                c.create_rectangle(l,t,r,u,fill='#c9e9ff' if active else '#f3f7fa',
                                   outline='#136dc4' if active else '',tags=tag)
                size = max(6,min(35,int(dw*k*0.75)))
                f = font.Font(root=c, family='Malgun Gothic', size=-size, weight='bold' if it.bold else 'normal')
                while size > 5 and f.measure(it.value) > dh*k-1:
                    size -= 1
                    f.configure(size=-size)
                self.fonts.append(f)
                c.create_text((l+r)/2,(t+u)/2,text=it.value if f.measure(it.value) <= dh*k else '…',
                              font=f, fill='#113959',tags=tag)

    def pick(self, event):
        self.drag = None
        tags = self.canvas.gettags('current')
        if tags and tags[0].startswith('i') and tags[0][1:].isdigit():
            self.selection = self.names[int(tags[0][1:])]
            self.drag = event.x, event.y
            self.refresh()

    def drop(self, event):
        if self.drag:
            x, y = self.drag
            self.drag = None
            it = self.item()
            self.move((it.x+(event.y-y)/self.scale)*MM, (it.y-(event.x-x)/self.scale)*MM)

    def apply(self, event=None):
        if not self.doc:
            return
        try:
            x, y = [float(f.get()) for f in self.fields]
        except ValueError:
            self.status.set('좌표를 숫자로 입력하세요.')
            return
        self.move(x,y)

    def move(self, x, y):
        try:
            updated = self.doc.move(self.selection, x, y)
        except ValueError as exc:
            self.status.set(str(exc))
            self.refresh()
            return
        if updated != self.doc:
            self.undo.append((self.doc, self.selection))
            self.undo = self.undo[-min(30, 8_000_000//len(self.doc.body)):]
            self.doc = updated
            self.status.set('위치를 적용했습니다. 글자가 표의 선이나 다른 글자와 겹치지 않는지 확인하세요.')
        self.refresh()

    def revert(self):
        if self.undo:
            self.doc, self.selection = self.undo.pop()
            self.status.set('마지막 위치 변경을 취소했습니다.')
            self.refresh()

    def save(self, native):
        if not self.doc or (native and self.doc == self.original):
            return
        it = self.item()
        if [f.get() for f in self.fields] != [f'{it.x*MM:.3f}',f'{it.y*MM:.3f}']:
            self.status.set('먼저 위치 적용을 누르세요.')
            return
        if native and not messagebox.askyesno('위치 시험본 전용',
                'BarTender에서 열리는지 검증되지 않았습니다. 원본의 미리보기·경로·스크립트가 남습니다.\n'
                '신뢰하는 도안만 사용하고 고객 전달과 실제 인쇄에는 쓰지 마세요. 새 시험본을 만들까요?',
                parent=self.parent):
            return
        suffix = '.btw' if native else '.cllabel'
        path = filedialog.asksaveasfilename(parent=self.parent, title='새 파일 저장',
            initialdir=str(self.source.parent), initialfile=self.source.stem+('_위치시험' if native else '_이전')+suffix,
            defaultextension=suffix, filetypes=[('도안', '*'+suffix)], confirmoverwrite=False)
        if not path:
            return
        dest = Path(path)
        try:
            if dest.suffix.lower() != suffix:
                raise ValueError(f'{suffix} 확장자로 저장하세요.')
            save_new(self.doc, dest)
        except FileExistsError:
            messagebox.showwarning('원본 보호', '기존 파일에 덮어쓸 수 없습니다. 새 이름을 지정하세요.', parent=self.parent)
            return
        except (ValueError, OSError) as exc:
            messagebox.showerror('저장 실패', str(exc), parent=self.parent)
            return
        self.saved = self.doc
        self.status.set(('BTW 본문 재확인 완료 · BarTender 검증 필요' if native else '채움랩 도안 저장 완료 · 인쇄 전 값 확인 필요')+'    '+dest.name)
        if not native and self.on_import and messagebox.askyesno('채움랩 도안 저장 완료',
                '새 탭에서 열까요? 인쇄 전 원본 값과 위치를 확인하고 외부 데이터를 다시 연결하세요.',parent=self.parent):
            self.parent.destroy()
            self.on_import(dest)


def run():
    root = tk.Tk()
    BartenderEditor(root)
    root.mainloop()


if __name__ == '__main__':
    run()
