"""Access publicly available Bilibili media only. No browser profile access."""
import json
import urllib.request as net
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode
from transcript import parse, source_url, read, save

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
HEAD = {'User-Agent': UA, 'Referer': 'https://www.bilibili.com/'}


def canonical(url):
    if url.startswith('https://b23.tv/'):
        with net.urlopen(net.Request(url, headers=HEAD), timeout=18) as response:
            url = source_url(response.geturl())
        if not url.startswith('https://www.bilibili.com/video/'):
            raise ValueError('短链接解析失败，请粘贴浏览器地址栏中的完整视频地址。')
    return source_url(url)


def preference(lang, wanted):
    lang = lang.lower()
    ai = lang.startswith('ai-')
    lang = lang.removeprefix('ai-')
    if wanted != 'auto' and not lang.startswith(wanted):
        return 100
    return (0 if lang.startswith('zh') else 3 if lang.startswith('en') else 6) + ai


def api(endpoint, params):
    req = net.Request('https://api.bilibili.com/x/' + endpoint + '?' + urlencode(params), headers=HEAD)
    with net.urlopen(req, timeout=18) as res:
        info = json.load(res)
    if info.get('code') != 0:
        raise ValueError(str(info.get('message', 'B 站暂时无法访问此视频')))
    return info['data']


def public_sub(url, wanted):
    u = urlsplit(url)
    vid = u.path.split('/')[-1]
    meta = api('web-interface/view', {'aid':vid[2:]} if vid.startswith('av') else {'bvid':vid})
    part = int(parse_qs(u.query).get('p', ['1'])[0])
    if part > len(meta['pages']):
        raise ValueError('分 P 编号超出视频范围。')
    page = meta['pages'][part-1]
    title = meta['title']
    if len(meta['pages']) > 1:
        title += f" · P{part} " + page['part']
    info = api('player/wbi/v2', {'aid':meta['aid'], 'cid':page['cid']})
    subs = (info.get('subtitle') or {}).get('subtitles') or []
    for item in sorted(subs, key=lambda s: preference(s['lan'], wanted)):
        addr = item.get('subtitle_url') or ''
        if addr.startswith('//'):
            addr = 'https:' + addr
        host = urlsplit(addr).hostname or ''
        if (not addr.startswith('https://') or not host.endswith(('.hdslb.com','.bilibili.com','.bilivideo.com'))
                or preference(item['lan'], wanted) >= 100):
            continue
        with net.urlopen(net.Request(addr, headers=HEAD), timeout=20) as res:
            return title, parse(res.read().decode('utf-8'), '.json'), item['lan']
    return title, [], ''


def online(job, work, report):
    cached = work / 'audio.json'
    if cached.exists():
        info = read(cached)
        if (work / info['name']).is_file():
            return info['title'], info['url'], [], '', work / info['name']
    report('正在解析 B 站视频', 2)
    url = canonical(job['source'])
    wanted = job['language']
    try:
        from yt_dlp import YoutubeDL
    except ImportError:
        if not job['force']:
            report('正在查找公开字幕', 4)
            title, rows, lang = public_sub(url, wanted)
            if rows:
                return title, url, rows, 'B 站字幕 · ' + lang, None
        reason = '已选择强制语音识别' if job['force'] else '当前没有可直接读取的字幕'
        raise RuntimeError(f'{reason}。缺少 yt-dlp，点击「安装并重试」以获取音轨。')
    class Log:
        def debug(self, msg): pass
        def warning(self, msg): pass
        def error(self, msg): pass
    def progress(d):
        length = d.get('total_bytes') or d.get('total_bytes_estimate')
        if length and d.get('status') == 'downloading':
            percent = min(100, int(d.get('downloaded_bytes', 0)*100/length))
            report(f'下载独立音轨  {percent}%', 5 + percent * .12)
    opts = dict(noplaylist=True, quiet=True, logger=Log(), socket_timeout=45, retries=3,
                outtmpl=str(work / 'audio.%(ext)s'), progress_hooks=[progress],
                fixup='never', format='bestaudio', windowsfilenames=True)
    if not job['force']:
        report('查找可用的中英文字幕', 4)
        try:
            with YoutubeDL(dict(opts, writesubtitles=True, subtitleslangs=['all','-danmaku'],
                                ignore_no_formats_error=True, format='best*')) as ydl:
                meta = ydl.extract_info(url, download=False)
                tracks = meta.get('subtitles') or {}
                for lang in sorted(tracks, key=lambda k: preference(k, wanted)):
                    if lang == 'danmaku' or preference(lang, wanted) >= 100:
                        continue
                    for track in tracks[lang]:
                        if track.get('data') and track.get('ext') in ('srt','vtt'):
                            rows = parse(track['data'])
                            return meta['title'], url, rows, 'B 站字幕 · ' + lang, None
        except Exception:
            report('字幕暂不可读，尝试独立音轨', 5)
    report('获取独立音轨', 5)
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        path = Path(ydl.prepare_filename(info))
        if not path.is_file():
            raise RuntimeError('未取得独立音轨，请改用本地媒体文件。')
        save(cached, dict(title=info['title'], url=url, name=path.name))
        return info['title'], url, [], '', path

