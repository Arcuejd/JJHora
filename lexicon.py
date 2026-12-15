"""Local indices for ECDICT and CC-CEDICT. No query text goes to the download server."""
import csv
import hashlib
import io
import re
import sqlite3
import tarfile
import threading
import urllib.request
import zipfile
from contextlib import closing
from translation import BASE

SOURCES = {
    'en-zh': ('ecdict.tgz','https://registry.npmjs.org/ecdict/-/ecdict-0.0.4.tgz','ECDICT'),
    'zh-en': ('cedict.zip','https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.zip','CC-CEDICT · CC BY-SA 4.0')
}
GUARD = threading.Lock()


def definitions(lang, file):
    if lang == 'en-zh':
        with file.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!='2ac11461f52d947aa3809e848533473c3ff538ac36bb97c12077179cae91e321':
                raise ValueError('英汉词典校验未通过')
        with tarfile.open(file) as data:
            csvfile = io.TextIOWrapper(data.extractfile('package/assets/ecdict.csv'),encoding='utf8')
            for row in csv.DictReader(csvfile):
                if row['translation']:
                    yield (row['word'].casefold(), row['phonetic'],row['translation'].replace('\\n','\n'))
    else:
        with zipfile.ZipFile(file) as data:
            if data.getinfo('cedict_ts.u8').file_size>40000000:
                raise ValueError('词典格式不正确')
            for raw in data.open('cedict_ts.u8'):
                m=re.match(r'^(\S+) (\S+) \[([^]]+)\] /(.+)/$',raw.decode('utf8').strip())
                if m:
                    for term in sorted({m[1],m[2]}):
                        yield term,m[3],m[4].replace('/',' · ')


def prepare_dictionary(lang):
    target=BASE/(lang+'.sqlite')
    with GUARD:
        if target.is_file():
            return target
        BASE.mkdir(parents=True,exist_ok=True)
        name,url,_=SOURCES[lang]
        pack=BASE/name
        if not pack.exists():
            with urllib.request.urlopen(url,timeout=65) as f:
                content=f.read(32_000_001)
            if len(content)>32_000_000:
                raise ValueError('词典超出预期大小')
            pack.write_bytes(content)
        temp=target.with_suffix('.building')
        with closing(sqlite3.connect(temp)) as db:
            db.execute('DROP TABLE IF EXISTS terms')
            db.execute('CREATE TABLE terms(word TEXT, pron TEXT, gloss TEXT)')
            db.executemany('INSERT INTO terms VALUES (?,?,?)',definitions(lang,pack))
            db.execute('CREATE INDEX word ON terms(word)')
            db.commit()
        temp.replace(target)
        return target


def short_term(text,lang):
    return bool(re.fullmatch(r'[a-zA-Z][a-zA-Z’\-\' ]{0,54}',text) and len(text.split())<=4
                if lang=='en-zh' else re.fullmatch(r'[\u3400-\u9fff]{1,10}',text))


def lookup(text,lang):
    if not short_term(text,lang):
        return ''
    with closing(sqlite3.connect(prepare_dictionary(lang))) as db:
        rows=db.execute('SELECT pron,gloss FROM terms WHERE word=? LIMIT 5',(text.casefold(),)).fetchall()
    return '\n'.join((f'[{p}]  ' if p else '')+g for p,g in rows)

