"""Read a public Douyin watch page in a fresh, short-lived browser."""
import os
from urllib.parse import parse_qs, urlsplit
from transcript import ROOT, DOUYIN


def media_info(item, url):
    vid = url[len(DOUYIN):]
    if str(item.get('aweme_id')) != vid or item.get('images'):
        raise ValueError('没有找到对应的抖音视频，暂不支持图文作品。')
    video = item.get('video') or {}
    # DASH sound belongs to the video. The separate music field can be just a song.
    tracks = [(entry.get('audio_meta') or {}, True) for entry in (video.get('bit_rate_audio') or [])]
    tracks += [(video.get(key) or {}, False) for key in ('play_addr', 'play_addr_h264')]
    formats = []
    seen = set()
    for track, audio in tracks:
        for addr in track.get('url_list') or []:
            parsed = urlsplit(addr)
            if (parsed.scheme != 'https' or parsed.netloc != parsed.hostname or
                    not (parsed.hostname or '').endswith(('.douyinvod.com', '.douyin.com', '.bytecdn.cn',
                                                          '.zjcdn.com', '.douyincdn.com')) or addr in seen):
                continue
            seen.add(addr)
            formats.append(dict(url=addr, format_id=str(len(formats)),
                                ext='m4a' if audio else 'mp4', acodec='aac',
                                vcodec='none' if audio else 'h264',
                                filesize=track.get('size') or track.get('data_size')))
    if not formats:
        raise ValueError('抖音播放页未提供公开音视频，请使用有权处理的本地文件。')
    title = ' '.join((item.get('desc') or '').split())[:160] or '抖音 ' + vid
    return dict(id=vid, title=title, formats=formats, webpage_url=url,
                extractor='Douyin', extractor_key='Douyin', http_headers={'Referer': url})


def public_video(url):
    from playwright.sync_api import sync_playwright
    vid = url[len(DOUYIN):]

    def matches(response):
        u = urlsplit(response.url)
        return (u.hostname == 'www.douyin.com' and u.path.endswith('/aweme/detail/')
                and parse_qs(u.query).get('aweme_id') == [vid] and response.status == 200)

    os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(ROOT / '.venv' / 'pw')
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, timeout=15000)
        try:
            page = browser.new_page(accept_downloads=False)
            with page.expect_response(matches, timeout=30000) as response:
                page.goto(url, wait_until='domcontentloaded', timeout=30000)
            detail = response.value.json().get('aweme_detail')
            if not detail:
                raise ValueError('该抖音视频暂不可公开读取，请检查链接或选择本地文件。')
            return media_info(detail, url)
        finally:
            browser.close()
