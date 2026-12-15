"""One isolated worker per job. A killed worker loses at most one audio block."""
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

from video_sites import online
from transcript import ROOT, SUBS, read, save, load_sub, seconds, stamp, safe_name, export

RATE = 16000
BLOCK = 300
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
last = None


def emit(**fields):
    print(json.dumps(fields, ensure_ascii=True), flush=True)


def report(status, percent):
    global last
    state = (status, round(percent, 2))
    if last != state:
        emit(status=status, progress=state[1])
        last = state


def ffmpeg():
    if shutil.which('ffmpeg'):
        return shutil.which('ffmpeg')
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        raise RuntimeError('需要 FFmpeg。请点击「安装组件」安装本地转录环境。')


def media_length(exe, path):
    result = subprocess.run([exe, '-hide_banner', '-nostdin', '-i', str(path)],
                            capture_output=True, creationflags=FLAGS, timeout=50)
    meta = result.stderr.decode('utf-8', 'replace')
    if 'Audio:' not in meta:
        raise ValueError('没有检测到音轨，文件可能已损坏或格式不支持。')
    match = re.search(r'Duration:\s*(\d+:\d+:\d+\.\d+)', meta)
    return seconds(match[1]) if match else 0


def decode(exe, path, cursor):
    # Seek to the exact sample offset. End the block at a low-energy gap.
    import numpy as np
    cmd = [exe, '-nostdin', '-v', 'error', '-ss', f'{cursor/RATE:.6f}', '-i', str(path),
           '-map', '0:a:0', '-t', str(BLOCK), '-ac', '1', '-ar', str(RATE),
           '-f', 's16le', 'pipe:1']
    result = subprocess.run(cmd, capture_output=True, creationflags=FLAGS, timeout=180)
    if result.returncode or (not result.stdout and result.stderr):
        raise RuntimeError('音频解码失败。' + result.stderr.decode('utf-8','replace')[-350:])
    wave = np.frombuffer(result.stdout, dtype='<i2').astype('float32') / 32768.
    if len(wave) == BLOCK * RATE:
        width = RATE // 4
        zone = wave[-20*RATE:].reshape(-1, width)
        cut = int(np.argmin(np.mean(zone**2, axis=1)))
        wave = wave[:len(wave) - 20 * RATE + cut * width + width//2]
    return wave


def gpu_libs():
    folders = list((Path(sys.prefix)/'Lib/site-packages/nvidia').glob('*/bin'))
    os.environ['PATH'] = os.pathsep.join([str(f) for f in folders] + [os.environ.get('PATH','')])
    handles = [os.add_dll_directory(str(f)) for f in folders] if os.name == 'nt' else []
    return handles


def cuda_available():
    # shutil.which normally checks PATHEXT, which excludes DLLs on Windows.
    paths = [Path(d.strip('"')) for d in os.environ.get('PATH', '').split(os.pathsep) if d]
    return all(any((folder / name).is_file() for folder in paths)
               for name in ('cublas64_12.dll', 'cudnn64_9.dll'))


def get_model(size, cpu, notify=True):
    os.environ.setdefault('HF_HUB_DISABLE_SYMLINKS_WARNING', '1')
    os.environ.setdefault('HF_HUB_DISABLE_TELEMETRY', '1')
    os.environ.setdefault('HF_HOME', str(ROOT/'models'/'hf'))
    handles = gpu_libs()
    try:
        from faster_whisper import WhisperModel
        import ctranslate2 as ct
    except ImportError as e:
        raise RuntimeError('语音组件未就绪，请使用「安装组件」。' + str(e))
    device = 'cpu'
    if not cpu and (os.name != 'nt' or cuda_available()):
        try:
            if ct.get_cuda_device_count():
                device = 'cuda'
        except RuntimeError:
            pass
    name = 'GPU' if device == 'cuda' else 'CPU'
    if notify:
        emit(device=name)
        report(f'正在加载 {size} · {name}', 19)
    manual = ROOT / 'models' / size
    if size == 'small' and not (manual/'model.bin').is_file():
        cache = ROOT/'models/cache/models--Systran--faster-whisper-small/snapshots'
        if not any(cache.glob('*/model.bin')):
            from model_setup import prepare_small
            if notify:
                report('首次下载 small 模型 · 约 486 MB', 19)
            prepare_small()
    local = (manual / 'model.bin').is_file()
    model = WhisperModel(str(manual) if local else size, device=device,
                         compute_type='int8_float16' if device == 'cuda' else 'int8',
                         cpu_threads=min(6, os.cpu_count() or 4),
                         download_root=str(ROOT/'models'/'cache'), local_files_only=local)
    return model, name, handles


def recognize(job, path, work, force_cpu, report_fn=report):
    exe = ffmpeg()
    duration = media_length(exe, path)
    index, cursor, rows = 0, 0, []
    while (checkpoint := work/f'block-{index:06}.json').is_file():
        chunk = read(checkpoint)
        if chunk['start'] != cursor or chunk['end'] <= cursor:
            raise ValueError('分段记录异常，请新建转换任务。')
        cursor = chunk['end']
        rows.extend(chunk['rows'])
        index += 1
    model, device, handles = get_model(job['model'], force_cpu or job['cpu'])
    lang = None if job['language'] == 'auto' else job['language']
    while True:
        start = cursor / RATE
        pct = 20 + min(77, 77*start/duration) if duration else 20
        report_fn(f'{device} · 第 {index+1} 段  {stamp(start)} / {stamp(duration) if duration else "未知"}', pct)
        audio = decode(exe, path, cursor)
        if not len(audio):
            break
        end = (cursor + len(audio)) / RATE
        segments, _ = model.transcribe(audio, language=lang, beam_size=3,
                                       vad_filter=True, condition_on_previous_text=False)
        block = []
        for seg in segments:
            line = seg.text.strip()
            a, b = max(start, start + seg.start), min(end, start + seg.end)
            if line and b > a:
                block.append([round(a,3), round(b,3), line])
                if duration:
                    report_fn(f'{device} · 第 {index+1} 段  {stamp(b)} / {stamp(duration)}',
                              20 + min(77, 77*b/duration))
        save(work/f'block-{index:06}.json', dict(start=cursor, end=cursor+len(audio), rows=block))
        rows.extend(block)
        index += 1
        cursor += len(audio)
        if len(audio) < (BLOCK-20)*RATE:
            break
    return rows


def run(work, force_cpu=False):
    job = read(work/'job.json')
    source = job['source']
    url = ''
    if source.startswith('https://'):
        title, url, rows, origin, path = online(job, work, report)
    else:
        path = Path(source)
        if not path.is_file():
            raise ValueError('找不到原文件，请将文件恢复至原位置。')
        if job['fingerprint'] != [path.stat().st_size, path.stat().st_mtime_ns]:
            raise ValueError('源文件已变更，请重新创建任务以免混入旧分段。')
        title = path.stem
        rows, origin = [], '本地字幕'
        if path.suffix.lower() in SUBS:
            rows = load_sub(path)
    emit(title=title)
    if not rows:
        rows = recognize(job, path, work, force_cpu)
        origin = 'Faster-Whisper · ' + job['model']
    report('整理段落并导出文件', 98)
    folder = ROOT / 'output' / (job['id'] + '_' + safe_name(title))
    export(folder, title, url, rows, origin)
    if url and path and path.parent == work:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    emit(done=str(folder), origin=origin)


if __name__ == '__main__':
    try:
        run(Path(sys.argv[1]), '--cpu' in sys.argv)
    except Exception as e:
        traceback.print_exc()
        msg = re.sub(r'\x1b\[[0-9;]*m', '', str(e))
        if 'huggingface' in msg.lower() or 'snapshot folder' in msg.lower():
            msg = '模型下载失败，请检查网络或按 README 放置离线模型。' + msg
        elif any(s in msg.lower() for s in ('getaddrinfo', 'timed out', 'urlopen error','connection refused','name resolution')):
            msg = '连接失败，请检查网络或改用本地文件。' + msg
        emit(error=msg[:500])
        sys.exit(1)

