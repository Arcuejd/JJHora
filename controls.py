import tkinter as tk

NAVY = '#142741'
BG = '#f1f5f9'
TEAL = '#00796e'
INK = '#162c43'
MUTED = '#516780'
WHITE = '#ffffff'
LIGHT = '#e6eff5'
FONT = 'Microsoft YaHei UI'


def label(parent, text, size=10, color=INK, bold=False, **kw):
    return tk.Label(parent, text=text, font=(FONT,size,'bold' if bold else 'normal'),
                    bg=parent['bg'], fg=color, **kw)


def button(parent, text, fn, primary=False, dark=False):
    return tk.Button(parent, text=text, command=fn, relief='flat', bd=0,
           font=(FONT,10,'bold' if primary else 'normal'), padx=15, pady=7,
           cursor='hand2', fg=WHITE if primary or dark else INK, disabledforeground='#91a5b8',
           activebackground='#08675e' if primary else '#d9e7f2',
           activeforeground=WHITE if primary else INK,
           bg=TEAL if primary else '#284360' if dark else LIGHT)


