import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch
from pathlib import Path

import lexicon
import reader
import translation as tr
from transcript import export, read

ROWS = [(1.,4.,'I love reading books.'),(22.,26.,'我正在学习英语。'),(52.,56.,'The ocean is blue.')]
WEB = 'https://www.bilibili.com/video/BV1xx411c7mD?p=2'


class TranslationTests(unittest.TestCase):
    def test_directions(self):
        self.assertEqual(tr.direction('This is my first test.'),'en-zh')
        self.assertEqual(tr.direction('这里用 LSTM 做预测。'),'zh-en')
        self.assertEqual(tr.direction('NLP','zh-en'),'zh-en')
        self.assertNotEqual(tr.cache_id('A','en-zh'),tr.cache_id('A','zh-en'))

    def test_split(self):
        text = 'In the morning I went to the library. ' * 70
        self.assertEqual(' '.join(tr.chunks(text,'en-zh')),text.strip())
        self.assertEqual(''.join(tr.chunks('学习'*720,'zh-en')),'学习'*720)
        self.assertTrue(all(len(s)<=90 for s in tr.chunks('学习'*720,'zh-en')))

    def test_bilingual(self):
        lines=[(a,t) for a,b,t in ROWS]
        outputs=['我喜欢看书。','','海是蓝色的。']
        md=reader.export_text('Test',WEB,lines,outputs)
        self.assertIn('?p=2&t=52',md)
        self.assertIn(ROWS[0][2],md)
        self.assertNotIn(ROWS[1][2],md)
        self.assertEqual(reader.export_text('Test',WEB,lines,outputs,False),'我喜欢看书。\n\n海是蓝色的。\n')

    @unittest.skipUnless(all((tr.BASE/(x+'.sqlite')).is_file() for x in tr.NAMES),'Dictionaries not installed')
    def test_words(self):
        self.assertIn('冥想',lexicon.lookup('Meditation','en-zh'))
        self.assertIn('deep learning',lexicon.lookup('深度学习','zh-en'))
        self.assertFalse(lexicon.short_term('How do we learn a language?','en-zh'))

    @unittest.skipUnless(all((tr.BASE/d/f).is_file() for d in tr.NAMES for _,f,_,_ in tr.package(d)) and (tr.BASE/'en-zh.sqlite').is_file(),
                         'Translation models not installed')
    def test_reader(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)
            export(path,'Demo',WEB,ROWS,'Test')
            before=(path/'transcript.json').read_bytes()
            root=tk.Tk()
            root.withdraw()
            errors=[]
            root.report_callback_exception=lambda *args:errors.append(args)
            win=reader.Reader(root,path,path)
            win.engine.current(0)
            win.switch()
            def wait(ready):
                until=time.time()+25
                while time.time()<until:
                    root.update()
                    if ready() or errors:
                        break
                    time.sleep(.03)
                self.assertFalse(errors,errors)
                self.assertTrue(ready())
            try:
                root.update()
                win.one(0)
                wait(lambda:not win.batch)
                self.assertIn('书',win.values()[0])
                self.assertEqual(sum(map(bool,win.values())),1)
                win.all_or_stop()
                win.all_or_stop()
                self.assertIsNone(win.batch)
                self.assertEqual(sum(map(bool,win.values())),1)
                win.all_or_stop()
                wait(lambda:not win.batch)
                self.assertIn('English',win.values()[1])
                self.assertIn('蓝',win.values()[2])
                self.assertEqual(len(read(win.cache_file)),3)
                for index in [1,2,3,0]:
                    win.view.current(index)
                    win.render()
                    root.update()
                win.area.tag_add('sel','2.7','2.14')
                win.selected()
                wait(lambda:win.copy['state']=='normal')
                self.assertEqual(win.query,'reading')
                self.assertTrue(win.meaning.get('1.0','end').strip())
                self.assertIn('复制译文',win.area.get('1.0','end'))
                for both,file in [(True,'both.md'),(False,'only.txt')]:
                    with patch.object(reader.filedialog,'asksaveasfilename',return_value=str(path/file)):
                        win.save_as(both)
                    self.assertIn('English',(path/file).read_text(encoding='utf8'))
                self.assertEqual(before,(path/'transcript.json').read_bytes())
                win.close()
                win=reader.Reader(root,path,path)
                self.assertEqual(sum(map(bool,win.values())),3)
                self.assertEqual(win.full['text'],'全文已译')
            finally:
                win.close()
                root.destroy()


if __name__=='__main__':
    unittest.main()

