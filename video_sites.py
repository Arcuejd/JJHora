"""Public single-video sources. Never load personal browser profiles."""
import json
import urllib.request as net
from urllib.error import HTTPError
from urllib.parse import parse_qs, urljoin, urlsplit
from pathlib import Path

import bili
from transcript import ROOT, DOUYIN, DY_SHORT, YOUTUBE, parse, read, save, source_url


class NoRedirect(net.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def resolve_douyin(url):
    """Stop at the first video ID. Never follow arbitrary share redirects."""
    opener = net.build_opener(NoRedirect)
    for _ in range(4):
        try:
            with opener.open(net.Request(url, headers={'User-Agent': bili.UA}), timeout=15):
                break
        except HTTPError as exc:
            with exc:
                if exc.code not in (301, 302, 303, 307, 308) or not exc.headers.get('Location'):
                    raise
                target = urljoin(url, exc.headers['Location'])
            if urlsplit(target).scheme not in ('http', 'https'):
                break
            try:
                target = source_url(target)
            except ValueError:
                break
            if target.startswith(DOUYIN):
                return target
            if not target.startswith(DY_SHORT) or target == url:
                break
            url = target
    raise ValueError('抖音短链接未指向单条视频，请在浏览器中打开视频并复制完整地址。')


def json3(data):
    """YouTube ASR JSON contains incremental words, unlike its rolling VTT."""
    rows = []
    for e in json.loads(data)['events']:
        text = ' '.join(''.join(s.get('utf8', '') for s in e.get('segs', [])).split())
        if not text or 'tStartMs' not in e:
            continue
        a = e['tStartMs'] / 1000
        b = a + (e.get('dDurationMs') or 1000) / 1000
        if 0 <= a < b < 1e8:
            rows.append((a, b, text))
    return rows


def youtube_captions(ydl, meta, wanted):
    original = (meta.get('language') or '').lower().split('-')[0]
    candidates = []
    for auto, group in enumerate(('subtitles', 'automatic_captions')):
        for lang, tracks in (meta.get(group) or {}).items():
            base = lang.lower().split('-')[0]
            if base not in ('en','zh') or wanted not in ('auto', base):
                continue
            for track in tracks:
                ext = track.get('ext')
                url = track.get('url', '')
                if ext not in ('json3', 'srt', 'vtt') or 'tlang' in parse_qs(urlsplit(url).query):
                    continue
                if auto and ext == 'vtt':
                    continue  # rolling auto-captions repeat text across cues
                priority = (base != original, auto, not lang.endswith('-orig'), ext != 'json3')
                candidates.append((priority, lang, track))
    for priority, lang, track in sorted(candidates, key=lambda item: item[0])[:6]:
        try:
            data = track.get('data')
            if not data:
                url = track['url']
                addr = urlsplit(url)
                if addr.scheme != 'https' or not (addr.hostname or '').endswith('.youtube.com'):
                    continue
                with ydl.urlopen(url) as response:
                    raw = response.read(16*1024*1024 + 1)
                    if len(raw) > 16*1024*1024:
                        continue
                    data = raw.decode('utf-8-sig')
            rows = json3(data) if track['ext'] == 'json3' else parse(data)
            if rows:
                label = '自动字幕' if priority[1] else '字幕'
                return rows, f'YouTube {label} · {lang}'
        except Exception:
            continue  # an expired or malformed caption needn't block audio
    return [], ''


def online(job, work, report):
    url = source_url(job['source'])
    if not url.startswith((YOUTUBE, DOUYIN, DY_SHORT)):
        return bili.online(job, work, report)
    cached = work / 'audio.json'
    if cached.exists():
        info = read(cached)
        path = work / info['name']
        if path.parent == work and path.is_file() and path.name.startswith('audio.'):
            return info['title'], info['url'], [], '', path
    try:
        from yt_dlp import YoutubeDL
    except ImportError:
        raise RuntimeError('请点「安装并重试」安装 yt-dlp 等基础组件。') from None

    youtube = url.startswith(YOUTUBE)
    site = 'YouTube' if youtube else '抖音'
    report(f'正在解析{site}视频', 2)

    def progress(event):
        length = event.get('total_bytes') or event.get('total_bytes_estimate')
        if length and event.get('status') == 'downloading':
            pct = min(100, int(event.get('downloaded_bytes', 0)*100/length))
            report(f'{site} · 下载媒体  {pct}%', 5 + pct * .12)

    opts = dict(noplaylist=True, quiet=True, noprogress=True, no_warnings=True,
                socket_timeout=20, retries=2, extractor_retries=1,
                outtmpl=str(work / 'audio.%(ext)s'), progress_hooks=[progress],
                fixup='never', format='bestaudio/best', windowsfilenames=True)
    captions = youtube and not job['force']
    if youtube:
        node = ROOT / '.venv/Lib/site-packages/playwright/driver/node.exe'
        runtimes = {'deno': {}, 'node': {'path': str(node)} if node.is_file() else {}}
        opts.update(js_runtimes=runtimes, writesubtitles=captions,
                    ignore_no_formats_error=captions)
    try:
        if url.startswith(DY_SHORT):
            url = resolve_douyin(url)
        with YoutubeDL(opts) as ydl:
            if captions:
                report('正在查找 YouTube 中英文字幕', 4)
            if youtube:
                meta = ydl.extract_info(url, download=False, process=False)
            else:
                from douyin import public_video
                report('正在读取抖音公开播放页', 4)
                try:
                    meta = public_video(url)
                except Exception as exc:
                    missing = isinstance(exc, ImportError) or 'Executable doesn' in str(exc)
                    if missing:
                        report('抖音播放组件未安装，尝试直接读取', 4)
                    try:
                        meta = ydl.extract_info(url, download=False, process=False)
                    except Exception:
                        if missing:
                            raise ValueError('请点「安装组件」中的「安装 / 更新抖音支持」，再重试此任务。') from exc
                        raise
            if meta.get('_type', 'video') != 'video' or meta.get('is_live') or (
                    meta.get('live_status') in ('is_live', 'is_upcoming', 'post_live')):
                raise ValueError('请使用单条已发布的视频或直播回放，不支持直播和合集。')
            title = ' '.join((meta.get('title') or url).split())
            if captions:
                rows, origin = youtube_captions(ydl, meta, job['language'])
                if rows:
                    return title, url, rows, origin, None
                ydl.params.update(writesubtitles=False, ignore_no_formats_error=False)
            report(f'{site} · 正在获取音频', 5)
            info = ydl.process_ie_result(meta, download=True)
            path = Path(ydl.prepare_filename(info))
    except ValueError:
        raise
    except Exception as err:
        detail = str(err).lower()
        if any(term in detail for term in ('ssl', 'timed out', 'getaddrinfo', 'connection', 'resolve host')):
            msg = f'无法连接{site}，请检查当前网络能否打开该视频。'
        elif any(term in detail for term in ('cookies','sign in','403','login','private','429')):
            msg = f'{site}未允许匿名读取，可能需要登录或验证。声笺不会读取浏览器账号。'
        else:
            msg = f'{site}暂时无法获取此视频，请确认视频仍公开可播放，或更新基础组件后重试。'
        raise RuntimeError(msg + '可用「选择文件」导入有权使用的本地视频或字幕。') from err
    if path.parent != work or not path.is_file() or not path.stat().st_size:
        raise RuntimeError('未取得可用的媒体文件，请检查链接或导入本地文件。')
    save(cached, dict(title=title, url=url, name=path.name))
    return title, url, [], '', path
