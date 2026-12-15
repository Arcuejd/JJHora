"""Local Chinese-English translation. Network requests only fetch public model files."""
import hashlib
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from transcript import ROOT, read

BASE = ROOT/'models'/'translate'
DIRECTIONS = {'自动识别':'auto', '中译英':'zh-en', '英译中':'en-zh'}
NAMES = {'zh-en':'中译英','en-zh':'英译中'}
CJK = re.compile(r'[\u3400-\u9fff]')


def direction(text, mode='auto'):
    if mode in NAMES:
        return mode
    return 'zh-en' if len(CJK.findall(text))*3 >= max(1,len(re.findall('[a-zA-Z]',text))) else 'en-zh'


def cache_id(text, lang):
    return hashlib.sha256(('opus-v1|'+lang+'|'+text).encode()).hexdigest()


def package(lang):
    return [x for x in read(ROOT/'translation_models.json') if x[0]==lang]


def fetch(item):
    lang,filename,size,expected = item
    target = BASE/lang/filename
    if target.is_file() and target.stat().st_size == size:
        with target.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest() == expected:
                return
    repo = 'Xenova' if filename.endswith('.onnx') else 'Helsinki-NLP'
    target.parent.mkdir(exist_ok=True,parents=True)
    temp = target.with_suffix(target.suffix+'.partial')
    for host in ('www.modelscope.cn','modelscope.cn'):
        try:
            url=f'https://{host}/models/{repo}/opus-mt-{lang}/resolve/master/{filename}'
            digest = hashlib.sha256()
            with urllib.request.urlopen(url,timeout=75) as data, temp.open('wb') as f:
                while block := data.read(1024*1024):
                    digest.update(block)
                    f.write(block)
            if digest.hexdigest()!=expected:
                raise ValueError('模型文件校验失败')
            temp.replace(target)
            return
        except (OSError,ValueError) as e:
            reason = str(e)
    raise RuntimeError(f'{NAMES[lang]}模型下载失败，请检查网络后重试。\n{reason}')


def prepare(lang):
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch,package(lang)))


def split_at(text):
    mid = len(text)//2
    points = [m.end() for m in re.finditer(r'[\s,;，；、。！？.!?]',text) if mid//2<m.end()<len(text)-mid//2]
    cut = min(points,key=lambda x:abs(x-mid)) if points else mid
    return text[:cut].strip(),text[cut:].strip()


def chunks(text, lang):
    # Whisper output can have pauses represented by spaces only.
    def divide(line):
        if len(line) <= (90 if lang=='zh-en' else 410):
            if line:
                yield line
        else:
            for part in split_at(line):
                yield from divide(part)
    for sentence in re.split(r'(?<=[。！？])\s*|(?<=[.!?])\s+(?=[A-Z"“])|\n+',text):
        yield from divide(sentence.strip())


class Translator:
    def __init__(self,lang):
        import numpy as np
        import onnxruntime as ort
        import sentencepiece as sp
        self.np=np
        self.lang=lang
        prepare(lang)
        folder = BASE/lang
        self.spm=sp.SentencePieceProcessor(model_file=str(folder/'source.spm'))
        self.vocab=read(folder/'vocab.json')
        self.pieces={v:k for k,v in self.vocab.items()}
        opt=ort.SessionOptions()
        opt.intra_op_num_threads=3
        opt.inter_op_num_threads=1
        opt.log_severity_level=3
        def session(name):
            return ort.InferenceSession(str(folder/'onnx'/(name+'_quantized.onnx')),sess_options=opt,
                                        providers=['CPUExecutionProvider'])
        self.encoder=session('encoder_model')
        self.decoder=session('decoder_model_merged')
        self.keys=[v.name for v in self.decoder.get_inputs() if v.name.startswith('past_key_values.')]

    def translate(self,text,stop=lambda:False):
        joiner = ' ' if self.lang=='zh-en' else ''
        return joiner.join(self.sentence(s,stop) for s in chunks(text,self.lang))

    def sentence(self,text,stop,level=0):
        if not re.search('[A-Za-z\u3400-\u9fff]',text):
            return text
        np=self.np
        if self.lang=='zh-en':
            line=re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])','，',text)
        else:
            line=text
        ids=[self.vocab.get(w,1) for w in self.spm.encode(line,out_type=str)]+[0]
        if self.lang=='en-zh':
            ids.insert(0,self.vocab['>>cmn_Hans<<'])
        if len(ids)>480:
            return self.retry(text,stop,level)
        x=np.array([ids],dtype=np.int64)
        mask=np.ones_like(x)
        hidden=self.encoder.run(None,dict(input_ids=x,attention_mask=mask))[0]
        values=dict(encoder_attention_mask=mask,encoder_hidden_states=hidden,
                    input_ids=np.array([[65000]],np.int64), use_cache_branch=np.array([False]))
        values.update({key:np.empty((1,8,0,64),np.float32) for key in self.keys})
        generated=[]
        for step in range(min(480, max(22, 3*len(ids)+10))):
            if stop():
                raise InterruptedError()
            logits,*cache=self.decoder.run(None,values)
            scores=logits[0,-1]
            scores[65000]=-1e9
            tok=int(scores.argmax())
            if tok==0:
                break
            generated.append(tok)
            if len(generated)>=12 and any(generated[-n:]*4==generated[-4*n:] for n in range(1,7)):
                return self.retry(text,stop,level)
            values['input_ids'][0,0]=tok
            values['use_cache_branch'][0]=True
            for key,value in zip(self.keys,cache):
                if step==0 or '.decoder.' in key:
                    values[key]=value
        else:
            return self.retry(text,stop,level)
        output=''.join(self.pieces[i] for i in generated).replace('▁',' ').strip()
        if self.lang=='en-zh':
            output=re.sub(r'(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])','',output)
        return output or text

    def retry(self,text,stop,level):
        if level>=3 or len(text)<10:
            return '〔'+text+'〕'
        return (' ' if self.lang=='zh-en' else '').join(self.sentence(s,stop,level+1) for s in split_at(text))

