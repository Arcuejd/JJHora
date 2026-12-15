"""Download and verify the Systran multilingual small model from ModelScope."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import time
import urllib.request as net

ROOT = Path(__file__).resolve().parent
FILES = {
    'model.bin': (483546902, '3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671'),
    'config.json': (2370, 'b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828'),
    'tokenizer.json': (2203239, 'fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab'),
    'vocabulary.txt': (459861, '34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913'),
}


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def fetch(name):
    size, sha = FILES[name]
    folder = ROOT/'models'/'small'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder/name
    if target.exists():
        if digest(target) == sha:
            return
        raise ValueError(f'{name} 与预期版本不同，已保留原文件，请先备份后移走。')
    part = folder/(name+'.part')
    for attempt in range(4):
        base = ('https://www.modelscope.cn','https://modelscope.cn')[attempt%2]
        url = f'{base}/models/Systran/faster-whisper-small/resolve/master/{name}'
        offset = part.stat().st_size if part.exists() else 0
        try:
            if offset < size:
                request = net.Request(url, headers={'Range':f'bytes={offset}-'} if offset else {})
                with net.urlopen(request,timeout=90) as reply:
                    if reply.status == 200:
                        offset = 0
                    elif not reply.headers.get('Content-Range','').startswith(f'bytes {offset}-'):
                        raise ValueError('下载范围不匹配')
                    with part.open('ab' if offset else 'wb') as out:
                        while buf := reply.read(1024*1024):
                            out.write(buf)
                            if out.tell()%(16*1024*1024) == 0:
                                print(f'{name} {100*out.tell()/size:.0f}%',flush=True)
            if part.stat().st_size < size:
                raise IOError('下载未完成')
            if digest(part) != sha:
                part.unlink()
                raise ValueError('文件校验失败')
            part.replace(target)
            print(name,'SHA-256 OK',flush=True)
            return
        except Exception as err:
            print(name,type(err).__name__,str(err)[:110],flush=True)
            if attempt == 3:
                raise
            time.sleep(1+attempt)


def prepare_small():
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch,FILES))


if __name__=='__main__':
    prepare_small()

