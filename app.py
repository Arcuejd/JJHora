"""Windows desktop client. Only the standard library is required to launch."""
import os
import brand
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from transcript import ROOT
from tasks import DATA, Tasks, VENV

from controls import Timeline, NAVY, BG, TEAL, INK, MUTED, WHITE, LIGHT, FONT, label, button
from reader import Reader

LANG = {'自动检测':'auto', '中文':'zh', '英语':'en'}

class Window:
    def __init__(self, root):
        self.root = root
        self.tasks = Tasks()
        self.files = []
        self.setup = None
        self.readers = {}
        root.title(brand.NAME + '  ·  视频转录与双语阅读')
        brand.set_icons(root)
        root.bind('<F1>',lambda event:brand.about(root))
        root.geometry('1040x728')
        root.minsize(920,660)
        root.configure(bg=BG)
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.report_callback_exception = self.show_error
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('Treeview', font=(FONT,10), foreground=INK, rowheight=42,
                        fieldbackground=WHITE, borderwidth=0, background=WHITE,
                        bordercolor=WHITE, lightcolor=WHITE, darkcolor=WHITE, relief='flat')
        style.configure('Treeview.Heading', font=(FONT,9,'bold'), background='#F7FAFC',
                        foreground=MUTED, padding=(6,8), relief='flat')
        style.map('Treeview', background=[('selected','#DDF5F2')], foreground=[('selected','#065D59')])
        style.configure('TCombobox', padding=6, bordercolor='#CCD9E4', arrowsize=13,
                        lightcolor=WHITE, darkcolor=WHITE, background=WHITE, arrowcolor=MUTED)
        style.map('TCombobox', fieldbackground=[('readonly',WHITE)], foreground=[('readonly',INK)])
        style.configure('Vertical.TScrollbar', troughcolor='#F7FAFC', background='#DCE7EF',
                        bordercolor=WHITE, arrowcolor=MUTED, lightcolor=WHITE, darkcolor=WHITE,
                        gripcount=0, arrowsize=11)
        top = tk.Frame(root, bg=NAVY)
        top.pack(fill='x')
        brand.logo(top,command=lambda:brand.about(root)).pack(side='left',padx=(25,19),pady=14)
        tk.Frame(top, width=1, height=24, bg='#34516B').pack(side='left')
        label(top,brand.MOTTO,10,'#C7D7E8').pack(side='left',padx=17)
        button(top,'安装组件',self.open_setup,dark=True).pack(side='right',padx=(8,26))
        button(top,'打开输出目录',self.output,dark=True).pack(side='right')
        self.health = label(top,'',9,'#88e3ce')
        self.health.pack(side='right',padx=15)
        self.check()
        body = tk.Frame(root,bg=BG)
        body.pack(fill='both', expand=True, padx=26, pady=(20,16))
        card = tk.Frame(body,bg=WHITE,padx=22,pady=17)
        card.pack(fill='x')
        titlebar = tk.Frame(card,bg=WHITE)
        titlebar.pack(fill='x')
        label(titlebar,'新建转录',14,INK,True).pack(side='left')
        label(titlebar,'B 站    /    抖音    /    YouTube    /    本地文件',10,MUTED).pack(side='right')
        label(card,'粘贴视频链接、BV 号或抖音分享文案，也可批量选择本地音视频和字幕。',10,MUTED).pack(anchor='w',pady=(3,12))
        row = tk.Frame(card,bg=WHITE)
        row.pack(fill='x')
        self.add_button = button(row,'开始转换',self.submit,True)
        self.add_button.pack(side='right',padx=(10,0))
        button(row,'选择文件',self.choose).pack(side='right',padx=(10,0))
        edge = tk.Frame(row,bg='#c3d2df',padx=1,pady=1)
        edge.pack(fill='both',expand=True)
        edge.configure(bg=WHITE, highlightthickness=1, highlightcolor=TEAL,highlightbackground='#BECEDB',padx=10)
        self.entry = tk.Entry(edge,relief='flat',bd=0,bg=WHITE,fg=INK,font=(FONT,11),
                              insertbackground=TEAL,highlightthickness=0)
        self.entry.pack(fill='both',expand=True,padx=1,pady=1,ipadx=6)
        self.entry.bind('<Return>',lambda e:self.submit())
        self.entry.bind('<FocusIn>',lambda e:edge.config(highlightbackground=TEAL))
        self.entry.bind('<FocusOut>',lambda e:edge.config(highlightbackground='#BECEDB'))
        self.entry.focus_set()
        opts = tk.Frame(card,bg=WHITE)
        opts.pack(fill='x',pady=(16,0))
        def combo(title, values, width):
            label(opts,title,9,MUTED).pack(side='left',padx=(0,6))
            box = ttk.Combobox(opts,values=values,state='readonly',width=width,font=(FONT,10))
            box.current(0)
            box.pack(side='left',padx=(0,18))
            return box
        self.mode = combo('方式',['字幕优先','强制语音识别'],12)
        self.lang = combo('语言',list(LANG),9)
        self.model = combo('模型',['small','base','tiny','medium'],9)
        self.device = combo('设备',['自动 GPU / CPU','仅 CPU'],15)
        mid = tk.Frame(body,bg=BG)
        mid.pack(fill='x',pady=(15,8))
        label(mid,'任务记录',13,INK,True).pack(side='left')
        self.count = label(mid,'',9,MUTED)
        self.count.pack(side='left',padx=12)
        self.remove = button(mid,'删除…',self.delete_selected)
        self.remove.config(fg='#ac352e',bg='#fbe7e5',activebackground='#fad4d0',pady=4)
        self.remove.pack(side='right',padx=(10,0))
        label(mid,'双击阅读 / 翻译 · Ctrl / Shift 多选',9,MUTED).pack(side='right')
        history = tk.Frame(body,bg=WHITE)
        history.pack(fill='both',expand=True)
        self.tree = tree = ttk.Treeview(history,columns=('name','time','state','pct'),
                                        show='headings',selectmode='extended',height=4)
        for k, title, w in [('name','视频 / 文件',410),('time','添加时间',145),('state','状态',100),('pct','进度',85)]:
            tree.heading(k,text=title,anchor='w')
            tree.column(k,width=w,stretch=(k=='name'),anchor='w')
        scrollbar = ttk.Scrollbar(history,command=tree.yview)
        scrollbar.pack(side='right',fill='y')
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(fill='both',expand=True)
        self.empty = label(history,'暂无转录任务    ·    完成后将导出 TXT、Markdown、SRT 和 JSON',10,MUTED)
        tree.tag_configure('已完成',foreground=INK)
        tree.tag_configure('失败',foreground='#b84b39')
        tree.bind('<<TreeviewSelect>>',lambda e:self.details())
        tree.bind('<Double-1>',lambda e:self.preview())
        tree.bind('<Delete>',lambda e:self.delete_selected())
        footer = tk.Frame(body,bg=WHITE,padx=18,pady=13)
        footer.pack(fill='x',pady=(2,0))
        self.progress = Timeline(footer,100)
        self.progress.pack(fill='x')
        lower = tk.Frame(footer,bg=WHITE)
        lower.pack(fill='x',pady=(9,0))
        self.open = button(lower,'打开文件夹',self.folder)
        self.open.pack(side='right')
        self.action = button(lower,'暂停',self.toggle)
        self.action.pack(side='right',padx=8)
        self.view = button(lower,'查看详情',self.preview,True)
        self.view.pack(side='right')
        self.note = label(lower,'',9,MUTED,anchor='w',justify='left',wraplength=490)
        self.note.pack(side='left',fill='x',expand=True)
        self.refresh()
        self.root.after(150,self.tick)

    def show_error(self, typ, err, tb):
        with (DATA/'app.log').open('a',encoding='utf-8') as log:
            traceback.print_exception(typ,err,tb,file=log)
        messagebox.showerror('操作失败',str(err),parent=self.root)

    def check(self):
        site = VENV.parents[1]/'Lib/site-packages'
        self.ready = all((site / d).is_dir() for d in ('yt_dlp','faster_whisper','imageio_ffmpeg'))
        self.health.config(text='本地转录组件已安装' if self.ready else '字幕可用 · 语音组件待安装')

    def choose(self):
        files = filedialog.askopenfilenames(title='选择音视频或字幕',filetypes=[
            ('音视频与字幕','*.mp4 *.mkv *.webm *.flv *.mov *.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus *.srt *.vtt *.json *.bcc'),
            ('所有文件','*.*')])
        if files:
            self.files = list(files)
            self.entry.delete(0,'end')
            self.entry.insert(0, self.files[0] if len(files)==1 else f'已选择 {len(files)} 个文件')

    def submit(self):
        text = self.entry.get().strip()
        sources = self.files if self.files and text==f'已选择 {len(self.files)} 个文件' else [text]
        try:
            for item in sources:
                key = self.tasks.add(item,LANG[self.lang.get()],self.model.get(),
                                     bool(self.mode.current()),bool(self.device.current()))
        except (OSError,ValueError) as err:
            messagebox.showwarning('检查输入',str(err))
            return
        self.files = []
        self.entry.delete(0,'end')
        self.refresh(key)

    def current(self):
        selected = self.tree.selection()
        return self.tasks.row(selected[0]) if len(selected)==1 else None

    def refresh(self, key=None):
        rows = self.tasks.rows()
        stale = set(self.tree.get_children()) - {r['id'] for r in rows}
        if stale:
            self.tree.delete(*stale)
        for index, r in enumerate(rows):
            k = r['id']
            values = (r['title'],f'{k[4:6]}-{k[6:8]}  {k[9:11]}:{k[11:13]}:{k[13:15]}',
                      r['state'],f"{r['progress']:.0f}%")
            if self.tree.exists(k):
                self.tree.item(k,values=values,tags=(r['state'],))
            else:
                self.tree.insert('',index,iid=k,values=values,tags=(r['state'],))
        if rows:
            self.empty.place_forget()
            if key or not self.tree.selection():
                key = key or rows[0]['id']
                self.tree.selection_set(key)
                self.tree.see(key)
        else:
            self.empty.place(relx=.5,rely=.62,anchor='center')
        pending = sum(r['state'] in ('等待中','处理中') for r in rows)
        self.count.config(text=f'共 {len(rows)} 项   ·   队列中 {pending} 项')
        self.details()

    def details(self):
        row = self.current()
        selected = self.tree.selection()
        self.remove.config(state='normal' if selected else 'disabled',
                           text=f'删除所选 ({len(selected)})' if len(selected)>1 else '删除…')
        state = row['state'] if row else ''
        done = state=='已完成'
        for btn in (self.action,self.open,self.view):
            btn.config(state='normal' if row else 'disabled')
        self.view.config(text='中英对照' if done else '查看详情',bg=TEAL if done else LIGHT,fg=WHITE if done else INK,
                         activebackground='#08675e' if done else '#d9e7f2',activeforeground=WHITE if done else INK)
        self.action.config(text={'已完成':'复制全文','已暂停':'继续','失败':'重试'}.get(state,'暂停'))
        if self.needs_install(row):
            self.action.config(text='安装并重试')
        self.progress.set(row['progress'] if row else 0)
        detail = (row['detail'] or '等待处理') if row else '本地处理，原始音视频不会上传到语音识别服务。'
        if len(selected)>1:
            detail = f'已选 {len(selected)} 项，可批量删除。单击一条记录可查看详情。'
        self.note.config(text=detail[:56]+('…' if len(detail)>56 else ''),fg='#b84b39' if state=='失败' else MUTED)

    def delete_selected(self):
        keys = self.tree.selection()
        if not keys:
            return
        try:
            self.tasks.deletion_plan(keys,'record')
        except ValueError as err:
            messagebox.showinfo('无法删除',str(err),parent=self.root)
            return
        win = tk.Toplevel(self.root,bg=WHITE,padx=22,pady=18)
        win.title('删除任务')
        win.transient(self.root)
        win.resizable(False,False)
        label(win,f'删除 {len(keys)} 条任务记录',14,INK,True).pack(anchor='w')
        items = tk.Listbox(win, height=min(4,len(keys)), width=59, font=(FONT,10),
                           bg=BG,fg=MUTED,bd=0,highlightthickness=0,exportselection=False)
        for key in keys:
            row = self.tasks.row(key)
            items.insert('end', f"  {key[4:6]}-{key[6:8]}  {key[9:11]}:{key[11:13]}:{key[13:15]}    {row['title']}")
        items.pack(fill='x',pady=12)
        mode = tk.StringVar(win,'record')
        approved = []
        note = label(win,'',9,MUTED,justify='left',wraplength=470,anchor='w',height=3)
        actions = tk.Frame(win,bg=WHITE)
        def confirm():
            try:
                self.tasks.delete(keys,mode.get(),approved)
            except (OSError, ValueError) as err:
                messagebox.showerror('删除未完成',f'{err}\n记录仍保留，请检查任务文件后重试。',parent=win)
                win.destroy()
                return
            for key in keys:
                reader=self.readers.pop(key,None)
                if reader and not reader.closed:
                    reader.close()
            win.destroy()
            self.refresh()
        accept = button(actions,'移除记录',confirm)
        accept.config(bg='#ac352e',fg=WHITE,activebackground='#90251f',activeforeground=WHITE)
        accept.pack(side='right')
        cancel = button(actions,'取消',win.destroy)
        cancel.pack(side='right',padx=10)
        def changed():
            nonlocal approved
            try:
                approved = self.tasks.deletion_plan(keys,mode.get())
            except (ValueError, OSError) as err:
                note.config(text=str(err),fg='#ac352e')
                accept.config(state='disabled')
                return
            accept.config(state='normal',text='确认永久删除' if approved else '移除记录')
            if approved:
                size = sum(f[1] for f in approved)
                amount = f'{size/1024:.1f} KB' if size<1048576 else f'{size/1048576:.1f} MB'
                note.config(text=f'将永久删除 {len(approved)} 个文件（{amount}），不经过回收站。\n保留原始音视频、导入的字幕和其他文件。',fg='#ac352e')
            else:
                note.config(text='只移除任务记录，所有文件保留。移除后无法从任务列表继续该任务。',fg=MUTED)
        for value,title in [('record','仅移除记录，保留所有文件'),
                            ('cache','移除记录并删除任务缓存，保留导出文件'),
                            ('all','移除记录并删除任务缓存和导出文件（TXT、MD、SRT、JSON）')]:
            tk.Radiobutton(win,text=title,variable=mode,value=value,command=changed,
                           font=(FONT,10),bg=WHITE,fg=INK,activebackground=WHITE,
                           anchor='w',pady=4).pack(fill='x')
        note.pack(fill='x',pady=(7,6))
        actions.pack(fill='x')
        win.bind('<Escape>',lambda e:win.destroy())
        changed()
        win.update_idletasks()
        x = self.root.winfo_rootx()+(self.root.winfo_width()-win.winfo_width())//2
        y = self.root.winfo_rooty()+(self.root.winfo_height()-win.winfo_height())//2
        win.geometry(f'+{max(x,0)}+{max(y,0)}')
        win.grab_set()
        cancel.focus_set()

    def needs_install(self, row):
        return bool(row and row['state']=='失败' and not self.ready and
                    any(key in row['detail'] for key in ('组件','yt-dlp','FFmpeg')))

    def toggle(self):
        row = self.current()
        if not row:
            return
        if self.needs_install(row):
            self.open_setup()
            self.install(False, repair_key=row['id'])
            return
        if row['state']=='已完成':
            text = (Path(row['output'])/'transcript.txt').read_text(encoding='utf-8')
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.note.config(text='全文已复制到剪贴板')
        elif row['state'] in ('失败','已暂停'):
            self.tasks.update(row['id'],state='等待中',detail='等待继续')
        else:
            self.tasks.pause(row['id'])
        if row['state']!='已完成':
            self.refresh()

    def output(self):
        folder = ROOT/'output'
        folder.mkdir(exist_ok=True)
        os.startfile(folder)

    def folder(self):
        row = self.current()
        if row:
            os.startfile(row['output'] or DATA/row['id'])

    def preview(self):
        r = self.current()
        if not r:
            return
        if r['output'] and (Path(r['output'])/'transcript.json').is_file():
            key=r['id']
            previous=self.readers.get(key)
            if previous and not previous.closed:
                previous.win.deiconify()
                previous.win.lift()
                return
            self.readers[key]=Reader(self.root,r['output'],DATA/key)
            return
        win = tk.Toplevel(self.root,bg=BG)
        win.title(r['title'])
        win.geometry('800x620')
        bar = tk.Frame(win,bg=BG)
        bar.pack(fill='x',padx=16,pady=14)
        label(bar,r['state'],11,TEAL,True).pack(side='left')
        from tkinter.scrolledtext import ScrolledText
        area = ScrolledText(win,wrap='word',font=(FONT,11),padx=22,pady=18,relief='flat',
                            fg=INK,spacing2=5,spacing3=6)
        area.pack(fill='both',expand=True,padx=16,pady=(0,16))
        def show(text):
            area.config(state='normal')
            area.delete('1.0','end')
            area.insert('end',text)
            area.config(state='disabled')
        if r['output']:
            path=Path(r['output'])/'transcript.txt'
            show(path.read_text(encoding='utf-8') if path.exists() else '导出文件已移走。请重新转录后使用翻译功能。')
        else:
            job = self.tasks.spec(r['id'])
            if not job:
                show(f"{r['title']}\n\n{r['detail']}\n\n找不到原任务信息，请重新添加视频。")
                return
            show(f"{r['title']}\n{job['source']}\n\n{r['detail']}\n\n模型　{job['model']}    语言　{job['language']}\n\n任务记录　{DATA/r['id']}")

    def open_setup(self):
        if self.setup and self.setup.winfo_exists():
            self.setup.lift()
            return
        self.setup = win = tk.Toplevel(self.root,bg=WHITE,padx=25,pady=20)
        win.title('本地转录环境')
        win.geometry('570x575')
        label(win,'安装转录组件',14,INK,True).pack(anchor='w')
        label(win,'只安装到本项目目录。请先安装基础组件，GPU 加速可选。',10,MUTED).pack(anchor='w',pady=(8,12))
        label(win,'基础组件包含 yt-dlp、FFmpeg 和 Faster-Whisper。\n首次识别时下载所选模型，small 约 500 MB。',10,INK,justify='left').pack(anchor='w')
        actions = tk.Frame(win,bg=WHITE)
        actions.pack(fill='x',pady=10)
        button(actions,'安装 / 更新基础组件',lambda:self.install(False),True).pack(side='left')
        size = self.model.get()
        button(actions,'预下载并检查 '+size,lambda:self.install(False,size)).pack(side='left',padx=10)
        label(win,'抖音使用独立的临时浏览器读取公开播放页。',10,INK).pack(anchor='w')
        button(win,'安装 / 更新抖音支持',lambda:self.install(False,'douyin')).pack(anchor='w',pady=(6,10))
        label(win,'GTX 1650 可选装 CUDA 12 运行库，需额外下载约 1 GB。\n自动模式下，GPU 不可用时会尝试 CPU。',10,INK,justify='left').pack(anchor='w')
        button(win,'安装 GPU 加速',lambda:self.install(True)).pack(anchor='w',pady=10)
        label(win,'混元 1.8B 精译 · 约 1.4 GB，建议先装 GPU 加速。',10,INK).pack(anchor='w')
        button(win,'安装 / 校验混元精译',lambda:self.install(False,'hunyuan')).pack(anchor='w',pady=(6,10))
        self.install_note = label(win,self.tasks.last_install or '安装期间请保持联网，完成后可直接重试原任务。',9,MUTED,wraplength=510,justify='left')
        self.install_note.pack(anchor='w')

    def install(self, gpu, model=None, repair_key=None):
        if self.tasks.proc:
            messagebox.showinfo('正在处理','请先暂停当前任务，或等待安装完成。',parent=self.setup)
            return
        if (gpu or model) and not self.ready:
            messagebox.showinfo('安装顺序','请先安装基础组件。',parent=self.setup)
            return
        self.tasks.install(gpu, model, repair_key)
        self.install_note.config(text=self.tasks.last_install)

    def tick(self):
        try:
            if self.tasks.tick():
                self.refresh()
                if self.setup and self.setup.winfo_exists():
                    self.install_note.config(text=self.tasks.last_install)
                if self.tasks.last_install and not self.tasks.installing:
                    self.check()
        finally:
            self.root.after(180,self.tick)

    def close(self):
        if self.tasks.installing:
            if self.setup and self.setup.winfo_exists():
                self.setup.lift()
            messagebox.showinfo('正在安装','请等待组件安装结束后关闭。')
            return
        if self.tasks.active:
            self.tasks.pause(self.tasks.active)
        for reader in self.readers.values():
            if not reader.closed:
                reader.close()
        self.tasks.db.close()
        self.root.destroy()


def main():
    os.chdir(ROOT)
    DATA.mkdir(exist_ok=True)
    import msvcrt
    with (DATA/'instance.lock').open('a+b') as lock:
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            messagebox.showinfo(brand.NAME,'应用已在运行，请在任务栏中打开。')
            return
        root = tk.Tk()
        Window(root)
        root.mainloop()


if __name__=='__main__':
    try:
        main()
    except Exception:
        (ROOT/'startup.log').write_text(traceback.format_exc(),encoding='utf-8')
        messagebox.showerror('启动失败','请查看项目目录内的 startup.log。')

