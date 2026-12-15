"""Durable serial job queue. All SQLite access happens on the UI thread."""
import json
import os
import queue
import re
import sqlite3
import stat
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from transcript import ROOT, read, save, source_url, safe_name, DOUYIN, DY_SHORT, YOUTUBE

DATA = ROOT/'data'
VENV = ROOT/'.venv/Scripts/python.exe'
OUTPUT = ROOT/'output'
CACHE_FILE = re.compile(r'worker\.log|(?:job|audio|translation|hunyuan|block-\d{6})\.json(?:\.tmp)?|'
                        r'audio\.(?:m4a|mp4|webm|aac|opus|ogg|flac|mp3)(?:\.part|\.ytdl)?')
EXPORT_FILE = re.compile(r'transcript\.(?:txt|md|srt|json)(?:\.tmp)?')


def owned_files(base, folder, pattern, protected):
    """Only regular files directly inside the expected task folder are eligible."""
    if not folder.exists():
        return []
    if folder.parent != base or folder.resolve() != base.resolve()/folder.name:
        raise ValueError('任务路径异常，已停止清理。')
    for entry in (base, folder):
        info = entry.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info,'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('任务目录是链接或已移动，已停止清理。')
    result = []
    for file in folder.iterdir():
        if not pattern.fullmatch(file.name) or file in protected:
            continue
        info = file.lstat()
        if stat.S_ISREG(info.st_mode) and not getattr(info,'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            result.append((file, info.st_size, info.st_mtime_ns, info.st_ino))
    return sorted(result)


def python():
    return str(VENV if VENV.exists() else Path(sys.executable).with_name('python.exe'))


class Tasks:
    def __init__(self):
        DATA.mkdir(exist_ok=True)
        self.db = sqlite3.connect(DATA/'history.sqlite')
        self.db.row_factory = sqlite3.Row
        self.db.execute('''CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, title TEXT, state TEXT, progress REAL DEFAULT 0,
            detail TEXT DEFAULT '', output TEXT DEFAULT '')''')
        self.db.execute('CREATE TABLE IF NOT EXISTS job_specs(id TEXT PRIMARY KEY, spec TEXT NOT NULL)')
        for (key,) in self.db.execute('SELECT id FROM jobs EXCEPT SELECT id FROM job_specs').fetchall():
            try:
                self.remember(read(DATA/key/'job.json'))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        self.db.execute("""UPDATE jobs SET state='已暂停', detail='可从最近的分段继续'
                            WHERE state in ('处理中','等待中')""")
        self.db.commit()
        self.active = self.proc = None
        self.events = queue.Queue()
        self.installing = False
        self.repair_key = None
        self.last_install = ''
        self.retry_cpu = False
        self.gpu = False

    def rows(self):
        return self.db.execute('SELECT * FROM jobs ORDER BY id DESC').fetchall()

    def row(self, key):
        return self.db.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone()

    def deletion_plan(self, keys, mode):
        if mode not in ('record','cache','all') or not keys:
            raise ValueError('请先选择要删除的任务。')
        files = []
        protected = set()
        if mode != 'record':
            for (spec,) in self.db.execute('SELECT spec FROM job_specs'):
                source = json.loads(spec)['source']
                if not source.startswith('https://'):
                    protected.add(Path(source))
        for key in dict.fromkeys(keys):
            row = self.row(key)
            if not row or not re.fullmatch(r'\d{8}-\d{6}-\d{6}', key):
                raise ValueError('任务已变更，请重新选择。')
            if key in (self.active, self.repair_key) or row['state']=='处理中':
                raise ValueError('选中项包含正在处理或修复的任务，请先暂停任务或等待修复完成。')
            if mode == 'record':
                continue
            files.extend(owned_files(DATA, DATA/key, CACHE_FILE, protected))
            if mode == 'all' and row['output']:
                expected = OUTPUT/(key+'_'+safe_name(row['title']))
                if Path(row['output']) != expected:
                    raise ValueError('导出位置与任务不匹配，请检查文件夹。')
                files.extend(owned_files(OUTPUT, expected, EXPORT_FILE, protected))
        return files

    def delete(self, keys, mode, approved):
        files = self.deletion_plan(keys, mode)
        if files != approved:
            raise ValueError('任务文件已发生变化，请重新确认删除范围。')
        for path, *_ in files:
            path.unlink(missing_ok=True)
        for folder in {f[0].parent for f in files}:
            try:
                folder.rmdir()  # Leave folders with any unrecognized or protected files intact.
            except OSError:
                pass
        with self.db:
            self.db.executemany('DELETE FROM job_specs WHERE id=?', [(k,) for k in keys])
            self.db.executemany('DELETE FROM jobs WHERE id=?', [(k,) for k in keys])

    def remember(self, job):
        self.db.execute('INSERT OR IGNORE INTO job_specs VALUES (?,?)',
                        (job['id'], json.dumps(job, ensure_ascii=False)))

    def spec(self, key):
        path = DATA/key/'job.json'
        try:
            return read(path)
        except (FileNotFoundError, ValueError):
            row = self.db.execute('SELECT spec FROM job_specs WHERE id=?', (key,)).fetchone()
            if not row:
                return None
            job = json.loads(row[0])
            save(path, job)
            return job

    def update(self, key, **kw):
        self.db.execute('UPDATE jobs SET ' + ','.join(k+'=?' for k in kw)+' WHERE id=?',
                        [*kw.values(), key])
        self.db.commit()

    def add(self, source, language, model, force, cpu):
        source = source_url(source)
        key = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        job = dict(id=key, source=source, language=language, model=model, force=force, cpu=cpu)
        title = source.split('/')[-1] if source.startswith('https://') else Path(source).stem
        if source.startswith(YOUTUBE):
            title = 'YouTube · ' + source[len(YOUTUBE):]
        elif source.startswith((DOUYIN, DY_SHORT)):
            title = '抖音 · ' + source.rstrip('/').split('/')[-1]
        if not source.startswith('https://'):
            s = Path(source).stat()
            job['fingerprint'] = [s.st_size, s.st_mtime_ns]
        save(DATA/key/'job.json', job)
        self.remember(job)
        self.db.execute("INSERT INTO jobs (id,title,state) VALUES (?,?,'等待中')", (key,title))
        self.db.commit()
        return key

    def spawn(self, args, log, installing=False):
        self.events = queue.Queue()
        self.proc = subprocess.Popen([python(), '-X', 'utf8', '-u', *args], cwd=ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
            env=dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8'))
        threading.Thread(target=self.pump, args=(self.proc, self.events, log, installing), daemon=True).start()

    @staticmethod
    def pump(proc, events, log, installing):
        with log.open('a', encoding='utf-8') as f, proc.stdout as pipe:
            for raw in pipe:
                line = raw.decode('utf-8','replace').strip()
                if not line:
                    continue
                if installing:
                    events.put({'install':line})
                else:
                    try:
                        msg = json.loads(line)
                        if isinstance(msg,dict):
                            events.put(msg)
                            continue
                    except ValueError:
                        pass
                f.write(line + '\n')
        events.put({'exit':proc.wait()})

    def install(self, gpu=False, model=None, repair_key=None):
        if self.proc:
            return
        options = ['--model', model] if model else (['--gpu'] if gpu else [])
        if model == 'douyin':
            options = ['--douyin']
        self.spawn(['hy_setup.py'] if model=='hunyuan' else ['install.py'] + options, DATA/'install.log', True)
        self.repair_key = repair_key
        self.installing = True
        self.last_install = '正在安装，请保持网络连接…'

    def start(self, key, retry=False):
        self.retry_cpu, self.gpu, self.error, self.done = retry, False, '', None
        work = DATA/key
        try:
            if not self.spec(key):
                self.update(key, state='失败', detail='原任务信息缺失，请重新添加视频。')
                return
        except OSError as err:
            self.update(key, state='失败', detail='无法读取任务目录。'+str(err))
            return
        self.spawn(['worker.py', str(work)] + (['--cpu'] if retry else []), work/'worker.log')
        self.active = key
        self.update(key, state='处理中', detail='GPU 启动失败，切换 CPU' if retry else '正在准备任务')

    def pause(self, key):
        if key == self.active and self.proc:
            self.proc.kill()
            self.proc.wait()
            self.active = self.proc = None
            self.events = queue.Queue()
        if self.row(key)['state'] in ('处理中','等待中'):
            self.update(key, state='已暂停', detail='已保留完成的分段，继续时会重新处理未完成的部分。')

    def tick(self):
        changed = False
        while not self.events.empty():
            event = self.events.get_nowait()
            key = self.active
            changed = True
            if 'exit' in event:
                self.proc = self.active = None
                if self.installing:
                    self.installing = False
                    self.last_install = ('安装完成，可以继续任务。' if not event['exit']
                                         else '安装失败，请检查网络。详见 data/install.log。')
                    if self.repair_key and not event['exit']:
                        self.update(self.repair_key, state='等待中', progress=0, detail='已修复组件，等待重试')
                        self.last_install = '基础组件已安装，原任务已重新加入队列。'
                    self.repair_key = None
                elif self.done:
                    self.update(key, state='已完成', progress=100, output=self.done['done'],
                                detail=self.done['origin']+'  ·  已导出 TXT / MD / SRT / JSON')
                elif self.gpu and not self.retry_cpu:
                    self.start(key, True)
                else:
                    self.update(key, state='失败', detail=self.error or '进程意外退出，请查看任务日志。')
                break
            if 'install' in event:
                self.last_install = event['install'][:120]
            elif 'title' in event:
                self.update(key, title=event['title'])
            elif 'device' in event:
                self.gpu = event['device']=='GPU'
            elif 'status' in event:
                self.update(key, progress=event['progress'], detail=event['status'])
            elif 'error' in event:
                self.error = event['error']
            elif 'done' in event:
                self.done = event
        if self.proc is None:
            row = self.db.execute("SELECT id FROM jobs WHERE state='等待中' ORDER BY id LIMIT 1").fetchone()
            if row:
                self.start(row['id'])
                changed = True
        return changed

