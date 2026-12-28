"""Unit tests for the R6.9 staged application on PYTHONPATH. No printer or credentials."""
import unittest, ast, inspect, tempfile, os
from pathlib import Path
from unittest.mock import patch, MagicMock
from contextlib import ExitStack
from PIL import Image, ImageTk
import tkinter as tk
from tkinter import ttk
import customer_setup as setup
from barcode_label_automation import ocr_dialog, ocr_table, ocr_import, table_retry, ai_review, label_designer_app as host

class LocalTest(unittest.TestCase):
    def setUp(self):
        self.im=Image.new('RGB',(120,120),'white')
        self.label=dict(width_mm=100,height_mm=100)
        self.cell=ocr_table.Cell('r1c1',(8,8,80,30),1,False)
        self.grid=ocr_table.Grid([5,82],[5,32],[self.cell],[],[])
    def test_isolation(self):
        root=setup.ROOT/'app'
        for path in root.rglob('*.py'):
            data=path.read_text(encoding='utf8')
            ast.parse(data)
            self.assertNotRegex(data.lower(),r'gemini|operator_key|ai_relay|ai_outbox|ai 사진|ai 도안|ai 변환|ai 이용|이용권|_credit_mode|generativelanguage')
        self.assertNotIn('allow_cloud',inspect.signature(ocr_import.analyze).parameters)
        self.assertIn('("OCR 도안 인식...", self.open_ocr_tools)',inspect.getsource(host.LabelDesignerApp._build_ui))
        for name in ('ai_gemini','ai_relay','operator_key','ai_outbox','ai_ui','ai_import'):
            self.assertFalse((root/'barcode_label_automation'/(name+'.py')).exists())
    def test_pack(self):
        setup.verify(setup.ROOT,(setup.ROOT/setup.INDEX).read_bytes(),source=True)
        self.assertEqual(setup.INDEX,'R69_files.json')
        for f in ('Setup.exe','ChaeumLAB_Designer.exe'):
            raw=(setup.ROOT/f).read_bytes()
            self.assertEqual(raw[:2],b'MZ')
            self.assertIn('R6.9 LocalOCR'.encode('utf-16le'),raw)
            self.assertIn('customer_setup.py'.encode('utf-16le'),raw)
    def propose(self,a,b):
        with patch.object(ocr_table,'read_cell',return_value=a),patch.object(table_retry,'retry',return_value=b):
            return ocr_table.transcribe(self.grid,self.im,self.label,setup.ROOT)[0][-1]
    def test_missing(self):
        with self.assertRaisesRegex(ValueError,'r1c1'):
            self.propose('','')
    def test_clean(self):
        for x in ['{{DB}}','\0','X'*1025]:
            self.assertFalse(ocr_table.clean(x))
        self.assertEqual(ocr_table.clean('0123\nAB'), '0123\nAB')
    def test_ambiguity(self):
        s='O1ABCD23'
        e=self.propose(s,s)
        self.assertTrue(e['ai_low_confidence'])
        self.assertEqual(e['text'],s)
        self.assertFalse('_retry' in e)
        self.assertFalse(ai_review.ambiguous_id('111012'))
    def test_review_gate(self):
        e=self.propose('0034','0084')
        self.assertEqual(e['text'],'0034')
        e.update(ai_import=True)
        with self.assertRaises(ValueError):
            ai_review.check_confirmation(e,'0034',individual=False)
        with self.assertRaises(ValueError):
            ai_review.validate_value(e)
        ai_review.check_confirmation(e,'0034',individual=True)
        e.update(review_confirmed=True,ai_value_stamp=ai_review.value_stamp(e))
        ai_review.validate_value(e)
        e['text']='0084'
        with self.assertRaises(ValueError):
            ai_review.validate_value(e)
    def dialog(self,items,actions):
        buttons={}
        def btn(*args,**kw):
            b=MagicMock()
            b.configure.side_effect=lambda **v:kw.update(v)
            buttons[kw['text']]=kw
            return b
        def wait(win):
            for name,enabled in actions:
                opt=buttons[name]
                self.assertEqual(opt.get('state')!='disabled',enabled)
                if enabled:opt['command']()
        app=MagicMock()
        app.wait_window.side_effect=wait
        with ExitStack() as st:
            for mod,keys in [(tk,['Toplevel','Text','Canvas','StringVar']), (ttk,['Frame','Label','Separator']),(ImageTk,['PhotoImage']),(ocr_dialog,['classic_dialog_window'])]:
                for attr in keys:st.enter_context(patch.object(mod,attr))
            tk.Toplevel.return_value.winfo_screenwidth.return_value=1440
            tk.Toplevel.return_value.winfo_screenheight.return_value=900
            st.enter_context(patch.object(ttk,'Button',side_effect=btn))
            if items is None:
                return ocr_dialog._prepare(app,self.im,self.label)
            return table_retry.review(app,self.im,items)
    def test_preview(self):
        self.assertEqual(self.dialog(None,[('원본 사용',True),('인식 시작',True)]).size,self.im.size)
    def test_b_required(self):
        e=self.propose('','00345')
        self.assertTrue(self.dialog([e],[('A 유지',False),('남은 칸은 A 유지하고 미리보기',False),('B 사용',True)]))
        self.assertEqual(e['text'],'00345')
        self.assertFalse(e['review_confirmed'])
    def test_confirm_b(self):
        e=self.propose('0Z','02')
        self.assertTrue(self.dialog([e],[('B 사용',True)]))
        self.assertEqual(e['text'],'02')
        self.assertFalse(e['review_confirmed'])
    def test_cancel(self):
        e=self.propose('0Z','02')
        b=self.propose('X','Y')
        self.assertFalse(self.dialog([e,b],[('B 사용',True),('인식 취소',True)]))
        self.assertEqual(e['text'],'0Z')
    def test_install(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'install'
            self.assertTrue(setup.install(setup.ROOT,target))
            self.assertFalse(setup.install(setup.ROOT,target))
            setup.verify(target,(target/setup.INDEX).read_bytes())
if __name__=='__main__':unittest.main(verbosity=2)
