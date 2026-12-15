"""Install verified local Hunyuan translation assets in the project directory."""
import hashlib
import os
import zipfile
import urllib.request
from pathlib import Path

HOME=Path(__file__).resolve().parent/'models'/'hunyuan'
MODEL=HOME/'HY-MT1.5-1.8B-Q4_K_M.gguf'
MODEL_SHA='4383ac0c3c8e476de98ff979c2a3f069f8c4fb385e7860cf2d28da896cc477c7'
MODEL_SIZE=1133080512
BASE='https://www.modelscope.cn/models/Tencent-Hunyuan/HY-MT1.5-1.8B-GGUF/resolve/master/'

def verify(file,sha):
    with file.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=sha:
            raise ValueError(f'{file.name} 校验失败')

def fetch(url,target,size,sha):
    target.parent.mkdir(exist_ok=True,parents=True)
    if target.exists():
        verify(target,sha)
        return
    part=target.with_suffix(target.suffix+'.part')
    for attempt in range(3):
        offset=part.stat().st_size if part.exists() else 0
        try:
            if offset<size:
                req=urllib.request.Request(url,headers=({'Range':f'bytes={offset}-'} if offset else {}))
                if url.startswith('https://api.github.com/'):
                    req.add_header('Accept','application/octet-stream')
                with urllib.request.urlopen(req,timeout=120) as response:
                    if response.status==200:
                        offset=0
                    elif not response.headers.get('Content-Range','').startswith(f'bytes {offset}-'):
                        raise OSError('下载范围异常')
                    with part.open('ab' if offset else 'wb') as f:
                        while chunk:=response.read(1024*1024):
                            f.write(chunk)
                            if f.tell()%(32*1024*1024)==0:
                                print(f'{target.name}  {100*f.tell()/size:.0f}%',flush=True)
            if part.stat().st_size<size:
                raise OSError('下载中断')
            verify(part,sha)
            os.replace(part,target)
            print(target.name,'SHA256 OK',flush=True)
            return
        except ValueError:
            part.unlink(missing_ok=True)
            if attempt==2:
                raise
        except OSError as exc:
            print(str(exc)[:140],flush=True)
            if attempt==2:
                raise

def model():
    fetch(BASE+MODEL.name,MODEL,MODEL_SIZE,MODEL_SHA)
    fetch(BASE+'License.txt',HOME/'License.txt',16192,'1db8b9867bfe5a98f7e7de5a5844d75851d6a5134ad81faf2df31f12c101faa1')


RUNTIME=HOME/'cuda'
SERVER=RUNTIME/'llama-server.exe'

def runtime():
    archive=HOME/'cuda-api.zip'
    fetch('https://api.github.com/repos/ggml-org/llama.cpp/releases/assets/438012109',
          archive,261143138,'b2b1a00f7470259b594cdd4cfc100c8fb53dc2070b83e6d2b715632e578136e7')
    RUNTIME.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if Path(name).name==name and (name.endswith('.dll') or name==SERVER.name):
                file=RUNTIME/name
                data=z.read(name)
                if not file.is_file() or file.read_bytes()!=data:
                    file.write_bytes(data)
    print('llama.cpp b9500 OK',flush=True)

if __name__=='__main__':
    model()
    runtime()
