"""Non-blocking, paragraph-aligned bilingual transcript reader."""
import itertools
import os
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

from controls import button,label,BG,WHITE,INK,FONT,MUTED,TEAL,NAVY
import hunyuan as hy
from lexicon import lookup, short_term, SOURCES
from transcript import read, save, paragraphs, stamp, jump, DOUYIN, YOUTUBE
from translation import Translator, direction, cache_id, DIRECTIONS, NAMES

JOBS = queue.PriorityQueue()
COUNTER = itertools.count()
WORKER = None


def translate_loop():
    engines = {}
    while True:
        try:
            priority,_,reply,cancel,index,text,lang,context,large = JOBS.get(timeout=300)
        except queue.Empty:
            hy.model.close()
            continue
        try:
            if cancel.is_set():
                continue
            answer = ''
            source = NAMES[lang]+' · 本地翻译'
            if index is None and short_term(text,lang):
                try:
                    answer = lookup(text,lang)
                except Exception:
                    source = NAMES[lang]+' · 词典未就绪，使用本地翻译'
                if answer:
                    source = SOURCES[lang][2]
            if not answer and context is not None:
                hy.model.prefer_cpu=not large
                source=NAMES[lang]+' · '+hy.ENGINE
                answer=hy.model.translate(text,lang,context,cancel.is_set)
            if not answer:
                if lang not in engines:
                    engines[lang] = Translator(lang)
                answer = engines[lang].translate(text,cancel.is_set)
            if not cancel.is_set():
                reply.put((cancel,index,answer,source,None))
        except InterruptedError:
            pass
        except Exception as err:
            reason = ('请先在主窗口的「安装组件」里安装或更新基础组件，再重启声笺。'
                      if isinstance(err,ImportError) else str(err))
            reply.put((cancel,index,'','',reason))
        finally:
            JOBS.task_done()


def enqueue(priority,reply,cancel,index,text,lang,context=None,large=False):
    global WORKER
    if WORKER is None or not WORKER.is_alive():
        WORKER = threading.Thread(target=translate_loop,daemon=True)
        WORKER.start()
    JOBS.put((priority,next(COUNTER),reply,cancel,index,text,lang,context,large))


def export_text(title, url, lines, answers, original=True):
    out=[f'# {title}'] if original else []
    for (a,src),dst in zip(lines,answers):
        if not dst:
            continue
        if original:
            tag = f'[{stamp(a)}]({jump(url,a)})' if url else f'**{stamp(a)}**'
            out.append(f'{tag}　{src}\n\n> {dst}')
        else:
            out.append(dst)
    return '\n\n'.join(out)+'\n'


class Reader:
    def __init__(self,parent,folder,work):
        self.folder,self.work = Path(folder),Path(work)
        doc=read(self.folder/'transcript.json')
        self.title=doc['title']
        self.url=doc.get('url','')
        self.lines=list(paragraphs((s['start'],s['end'],s['text']) for s in doc['segments']))
        self.contexts=[hy.context_for(self.title,self.lines[i-1][1] if i else '')
                       for i in range(len(self.lines))]
        self.use_hy=hy.ready() and ((self.work/'hunyuan.json').exists() or not (self.work/'translation.json').exists())
        self.cache_file=self.work/('hunyuan.json' if self.use_hy else 'translation.json')
        try:
            self.cache=read(self.cache_file)
            if not isinstance(self.cache,dict):
                self.cache={}
        except (OSError,ValueError):
            self.cache={}
        self.events=queue.Queue()
        self.batch=None
        self.lookup_cancel=None
        self.pending=[]
        self.busy_index=None
        self.closed=False
        self.win=w=tk.Toplevel(parent,bg=BG)
        w.title(self.title+'  ·  声笺')
        w.geometry('1010x720')
        w.minsize(905,580)
        w.protocol('WM_DELETE_WINDOW',self.close)
        head=tk.Frame(w,bg=NAVY,padx=20,pady=10)
        head.pack(fill='x')
        button(head,'打开文件夹',lambda:os.startfile(self.folder),dark=True).pack(side='right')
        label(head,'对照阅读',13,WHITE,True).pack(side='left')
        label(head,'  /  '+self.title,10,'#c9daee',anchor='w').pack(side='left',fill='x',expand=True,padx=8)
        bar=tk.Frame(w,bg=WHITE,padx=18,pady=12)
        bar.pack(fill='x')
        self.mode=ttk.Combobox(bar,values=list(DIRECTIONS),state='readonly',width=10,font=(FONT,10))
        self.mode.current(0)
        self.mode.pack(side='left',padx=(0,8))
        self.mode.bind('<<ComboboxSelected>>',self.switch)
        self.engine=ttk.Combobox(bar,values=[hy.QUICK,hy.ENGINE],state='readonly',width=10,font=(FONT,10))
        self.engine.current(int(self.use_hy))
        self.engine.pack(side='left',padx=(0,8))
        self.engine.bind('<<ComboboxSelected>>',self.switch)
        self.full=button(bar,'全文翻译',self.all_or_stop,True)
        self.full.config(disabledforeground='#dafff8')
        self.full.pack(side='left')
        self.clip=button(bar,'翻译选中',self.selected)
        self.clip.pack(side='left',padx=8)
        self.view=ttk.Combobox(bar,values=['中英对照','仅原文','仅译文','逐句字幕'],state='readonly',width=10,font=(FONT,10))
        self.view.current(0)
        self.view.pack(side='left',padx=6)
        self.view.bind('<<ComboboxSelected>>',lambda e:self.render())
        self.export=button(bar,'导出对照',lambda:self.save_as(True))
        self.export.pack(side='right')
        self.only=button(bar,'导出译文',lambda:self.save_as(False))
        self.only.pack(side='right',padx=8)
        sub=tk.Frame(w,bg=BG,padx=20,pady=8)
        sub.pack(fill='x')
        self.status=label(sub,'',9,TEAL,True)
        self.status.pack(side='right')
        label(sub,'点击时间回看视频  ·  双击英文单词或划选文字后按 Ctrl + T 直译',9,MUTED).pack(side='left')
        self.progress=ttk.Progressbar(w,maximum=max(1,len(self.lines)))
        self.progress.pack(fill='x',padx=20,ipady=0)
        self.panel=tk.Frame(w,bg=WHITE,padx=16,pady=10)
        row=tk.Frame(self.panel,bg=WHITE)
        row.pack(fill='x')
        button(row,'收起',self.panel.pack_forget).pack(side='right')
        self.copy=button(row,'复制释义',self.copy_result)
        self.copy.pack(side='right',padx=6)
        self.term=label(row,'',10,TEAL,True,anchor='w')
        self.term.pack(fill='x',expand=True,side='left')
        self.meaning=ScrolledText(self.panel,height=3,wrap='word',font=(FONT,11),bd=0,relief='flat',
                                  bg=WHITE,fg=INK,highlightthickness=0)
        self.meaning.pack(fill='x',pady=(5,0))
        self.area=area=ScrolledText(w,wrap='word',font=(FONT,12),padx=24,pady=14,
                                  relief='flat',bd=0,highlightthickness=0,bg=WHITE,fg=INK,
                                  spacing2=6,spacing3=5,exportselection=False,selectbackground='#bde6df',
                                  selectforeground=INK)
        area.pack(fill='both',expand=True,padx=20,pady=(8,14))
        area.tag_configure('trans',foreground='#006d64',background='#effaf7',spacing1=5,spacing3=7)
        area.tag_configure('time',foreground=MUTED,font=('Consolas',10,'bold'),spacing1=8)
        area.tag_configure('link',foreground=TEAL,font=(FONT,9,'bold'))
        area.tag_configure('quiet',foreground=MUTED,font=(FONT,10))
        area.tag_raise('sel')
        area.bind('<Double-Button-1>',self.double_click)
        area.bind('<Button-3>',self.context)
        w.bind('<Control-t>',lambda e:self.selected())
        w.bind('<Escape>',lambda e:self.panel.pack_forget())
        self.render()
        self.timer=w.after(100,self.poll)

    def values(self):
        return [self.cache.get(key,'') for key in self.keys]

    def update_status(self,hint=''):
        count=sum(bool(x) for x in self.values())
        self.progress['value']=count
        self.status.config(text=(hint+'   ' if hint else '')+f'已译 {count} / {len(self.lines)} 段')
        self.full.config(text='停止翻译' if self.batch else ('继续全文翻译' if count else '全文翻译'),
                         state='normal' if self.batch or count<len(self.lines) else 'disabled')
        if count==len(self.lines) and not self.batch:
            self.full.config(text='全文已译')
        for b in (self.only,self.export):
            b.config(state='normal' if count else 'disabled')

    def switch(self,event=None):
        if self.engine.current() and not hy.ready():
            self.engine.current(int(self.use_hy))
            messagebox.showinfo('混元精译','请先从主窗口「安装组件」中安装混元精译。',parent=self.win)
            return
        self.stop()
        if self.lookup_cancel:
            self.lookup_cancel.set()
        self.panel.pack_forget()
        self.use_hy=bool(self.engine.current())
        self.cache_file=self.work/('hunyuan.json' if self.use_hy else 'translation.json')
        try:
            self.cache=read(self.cache_file)
            if not isinstance(self.cache,dict):
                self.cache={}
        except (OSError,ValueError):
            self.cache={}
        self.render()

    def link(self,tag,callback):
        a=self.area
        a.tag_bind(tag,'<Button-1>',lambda e:callback())
        a.tag_bind(tag,'<Enter>',lambda e:a.configure(cursor='hand2'))
        a.tag_bind(tag,'<Leave>',lambda e:a.configure(cursor='xterm'))

    def render(self):
        a=self.area
        old=a.yview()[0]
        mode=DIRECTIONS[self.mode.get()]
        self.langs=[direction(t,mode) for _,t in self.lines]
        self.keys=[hy.key(t,d,c) if self.use_hy else cache_id(t,d)
                   for (_,t),d,c in zip(self.lines,self.langs,self.contexts)]
        a.config(state='normal')
        a.delete('1.0','end')
        view=self.view.current()
        if view==3:
            a.insert('end',(self.folder/'transcript.srt').read_text(encoding='utf8'))
        else:
            for i,(time,text) in enumerate(self.lines):
                a.insert('end',stamp(time),('time','control',f'time{i}'))
                if self.url.startswith(('https://www.bilibili.com/video/', YOUTUBE, DOUYIN)):
                    self.link(f'time{i}',lambda t=time:webbrowser.open(jump(self.url,t)))
                a.insert('end','    ','control')
                self.link(f'go{i}',lambda n=i:self.one(n))
                a.insert('end','翻译本段',('link','control',f'go{i}'))
                a.insert('end','\n','control')
                if view!=2:
                    a.insert('end',text+'\n','source')
                a.mark_set(f'm{i}','end-1c')
                a.mark_gravity(f'm{i}','left')
                a.insert('end','\n')
                self.paint(i)
        a.config(state='disabled')
        a.yview_moveto(old)
        self.update_status()

    def paint(self,i):
        a=self.area
        view=self.view.current()
        if view==3:
            return
        answer=self.cache.get(self.keys[i],'')
        active=i==self.busy_index
        x,y=a.tag_ranges(f'go{i}')
        a.delete(x,y)
        name='翻译中…' if active else ('查看译文' if view==1 else '复制译文') if answer else '翻译本段'
        a.insert(x,name,('link','control',f'go{i}'))
        m=f'm{i}'
        a.delete(m,m+' lineend')
        if view!=1 and answer:
            a.insert(m,answer.replace('\n',' '),'trans')
        elif view==2:
            a.insert(m,'等待翻译…' if active else '尚未翻译','quiet')

    def repaint(self,i):
        self.area.config(state='normal')
        self.paint(i)
        self.area.config(state='disabled')

    def one(self,i):
        answer=self.cache.get(self.keys[i])
        if answer and self.view.current()==1:
            self.view.current(0)
            self.render()
            self.area.see(f'm{i}')
            return
        if answer:
            self.win.clipboard_clear()
            self.win.clipboard_append(answer)
            self.update_status('译文已复制')
            return
        if self.batch:
            if i!=self.busy_index:
                if i in self.pending:
                    self.pending.remove(i)
                self.pending.insert(0,i)
                self.update_status('将优先翻译此段')
            return
        self.begin([i])

    def all_or_stop(self):
        if self.batch:
            self.stop()
        else:
            self.begin([i for i,x in enumerate(self.values()) if not x])

    def begin(self,indices):
        if self.view.current() in (1,3):
            self.view.current(0)
            self.render()
        self.large=len(indices)>=60
        self.pending=indices
        self.batch=threading.Event()
        self.next_item()

    def next_item(self):
        while self.pending:
            i=self.pending.pop(0)
            if self.keys[i] in self.cache:
                continue
            self.busy_index=i
            self.repaint(i)
            lang=self.langs[i]
            hint=f'第 {i+1} 段 · '+NAMES[lang]
            if self.use_hy:
                if hy.model.loaded:
                    hint=hy.model.device+' · '+hint
                else:
                    hint='混元启动中，首次约 1–2 分钟' if self.large else '正在加载混元…'
            self.update_status(hint)
            enqueue(1,self.events,self.batch,i,self.lines[i][1],lang,self.contexts[i] if self.use_hy else None,self.large)
            return
        self.batch=None
        self.update_status('已保存')

    def stop(self):
        if self.batch:
            self.batch.set()
            self.batch=None
            self.pending=[]
            old=self.busy_index
            self.busy_index=None
            if old is not None:
                self.repaint(old)
            self.update_status('已停止')

    def double_click(self,event):
        import re
        a=self.area
        idx=a.index(f'@{event.x},{event.y}')
        if 'control' in a.tag_names(idx):
            return 'break'
        line,col=map(int,idx.split('.'))
        for m in re.finditer(r"[A-Za-z]+(?:[-'’][A-Za-z]+)*",a.get(f'{line}.0',f'{line}.end')):
            if m.start()<=col<m.end():
                a.tag_remove('sel','1.0','end')
                a.tag_add('sel',f'{line}.{m.start()}',f'{line}.{m.end()}')
                self.selected()
                return 'break'

    def context(self,event):
        if not self.area.tag_ranges('sel'):
            return
        menu=tk.Menu(self.win,tearoff=False)
        menu.add_command(label='翻译选中内容    Ctrl+T',command=self.selected)
        menu.add_command(label='复制',command=lambda:self.area.event_generate('<<Copy>>'))
        menu.tk_popup(event.x_root,event.y_root)

    def selected(self):
        a=self.area
        if not a.tag_ranges('sel'):
            self.update_status('请先用鼠标选中文字')
            return
        x,y=a.tag_ranges('sel')
        # Strip timestamps and action labels from multi-paragraph selections.
        fragments=[]
        for kind,val,idx in a.dump(x,y,text=True):
            if 'control' not in a.tag_names(idx) and 'quiet' not in a.tag_names(idx):
                fragments.append(val)
        text=' '.join(''.join(fragments).split())
        if not text or len(text)>2500:
            self.update_status('请选择 1 至 2500 个字符')
            return
        if self.lookup_cancel:
            self.lookup_cancel.set()
        self.lookup_cancel=threading.Event()
        lang=direction(text,DIRECTIONS[self.mode.get()])
        self.query=text
        self.display('正在查询…',NAMES[lang],False)
        context=None
        if self.use_hy:
            index=next((n for n in range(len(self.lines)) if self.area.compare(x,'<',f'm{n}')),0)
            context=self.contexts[index] if self.view.current()!=3 else hy.context_for(self.title)
        enqueue(0,self.events,self.lookup_cancel,None,text,lang,context)

    def display(self,result,source,ready=True):
        self.panel.pack(side='bottom',fill='x',before=self.area.frame,padx=20,pady=(0,12))
        self.term.config(text=source+'   /   '+self.query[:44]+('…' if len(self.query)>44 else ''))
        self.copy.config(state='normal' if ready else 'disabled')
        self.meaning.config(state='normal')
        self.meaning.delete('1.0','end')
        self.meaning.insert('end',result)
        self.meaning.config(state='disabled')

    def copy_result(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(self.meaning.get('1.0','end-1c'))
        self.copy.config(text='已复制')
        self.win.after(950,lambda:self.copy.config(text='复制释义'))

    def poll(self):
        try:
            while not self.events.empty():
                token,i,answer,source,error=self.events.get_nowait()
                if token.is_set():
                    continue
                if i is None:
                    self.display(error or answer,source or '查询失败',not error)
                elif error:
                    self.stop()
                    messagebox.showerror('翻译未完成',error,parent=self.win)
                else:
                    self.cache[self.keys[i]]=answer
                    self.busy_index=None
                    self.repaint(i)
                    try:
                        if self.work.is_dir():
                            save(self.cache_file,self.cache)
                    except OSError as e:
                        self.stop()
                        messagebox.showwarning('缓存写入失败',str(e),parent=self.win)
                        continue
                    self.next_item()
        finally:
            if not self.closed:
                self.timer=self.win.after(100,self.poll)

    def save_as(self,original):
        answers=self.values()
        count=sum(bool(v) for v in answers)
        if count<len(answers) and not messagebox.askokcancel('部分导出',
                f'目前已翻译 {count} / {len(answers)} 段。仅导出已译段落？',parent=self.win):
            return
        ext='.md' if original else '.txt'
        name='bilingual' if original else 'translation'
        path=filedialog.asksaveasfilename(parent=self.win,initialdir=str(self.folder),
            initialfile=name+('-hunyuan-' if self.use_hy else '-')+DIRECTIONS[self.mode.get()]+ext,defaultextension=ext,
            filetypes=[('Markdown' if original else '文本','*'+ext)])
        if not path:
            return
        p=Path(path)
        if p.name.lower().startswith('transcript.') and p.parent.resolve()==self.folder.resolve():
            messagebox.showwarning('请换一个文件名','原始转录文件会保留，请另存译文。',parent=self.win)
            return
        p.write_text(export_text(self.title,self.url,self.lines,answers,original),encoding='utf8')
        self.update_status('已导出 '+str(count)+' 段')

    def close(self):
        self.closed=True
        if self.batch:
            self.batch.set()
        if self.lookup_cancel:
            self.lookup_cancel.set()
        self.win.after_cancel(self.timer)
        self.win.destroy()

