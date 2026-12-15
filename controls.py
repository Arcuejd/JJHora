import tkinter as tk
import sys

NAVY = '#0B1C32'
BG = '#EDF3F8'
TEAL = '#007D75'
INK = '#10253C'
MUTED = '#52697E'
WHITE = '#ffffff'
LIGHT = '#E9F0F6'
FONT = 'Microsoft YaHei UI' if sys.platform == 'win32' else 'Noto Sans CJK SC'


def label(parent, text, size=10, color=INK, bold=False, **kw):
    return tk.Label(parent, text=text, font=(FONT,size,'bold' if bold else 'normal'),
                    bg=parent['bg'], fg=color, **kw)


def button(parent, text, fn, primary=False, dark=False):
    return tk.Button(parent, text=text, command=fn, relief='flat', bd=0, highlightthickness=0,
           font=(FONT,10,'bold' if primary else 'normal'), padx=15, pady=7,
           cursor='hand2', fg=WHITE if primary or dark else INK, disabledforeground='#91a5b8',
           activebackground='#08675e' if primary else '#d9e7f2',
           activeforeground=WHITE if primary else INK,
           bg=TEAL if primary else '#1C354E' if dark else LIGHT)



class Timeline(tk.Frame):
    """Compact, scalable progress strip shared by both workspaces."""
    def __init__(self, parent, maximum):
        super().__init__(parent, bg='#D9E5ED', height=4, bd=0)
        self.maximum = maximum
        self.fill = tk.Frame(self, bg='#12AC9D', bd=0)

    def set(self, value):
        fraction = min(1, max(0, value / self.maximum))
        if fraction:
            self.fill.place(x=0,y=0,relwidth=fraction,relheight=1)
        else:
            self.fill.place_forget()
