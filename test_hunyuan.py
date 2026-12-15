import tempfile
import tkinter as tk
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import hunyuan as hy
import reader
from transcript import export, save, read
from translation import cache_id


class HunyuanTests(unittest.TestCase):
    def test_context_keys(self):
        c=hy.context_for('PCB production','A'*250)
        self.assertEqual(len(c[1]),110)
        self.assertIn('印刷电路板',hy.prompt('The board','en-zh',c))
        self.assertNotIn('印刷电路板',hy.prompt('The board','en-zh',hy.context_for('A board meeting')))
        self.assertNotEqual(hy.key('board','en-zh',c),hy.key('board','en-zh',hy.context_for('meeting')))
        self.assertNotEqual(hy.key('board','en-zh',c),cache_id('board','en-zh'))

    def test_no_partial_answer(self):
        engine=hy.LocalModel()
        with patch.object(engine,'start'),patch.object(engine,'request',
            return_value={'choices':[{'message':{'content':'半句'},'finish_reason':'length'}]}):
            with self.assertRaises(ValueError):
                engine.translate('Try again','en-zh',hy.context_for(''))
            with self.assertRaises(InterruptedError):
                engine.translate('Try again','en-zh',hy.context_for(''),lambda:True)

    def test_long_selection(self):
        engine=hy.LocalModel()
        with patch.object(engine,'run',side_effect=lambda t,*args:t) as run:
            sentence='China. '*305
            self.assertEqual(engine.translate(sentence,'en-zh',hy.context_for('')),sentence)
            self.assertGreater(run.call_count,3)

    @unittest.skipUnless(hy.ready(),'Hunyuan not installed')
    def test_hunyuan_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            export(path,'PCB 电路板','',[(0,4,'This is a printed circuit board, or PCB.'),
                                          (15,19,'我喜欢读书。')],'demo')
            quick=path/'translation.json'
            save(quick,{cache_id('This is a printed circuit board, or PCB.','en-zh'):'旧译文'})
            before=quick.read_bytes()
            root=tk.Tk()
            root.withdraw()
            errors=[]
            root.report_callback_exception=lambda *args:errors.append(args)
            win=reader.Reader(root,path,path)
            try:
                self.assertEqual(win.values()[0],'旧译文')
                win.engine.current(1)
                win.switch()
                self.assertFalse(any(win.values()))
                with patch.object(hy,'HOME',path),patch.object(reader.messagebox,'showerror',
                                                            side_effect=lambda *a,**kw:errors.append(a)):
                    win.all_or_stop()
                    limit=time.monotonic()+60
                    while win.batch and not errors and time.monotonic()<limit:
                        root.update()
                        time.sleep(.02)
                self.assertFalse(errors)
                self.assertFalse(win.batch)
                self.assertIn('电路板',win.values()[0])
                self.assertIn('read',win.values()[1].lower())
                self.assertEqual(quick.read_bytes(),before)
                bilingual=win.values()
                win.engine.current(0)
                win.switch()
                self.assertEqual(win.values()[0],'旧译文')
                win.engine.current(1)
                win.switch()
                self.assertEqual(win.values(),bilingual)
                self.assertEqual(len(read(path/'hunyuan.json')),2)
            finally:
                win.close()
                root.destroy()
                hy.model.close()

