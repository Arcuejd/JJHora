import sys
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch, Mock
import transcript as tx
import tasks
import worker
import bili


SRT = """1
00:00:01,040 --> 00:00:02,500
你好，世界。

2
02:55:00,100 --> 02:55:03,500
Welcome back!
"""

class VideoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)

    def test_links(self):
        url = 'https://www.bilibili.com/video/BV1xx411c7mD?p=2'
        self.assertEqual(tx.source_url(url+'&share_source=test'),url)
        self.assertEqual(tx.source_url('BV1xx411c7mD'),url[:-1]+'1')
        self.assertEqual(tx.source_url('分享视频 https://b23.tv/a123?x=2'),'https://b23.tv/a123')
        for item in ('https://bilibili.com.evil.tld/video/BV1xx411c7mD','https://invalid.tld',
                     'javascript:alert(1)',url[:-1]+'0'):
            with self.assertRaises(ValueError):
                tx.source_url(item)

    def test_srt(self):
        rows = tx.parse(SRT.replace('\n','\r\n'))
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[1][0],10500.1)
        self.assertEqual(tx.stamp(3599.9999,True),'01:00:00,000')

    def test_vtt(self):
        self.assertEqual(tx.parse("WEBVTT\n\n00:01.000 --> 00:02.000 align:start\n<c>测试</c> &amp; test"),
                         [(1,2,'测试 & test')])
        with self.assertRaises(ValueError):
            tx.parse('WEBVTT\n')

    def test_bcc(self):
        raw = '{"body":[{"from":1.1,"to":2.2,"content":"讲座"}]}'
        self.assertEqual(tx.parse(raw,'.bcc'),[(1.1,2.2,'讲座')])
        self.assertLess(bili.preference('zh-CN','auto'),bili.preference('ai-zh','auto'))
        self.assertGreaterEqual(bili.preference('zh','en'),100)

    def test_export_roundtrip(self):
        url = 'https://www.bilibili.com/video/BV1xx411c7mD?p=4'
        rows = tx.parse(SRT)
        tx.export(self.temp,'中文标题',url,rows,'本地')
        self.assertIn('?p=4&t=10500',(self.temp/'transcript.md').read_text(encoding='utf-8'))
        self.assertEqual(rows,tx.load_sub(self.temp/'transcript.srt'))
        self.assertEqual(rows,tx.load_sub(self.temp/'transcript.json'))

    def test_long_subtitle(self):
        data = [[i*3,i*3+2,'连续课程第%d句'%i] for i in range(3600)]
        tx.export(self.temp,'三小时','',data,'测试')
        self.assertEqual(len(tx.load_sub(self.temp/'transcript.srt')),3600)
        self.assertEqual(tx.read(self.temp/'transcript.json')['segments'][-1]['start'],10797)

    def test_bili_subtitle(self):
        with patch.dict(sys.modules,{'yt_dlp':None}),patch.object(bili,'public_sub',
                 return_value=('视频',tx.parse(SRT),'zh-CN')) as fetch:
            result = bili.online({'source':'https://www.bilibili.com/video/BV1xx411c7mD?p=2',
                        'force':False,'language':'auto'},self.temp,Mock())
            self.assertEqual(len(result[2]),2)
            self.assertEqual(fetch.call_count,1)

    def test_silence_cut(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest('numpy is an optional transcription component')
        raw = np.full(300*16000,12000,dtype='<i2')
        raw[291*16000:292*16000] = 0
        result = Mock(stdout=raw.tobytes(),returncode=0,stderr=b'')
        with patch.object(worker.subprocess,'run',return_value=result) as run:
            wave = worker.decode('ffmpeg','lecture.mp4',144000)
            self.assertIn('9.000000',run.call_args.args[0])
            self.assertTrue(291<len(wave)/16000<292)
            self.assertAlmostEqual(wave[0],12000/32768)

    def test_gpu_recovery(self):
        with patch.object(tasks,'DATA',self.temp/'db'):
            pool = tasks.Tasks()
            self.addCleanup(pool.db.close)
            key = pool.add('BV1xx411c7mD','auto','small',False,False)
            with patch.object(pool,'spawn') as spawn:
                pool.start(key)
                pool.events.put({'device':'GPU'})
                pool.events.put({'exit':1})
                pool.tick()
                self.assertEqual(spawn.call_count,2)
                self.assertIn('--cpu',spawn.call_args.args[0])
                pool.events.put({'exit':1})
                pool.tick()
                self.assertEqual(spawn.call_count,2)
                self.assertEqual(pool.row(key)['state'],'失败')

    def test_resume(self):
        model = Mock()
        model.transcribe.return_value = ([Mock(start=.2,end=2,text='测试')],None)
        job = {'model':'small','language':'zh','cpu':True}
        with patch.object(worker,'ffmpeg'),patch.object(worker,'media_length',return_value=300), \
             patch.object(worker,'get_model',return_value=(model,'CPU',[])),patch.object(worker,'decode') as decode:
            decode.side_effect = [range(290*16000),InterruptedError()]
            with self.assertRaises(InterruptedError):
                worker.recognize(job,'fake',self.temp,False,Mock())
            decode.side_effect = [range(10*16000)]
            rows = worker.recognize(job,'fake',self.temp,False,Mock())
            self.assertEqual(decode.call_args.args[-1],290*16000)
            self.assertAlmostEqual(rows[-1][0],290.2)
            self.assertEqual(len(rows),2)
            self.assertEqual(model.transcribe.call_count,2)

    def test_multiblock_resume(self):
        model = Mock()
        model.transcribe.return_value = ([Mock(start=.5,end=2,text='音频')],None)
        job = {'model':'small','language':'zh','cpu':True}
        with patch.object(worker,'ffmpeg'),patch.object(worker,'media_length',return_value=590), patch.object(worker,'get_model',return_value=(model,'CPU',[])),patch.object(worker,'decode') as decode:
            decode.side_effect = [range(290*16000),range(290*16000),InterruptedError()]
            with self.assertRaises(InterruptedError):
                worker.recognize(job,'fake',self.temp,False,Mock())
            self.assertEqual(len(list(self.temp.glob('block*.json'))),2)
            decode.side_effect = [range(10*16000)]
            rows = worker.recognize(job,'fake',self.temp,False,Mock())
            self.assertEqual(decode.call_args.args[-1],580*16000)
            self.assertEqual([r[0] for r in rows],[.5,290.5,580.5])

    def test_restore_missing_spec(self):
        with patch.object(tasks,'DATA',self.temp/'db'):
            pool = tasks.Tasks()
            self.addCleanup(pool.db.close)
            key = pool.add('BV1xx411c7mD','zh','small',True,False)
            path = tasks.DATA/key/'job.json'
            original = tx.read(path)
            path.unlink()
            self.assertEqual(pool.spec(key),original)
            self.assertEqual(tx.read(path),original)

    def test_repair_retry(self):
        with patch.object(tasks,'DATA',self.temp/'db'):
            pool = tasks.Tasks()
            self.addCleanup(pool.db.close)
            key = pool.add('BV1xx411c7mD','zh','small',True,False)
            pool.update(key,state='失败')
            with patch.object(pool,'spawn') as spawn:
                pool.install(repair_key=key)
                pool.events.put({'exit':0})
                pool.tick()
                self.assertEqual(pool.active,key)
                self.assertEqual(spawn.call_count,2)

    def test_dll_detection(self):
        with patch.dict(worker.os.environ,{'PATH':str(self.temp),'PATHEXT':'.EXE;.COM'}):
            self.assertFalse(worker.cuda_available())
            for name in ('cublas64_12.dll','cudnn64_9.dll'):
                (self.temp/name).touch()
            self.assertTrue(worker.cuda_available())

    def test_subprocess_queue(self):
        path = self.temp / '带 空格的字幕.srt'
        path.write_text(SRT,encoding='utf-8')
        with patch.object(tasks,'DATA',self.temp/'data'):
            pool = tasks.Tasks()
            bad = self.temp/'bad.srt'
            bad.write_text('invalid',encoding='utf-8')
            fail = pool.add(str(bad),'auto','small',False,False)
            key = pool.add(str(path),'auto','small',False,False)
            pool.pause(key)
            pool.db.close()
            pool = tasks.Tasks()
            self.addCleanup(pool.db.close)
            self.assertEqual(pool.row(key)['state'],'已暂停')
            for ident in [fail,key]:
                pool.update(ident,state='等待中')
            for _ in range(240):
                pool.tick()
                if pool.row(key)['state']=='已完成':
                    break
                time.sleep(.05)
            self.assertEqual(pool.row(fail)['state'],'失败')
            row = pool.row(key)
            self.assertEqual(row['state'],'已完成',row['detail'])
            folder = Path(row['output'])
            self.assertEqual(folder.parent,tx.ROOT/'output')
            self.assertTrue(folder.name.startswith(key+'_'))
            try:
                self.assertEqual(len(tx.load_sub(folder/'transcript.srt')),2)
                self.assertEqual(len(list(folder.iterdir())),4)
            finally:
                for name in ('srt','md','txt','json'):
                    (folder/('transcript.'+name)).unlink(missing_ok=True)
                folder.rmdir()


class DeleteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.multiple(tasks, DATA=self.root/'data', OUTPUT=self.root/'output')
        env.start()
        self.addCleanup(env.stop)
        self.pool = tasks.Tasks()
        self.addCleanup(self.pool.db.close)
        self.source = self.root/'source.srt'
        self.source.write_text(SRT, encoding='utf8')

    def job(self):
        key = self.pool.add(str(self.source),'zh','small',False,False)
        work = tasks.DATA/key
        (work/'block-000000.json').write_text('{}')
        out = tasks.OUTPUT/(key+'_source')
        tx.export(out,'source','',tx.parse(SRT),'local')
        self.pool.update(key,state='已完成',output=str(out))
        return key,work,out

    def remove(self, keys, mode):
        self.pool.delete(keys,mode,self.pool.deletion_plan(keys,mode))

    def test_record_only(self):
        key,work,out = self.job()
        self.remove([key],'record')
        self.assertIsNone(self.pool.row(key))
        self.assertEqual(self.pool.db.execute('SELECT count(*) FROM job_specs').fetchone()[0],0)
        self.assertTrue((work/'job.json').exists())
        self.assertTrue((out/'transcript.md').exists())

    def test_cache_only(self):
        key,work,out = self.job()
        (work/'audio.m4a.part').write_bytes(b'partial')
        self.remove([key],'cache')
        self.assertFalse(work.exists())
        self.assertEqual(len(list(out.iterdir())),4)
        self.assertTrue(self.source.exists())

    def test_batch_protect_inputs_and_notes(self):
        a,wa,oa = self.job()
        b,wb,ob = self.job()
        notes = oa/'notes.txt'
        notes.write_text('personal notes')
        other = self.pool.add(str(oa/'transcript.srt'),'zh','small',False,False)
        self.remove([a,b],'all')
        self.assertTrue(notes.exists())
        self.assertTrue((oa/'transcript.srt').exists())
        self.assertFalse((oa/'transcript.txt').exists())
        self.assertFalse(any(x.exists() for x in (wa,wb,ob)))
        self.assertEqual([row['id'] for row in self.pool.rows()],[other])
        self.assertTrue(self.source.exists())

    def test_protect_active_and_repair(self):
        a,wa,oa = self.job()
        b,wb,ob = self.job()
        for field in ('active','repair_key'):
            setattr(self.pool,field,b)
            with self.assertRaises(ValueError):
                self.remove([a,b],'all')
            setattr(self.pool,field,None)
        self.assertTrue(all(x.exists() for x in (wa,oa,wb,ob)))

    def test_changed_selection_or_file(self):
        key,work,out = self.job()
        plan = self.pool.deletion_plan([key],'all')
        (out/'transcript.txt').write_text('changed')
        with self.assertRaises(ValueError):
            self.pool.delete([key],'all',plan)
        self.pool.update(key,output=str(self.root))
        with self.assertRaises(ValueError):
            self.remove([key],'all')
        self.assertTrue((work/'job.json').exists())
        self.assertTrue((out/'transcript.txt').exists())


if __name__=='__main__':
    unittest.main()

