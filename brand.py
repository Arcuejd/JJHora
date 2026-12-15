"""Native Tk brand assets, without external fonts or image dependencies."""
import tkinter as tk
from pathlib import Path
from controls import NAVY, WHITE, TEAL, MUTED, label, button

NAME = 'JJHora'
VERSION = '0.5.0'
ORIGIN = 'Jett · Jovial · Hora'
MOTTO = 'Less time. More insight.'
MOTTO_ZH = '节省时间，收获洞见。'
ASSETS = Path(__file__).resolve().parent / 'assets'


def set_icons(root):
    try:
        root.brand_icons = [tk.PhotoImage(master=root, file=str(ASSETS/f'icon-{n}.png'))
                            for n in (32, 16, 64, 128, 256)]
        root.iconphoto(True, *root.brand_icons)
    except tk.TclError:
        # Older installations may have been updated without the assets folder.
        pass


def logo(parent, compact=False, command=None):
    args = dict(bg=NAVY, borderwidth=0, highlightthickness=0, padx=0, pady=0)
    if command:
        widget = tk.Button(parent, command=command, activebackground=NAVY,
                           relief='flat', cursor='hand2', **args)
    else:
        widget = tk.Label(parent, **args)
    try:
        name = 'jjhora-mark.png' if compact else 'jjhora-header.png'
        widget.image = tk.PhotoImage(master=widget, file=str(ASSETS/name))
        widget.configure(image=widget.image)
    except tk.TclError:
        widget.configure(text=NAME, fg=WHITE, font=('Segoe UI', 16, 'bold'))
    return widget


def about(root):
    win = getattr(root, 'about_jjhora', None)
    if win and win.winfo_exists():
        win.lift()
        return win
    root.about_jjhora = win = tk.Toplevel(root, bg=WHITE)
    win.title('关于 ' + NAME)
    win.resizable(False, False)
    win.transient(root)
    hero = tk.Frame(win, bg=NAVY, padx=100, pady=30)
    hero.pack(fill='x')
    logo(hero).pack()
    label(hero, ORIGIN, 11, '#A5C9D5').pack(pady=(10,0))
    label(win, MOTTO, 15, NAVY, True).pack(pady=(24,3))
    label(win, MOTTO_ZH, 11, TEAL).pack()
    label(win, f'视频转录与双语阅读     /     v{VERSION}', 9, MUTED).pack(pady=(16,18))
    button(win, '返回', win.destroy).pack(pady=(0,22))
    win.bind('<Escape>', lambda e: win.destroy())
    win.update_idletasks()
    x = max(0, root.winfo_rootx()+(root.winfo_width()-win.winfo_reqwidth())//2)
    y = max(0, root.winfo_rooty()+(root.winfo_height()-win.winfo_reqheight())//2)
    win.geometry(f'+{x}+{y}')
    return win
