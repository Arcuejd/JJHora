import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError

import douyin
import transcript as tx
import video_sites as sites
import worker
import tasks

YT = tx.YOUTUBE + 'jNQXAC9IVRw'
DY = tx.DOUYIN + '7640760683855891762'
SHORT = tx.DY_SHORT + 'abc_1-x/'
SRT = '1\n00:00:03,100 --> 00:00:05,200\nHello!\n'


class VideoSites(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.job = dict(source=YT, force=False, language='auto', id='job')
        self.api = MagicMock()
        self.dl = self.api.YoutubeDL.return_value.__enter__.return_value
        mock = patch.dict(sys.modules, {'yt_dlp': self.api})
        mock.start()
        self.addCleanup(mock.stop)

    def test_youtube_urls(self):
        for raw in ('https://youtu.be/jNQXAC9IVRw?si=x', YT+'&list=123&t=60',
                    'http://m.youtube.com/shorts/jNQXAC9IVRw/',
                    'https://youtube.com/embed/jNQXAC9IVRw',
                    'https://www.youtube.com/live/jNQXAC9IVRw?feature=share'):
            self.assertEqual(tx.source_url(raw), YT)
        self.assertEqual(tx.jump(YT, 62.9), YT+'&t=62')

    def test_douyin_urls(self):
        for raw in (DY, 'https://www.iesdouyin.com/share/video/7640760683855891762/?region=CN',
                    'https://www.douyin.com/discover?modal_id=7640760683855891762'):
            self.assertEqual(tx.source_url(raw), DY)
        self.assertEqual(tx.source_url('复制打开抖音 '+SHORT+' 观看视频'), SHORT)
        self.assertEqual(tx.jump(DY, 25), DY)

    def test_reject_unrelated_and_playlist(self):
        for raw in ('https://youtube.com/playlist?list=123', YT+'0',
                    'https://youtube.com.example/watch?v=jNQXAC9IVRw',
                    'https://www.douyin.com/user/1', 'https://v.douyin.com@bad.test/abc/',
                    'https://user@youtu.be/jNQXAC9IVRw', 'https://douyin.com/video/123abc'):
            with self.subTest(url=raw), self.assertRaises(ValueError):
                tx.source_url(raw)

    def test_short_redirect(self):
        with patch.object(sites.net, 'build_opener') as build:
            opener = build.return_value
            for target in (DY, YT, 'http://localhost/video/7640760683855891762'):
                opener.open.side_effect = HTTPError(SHORT,302,'Found',{'Location':target},io.BytesIO())
                if target == DY:
                    self.assertEqual(sites.resolve_douyin(SHORT), DY)
                else:
                    with self.assertRaises(ValueError):
                        sites.resolve_douyin(SHORT)
            self.assertEqual(opener.open.call_count, 3)

    def test_public_douyin_track(self):
        item = dict(aweme_id=DY.split('/')[-1], desc='标题', video=dict(
            bit_rate_audio=[dict(audio_meta=dict(url_list=['https://v.douyinvod.com/audio']))],
            play_addr=dict(url_list=['https://v.douyinvod.com/video','https://bad.test/v'])))
        info = douyin.media_info(item, DY)
        self.assertEqual([f['ext'] for f in info['formats']], ['m4a','mp4'])
        self.assertEqual(info['formats'][0]['vcodec'], 'none')
        with self.assertRaises(ValueError):
            douyin.media_info(item, DY[:-1]+'3')
        item['video'].pop('bit_rate_audio')
        self.assertEqual(douyin.media_info(item,DY)['formats'][0]['ext'],'mp4')

    def test_youtube_captions_export(self):
        self.dl.extract_info.return_value = dict(title='English', language='en',
            subtitles={'zh':[{'data':SRT.replace('Hello!', '你好'), 'ext':'srt'}],
                       'en':[{'ext':'vtt','url':'https://www.youtube.com/api/timedtext'}]})
        self.dl.urlopen.return_value.__enter__.return_value.read.return_value = SRT.encode()
        tx.save(self.work/'job.json', self.job)
        with patch.object(worker,'ROOT',self.work), patch.object(worker,'emit'), \
             patch.object(worker,'recognize') as speech:
            worker.run(self.work)
            speech.assert_not_called()
        self.dl.process_ie_result.assert_not_called()
        folder = self.work/'output'/'job_English'
        self.assertIn(YT+'&t=3', (folder/'transcript.md').read_text(encoding='utf8'))
        self.assertEqual(tx.load_sub(folder/'transcript.json'), [(3.1,5.2,'Hello!')])
        self.assertEqual(len(list(folder.iterdir())),4)

    def test_auto_captions(self):
        data = json.dumps({'events':[{'id':1},
            {'tStartMs':500,'dDurationMs':1200,'segs':[{'utf8':'Hi'},{'utf8':' there'}]},
            {'tStartMs':1000,'segs':[{'utf8':'\n'}]}]})
        meta = {'automatic_captions':{'en-orig':[dict(ext='json3',data=data)],
                'zh':[dict(ext='json3',url='https://www.youtube.com/x?tlang=zh',data=data)]}}
        rows, origin = sites.youtube_captions(self.dl,meta,'auto')
        self.assertEqual(rows,[(.5,1.7,'Hi there')])
        self.assertIn('自动字幕',origin)
        self.assertFalse(sites.youtube_captions(self.dl,meta,'zh')[0])

    def test_fallback_and_resume(self):
        self.dl.extract_info.return_value = dict(title='example',subtitles={
            'en':[dict(ext='srt',data='corrupt')]})
        dest = self.work/'audio.webm'
        self.dl.prepare_filename.return_value = str(dest)
        dest.write_bytes(b'fixture')
        result = sites.online(self.job,self.work,Mock())
        self.assertEqual(result[-1],dest)
        self.dl.process_ie_result.assert_called_once()
        self.assertTrue(self.api.YoutubeDL.call_args.args[0]['noplaylist'])
        self.assertEqual(sites.online(self.job,self.work,Mock()),result)
        self.dl.extract_info.assert_called_once()

    def test_forced_asr_cleanup(self):
        self.job.update(force=True, model='small')
        tx.save(self.work/'job.json', self.job)
        self.dl.extract_info.return_value = dict(title='video',subtitles={
            'en':[dict(ext='srt',data=SRT)]})
        dest = self.work/'audio.mp4'
        self.dl.prepare_filename.return_value = str(dest)
        dest.write_bytes(b'fixture')
        with patch.object(worker,'ROOT',self.work), patch.object(worker,'emit'), \
             patch.object(worker,'recognize',return_value=[(0,1,'audio')]) as speech:
            worker.run(self.work)
            speech.assert_called_once()
        self.assertFalse(dest.exists())

    def test_reject_live(self):
        self.dl.extract_info.return_value = dict(title='live',is_live=True)
        with self.assertRaisesRegex(ValueError,'直播'):
            sites.online(self.job,self.work,Mock())
        self.dl.process_ie_result.assert_not_called()

    def test_task_title(self):
        with patch.object(tasks,'DATA',self.work):
            pool = tasks.Tasks()
            self.addCleanup(pool.db.close)
            for url,site in ((YT,'YouTube'),(DY,'抖音'),(SHORT,'抖音')):
                key = pool.add(url,'auto','small',False,False)
                self.assertTrue(pool.row(key)['title'].startswith(site))
                self.assertEqual(pool.spec(key)['source'],url)


class DownloaderIntegration(unittest.TestCase):
    def test_audio_selection_and_download(self):
        # Keep the actual yt-dlp selector, filename logic and HTTP downloader.
        try:
            from yt_dlp import YoutubeDL
            from yt_dlp.networking import Response
            from yt_dlp.extractor.youtube import YoutubeIE
        except ImportError:
            self.skipTest('yt-dlp is optional')
        sample = b'fake-media' * 1024
        audio_url = 'https://example.invalid/sound.m4a'
        def fetch(_, request):
            self.assertEqual(request.url, audio_url)
            return Response(io.BytesIO(sample),audio_url,{'Content-Length':str(len(sample))})
        fixture = dict(id=YT[-11:], title='test', formats=[
            dict(url='https://example.invalid/muxed.mp4',ext='mp4',vcodec='h264',acodec='aac'),
            dict(url=audio_url,ext='m4a',vcodec='none',acodec='aac')])
        with tempfile.TemporaryDirectory() as work, \
             patch.object(YoutubeIE,'_real_extract',return_value=fixture), \
             patch.object(YoutubeDL,'urlopen',fetch):
            result = sites.online(dict(source=YT,language='auto',force=False),Path(work),Mock())
            self.assertEqual(result[-1].name,'audio.m4a')
            self.assertEqual(result[-1].read_bytes(),sample)
