"""Private local llama.cpp worker, shared by the translation queue."""
import atexit
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time
import re
from hy_setup import HOME, MODEL, MODEL_SIZE, SERVER

ENGINE='混元精译'
QUICK='快速翻译'


def ready():
    return SERVER.is_file() and MODEL.is_file() and MODEL.stat().st_size==MODEL_SIZE


def context_for(title, previous=''):
    return (title[:140],previous[-110:])


def key(text,lang,context):
    data=json.dumps(['hy-1.5-v2',lang,context,text],ensure_ascii=False)
    return hashlib.sha256(data.encode('utf8')).hexdigest()


def prompt(text,lang,context):
    title,prev=context
    info=['视频主题：'+title] if title else []
    if prev:
        info.append('上文：'+prev)
    if lang=='en-zh' and re.search(r'电路板|封装载板|printed circuit board|\bPCB\b',title,re.I):
        info.append('术语参考：PCB 为印刷电路板，board 指电路板，graphics card 为显卡，package substrate 为封装基板，prepreg 为半固化片，copper tracks 为铜走线。')
    target='简体中文' if lang=='en-zh' else '英文'
    lead='参考上面的信息，' if info else ''
    return '\n'.join(info+[f'{lead}将以下文本翻译为{target}，注意保留原文中的数字和英文缩写，只输出本段译文，不要翻译上文，也不要额外解释：',text])


class LocalModel:
    def __init__(self):
        self.proc=None
        self.port=None
        self.secret=secrets.token_urlsafe(30)
        self.device=''
        self.prefer_cpu=True
        self.guard=threading.RLock()
        self.ending=False
        self.loaded=False
        atexit.register(self.shutdown)

    def close(self):
        with self.guard:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
            self.proc=None
            self.loaded=False

    def shutdown(self):
        self.ending=True
        self.close()

    def request(self,path,body=None,timeout=120):
        con=http.client.HTTPConnection('127.0.0.1',self.port,timeout=timeout)
        try:
            con.request('POST' if body else 'GET',path,json.dumps(body).encode() if body else None,
                        {'Authorization':'Bearer '+self.secret,'Content-Type':'application/json'})
            response=con.getresponse()
            data=json.loads(response.read())
            if response.status!=200:
                raise RuntimeError(str(data.get('error',data))[:300])
            return data
        finally:
            con.close()

    def start(self,cpu=False,stop=lambda:False):
        if not ready():
            raise RuntimeError('混元尚未安装，请在「安装组件」中安装混元精译。')
        with self.guard:
            if self.proc and self.proc.poll() is None:
                return
            if self.ending or stop():
                raise InterruptedError()
            with socket.socket() as s:
                s.bind(('127.0.0.1',0))
                self.port=s.getsockname()[1]
            env=os.environ.copy()
            paths=list((Path(sys.prefix)/'Lib/site-packages/nvidia').glob('*/bin'))
            env['PATH']=os.pathsep.join([str(p) for p in paths]+[env.get('PATH','')])
            env['LLAMA_API_KEY']=self.secret
            args=[str(SERVER),'-m',str(MODEL),'--offline','--no-ui','--no-mmproj','--host','127.0.0.1',
                  '--port',str(self.port),'-c','2048','-np','1','-ngl','0' if cpu else '99',
                  '-b','256','-ub','128','-t','5','--cache-ram','0','--no-warmup','--sleep-idle-seconds','480']
            if cpu:
                args.extend(['--device','none'])
            self.device='CPU' if cpu else 'GPU'
            self.loaded=False
            with (HOME/'hy-server.log').open('wb') as log:
                self.proc=subprocess.Popen(args,cwd=SERVER.parent,env=env,stdin=subprocess.DEVNULL,
                    stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        until=time.monotonic()+140
        while time.monotonic()<until:
            if self.ending or stop():
                self.close()
                raise InterruptedError()
            if self.proc.poll() is not None:
                break
            try:
                if self.request('/health',timeout=1).get('status')=='ok':
                    return
            except (OSError, RuntimeError, http.client.HTTPException):
                time.sleep(.2)
        self.close()
        raise RuntimeError('混元启动失败。请检查 models/hunyuan/hy-server.log 或切回快速翻译。')

    def run(self,text,lang,context,stop=lambda:False):
        try:
            self.start(cpu=self.prefer_cpu,stop=stop)
        except RuntimeError:
            if self.prefer_cpu or not ready():
                raise
            self.start(cpu=True,stop=stop)
        question=prompt(text,lang,context).replace('<｜','< |')
        body=dict(model='local',messages=[dict(role='user',content=question)],
                  max_tokens=820,temperature=.7,top_p=.6,top_k=20,repeat_penalty=1.05,seed=42,stream=False)
        try:
            data=self.request('/v1/chat/completions',body,timeout=150)
        except (OSError, http.client.HTTPException, RuntimeError):
            gpu=self.device=='GPU'
            self.close()
            if stop():
                raise InterruptedError()
            if not gpu:
                raise
            self.start(cpu=True,stop=stop)
            data=self.request('/v1/chat/completions',body,timeout=150)
        if stop():
            raise InterruptedError()
        self.loaded=True
        result=data['choices'][0]
        answer=result['message']['content'].strip()
        if not answer or result.get('finish_reason')=='length':
            raise ValueError('此段混元译文不完整，请缩短选区后再试。')
        if lang=='en-zh' and re.search(r'\bPCB\b',text) and 'PCB' not in answer and '印刷电路板' in answer:
            answer=answer.replace('印刷电路板','印刷电路板（PCB）',1)
        return answer

    def translate(self,text,lang,context,stop=lambda:False):
        chunks=[]
        while len(text)>480:
            cut=max(text.rfind(c,200,478) for c in '。！？；.?!;\n')
            if cut<200:
                cut=text.rfind(' ',220,478)
            cut=cut+1 if cut>=200 else 450
            chunks.append(text[:cut])
            text=text[cut:]
        chunks.append(text)
        answers=[]
        for part in chunks:
            if stop():
                raise InterruptedError()
            answers.append(self.run(part,lang,context,stop))
        return (' ' if lang=='zh-en' else '').join(answers)


model=LocalModel()

