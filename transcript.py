"""Caption parsing, timestamp-preserving export and safe filenames."""
import html
import json
import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode

ROOT = Path(__file__).resolve().parent
SUBS = {'.srt', '.vtt', '.json', '.bcc'}
BV = r'BV[0-9a-zA-Z]{10}'
YOUTUBE = 'https://www.youtube.com/watch?v='
DOUYIN = 'https://www.douyin.com/video/'
DY_SHORT = 'https://v.douyin.com/'
STAMP = r'(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3}'


def source_url(value):
    value = value.strip().strip('"')
    if re.fullmatch(BV, value, re.I):
        return 'https://www.bilibili.com/video/BV' + value[2:] + '?p=1'
    link = re.search(r'''https?://[^\s，。！、；】）《》<>"'一-鿿]+''', value, re.I)
    if not link:
        if Path(value).is_file():
            return str(Path(value).resolve())
        raise ValueError('请粘贴 B 站、抖音、YouTube 视频链接或 BV 号，也可选择本地文件。')
    u = urlsplit(link.group().rstrip('.,;!)]'))
    if not u.hostname or u.netloc.lower() != u.hostname:
        raise ValueError('请使用平台原始视频地址。')
    params = parse_qs(u.query)
    if u.hostname in ('youtube.com','www.youtube.com','m.youtube.com','music.youtube.com',
                      'youtu.be','www.youtu.be','www.youtube-nocookie.com'):
        if u.hostname in ('youtu.be','www.youtu.be'):
            vid = u.path.strip('/')
        elif u.path.rstrip('/') == '/watch':
            vid = params.get('v', [''])[0]
        else:
            match = re.fullmatch(r'/(?:shorts|embed|live)/([\w-]+)/?', u.path)
            vid = match[1] if match else ''
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', vid):
            raise ValueError('请粘贴单条 YouTube 视频或 Shorts 链接，不支持频道和播放列表。')
        return YOUTUBE + vid
    if u.hostname == 'v.douyin.com' and re.fullmatch(r'/[A-Za-z0-9_-]+/?', u.path):
        return DY_SHORT + u.path.strip('/') + '/'
    if u.hostname in ('douyin.com','www.douyin.com','m.douyin.com','iesdouyin.com','www.iesdouyin.com'):
        match = re.fullmatch(r'/(?:share/)?video/([0-9]+)/?', u.path)
        vid = match[1] if match else params.get('modal_id', [''])[0]
        if not re.fullmatch(r'[0-9]{10,22}', vid):
            raise ValueError('请打开一条抖音视频后复制链接，或直接粘贴分享文案。')
        return DOUYIN + vid
    if u.hostname == 'b23.tv' and re.fullmatch(r'/[a-zA-Z0-9]+/?', u.path):
        return 'https://b23.tv' + u.path
    match = re.fullmatch(r'/video/(' + BV + r'|av\d+)/?', u.path, re.I)
    if u.hostname not in ('bilibili.com', 'www.bilibili.com', 'm.bilibili.com') or not match:
        raise ValueError('请使用 B 站、抖音或 YouTube 的单条视频链接。')
    part = params.get('p', ['1'])[0]
    if not part.isdigit() or not 1 <= int(part) <= 100000:
        raise ValueError('链接的分 P 编号不正确。')
    return 'https://www.bilibili.com/video/' + match[1] + '?p=' + str(int(part))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(data, encoding='utf-8')
    os.replace(temp, path)


def save(path, value):
    write(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def stamp(seconds, srt=False):
    h, rem = divmod(max(0, round(seconds * 1000)), 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f'{h:02}:{m:02}:{s:02}' + (f',{ms:03}' if srt else '')


def seconds(text):
    total = 0.
    for k in text.replace(',', '.').split(':'):
        total = total * 60 + float(k)
    return total


def parse(text, kind='.srt'):
    text = text.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    if kind.lower() in ('.json', '.bcc'):
        data = json.loads(text)
        rows = data if isinstance(data, list) else data.get('body', data.get('segments', []))
        values = [(r.get('from', r.get('start')), r.get('to', r.get('end')),
                   r.get('content', r.get('text', ''))) for r in rows]
    else:
        values = []
        for block in re.split(r'\n[ \t]*\n+', text):
            match = re.search(r'(?m)^[ \t]*(' + STAMP + r')\s*-->\s*(' + STAMP + r')[^\n]*\n', block)
            if match:
                values.append((seconds(match[1]), seconds(match[2]), block[match.end():]))
    rows = []
    for a, b, line in values:
        line = html.unescape(re.sub(r'<[^>]+>|\{\\[^}]+\}', '', str(line)))
        line = ' '.join(line.split())
        if line and 0 <= float(a) < float(b) < 1e8:
            rows.append((float(a), float(b), line))
    if not rows:
        raise ValueError('未找到有效的带时间戳字幕，请检查文件内容。')
    return sorted(rows, key=lambda row: row[0])


def load_sub(path):
    raw = path.read_bytes()
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        text = raw.decode('utf-16')
    else:
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = raw.decode('gb18030')
    return parse(text, path.suffix)


def paragraphs(rows):
    buf, start, last = '', 0, 0
    for a, b, text in rows:
        if buf and (a-last > 3 or len(buf) >= 230 or a-start >= 45 or
                    (len(buf) > 95 and buf.endswith(tuple('。！？.?!')))):
            yield start, buf
            buf = ''
        if not buf:
            start = a
        if buf and text and text[0] not in '。，、！？：；.,!?;:':
            if buf[-1].isascii() and text[0].isascii():
                buf += ' '
            elif buf[-1].isalnum() and text[0].isalnum():
                # Preserve phrase boundaries without guessing missing punctuation.
                buf += ' '
        buf += text
        last = b
    if buf:
        yield start, buf


def jump(url, time):
    if url.startswith(DOUYIN):
        return url
    return url + ('&' if '?' in url else '?') + urlencode({'t': int(time)})


def safe_name(title):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', unicodedata.normalize('NFC', title))
    return name.strip(' .')[:64] or '未命名'


def export(folder, title, url, rows, origin):
    if not rows:
        raise ValueError('没有识别出语音。请检查音轨或切换语言重试。')
    md = [f'# {title}', f'来源：{url}' if url else '本地文件', f'文本来源：{origin}']
    plain = []
    for a, text in paragraphs(rows):
        tag = f'[{stamp(a)}]({jump(url,a)})' if url else f'**{stamp(a)}**'
        md.append(tag + '　' + html.escape(text, quote=False))
        plain.append(text)
    srt = ''.join(f'{i}\n{stamp(a,True)} --> {stamp(b,True)}\n{line}\n\n'
                  for i, (a,b,line) in enumerate(rows, 1))
    write(folder / 'transcript.txt', '\n\n'.join(plain) + '\n')
    write(folder / 'transcript.md', '\n\n'.join(md) + '\n')
    write(folder / 'transcript.srt', srt)
    save(folder / 'transcript.json', dict(title=title, url=url, origin=origin,
         segments=[dict(start=a, end=b, text=text) for a,b,text in rows]))

