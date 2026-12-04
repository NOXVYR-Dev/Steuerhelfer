"""Typography, colors and the small illustration in the desktop assistant."""

import ctypes
import math
import tkinter as tk


BG = "#f3f6fa"
PAPER = "#ffffff"
INK = "#162844"
MUTED = "#50627a"
LINE = "#dce5ef"
NAVY = "#10233f"
TEAL = "#006c66"
MINT = "#e7f6f2"


def configure_theme(style):
    style.theme_use("clam")
    style.configure(".", font=("Segoe UI", 10), background=PAPER, foreground=INK)
    style.configure("TFrame", background=PAPER)
    style.configure("TLabel", background=PAPER, foreground=INK)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 3, 0, 0))
    style.configure("TNotebook.Tab", padding=(13, 9), font=("Segoe UI Semibold", 10), borderwidth=0, background=BG, foreground=MUTED)
    style.map("TNotebook.Tab", background=[("selected", PAPER), ("active", MINT)], foreground=[("selected", TEAL)])
    style.configure("TButton", padding=(12, 7), background=PAPER, bordercolor=LINE, lightcolor=PAPER, darkcolor=PAPER)
    style.map("TButton", background=[("active", MINT), ("pressed", "#d5eee8")], foreground=[("disabled", "#8190a3")])
    style.configure("Primary.TButton", font=("Segoe UI Semibold", 10), background=TEAL, foreground=PAPER, bordercolor=TEAL, lightcolor=TEAL, darkcolor=TEAL)
    style.map("Primary.TButton", background=[("disabled", LINE), ("pressed", "#004e48"), ("active", "#005a53")],
              foreground=[("disabled", MUTED), ("!disabled", PAPER)])
    style.configure("TCombobox", padding=(8, 5), bordercolor=LINE, fieldbackground=PAPER, foreground=INK, arrowsize=13)
    style.map("TCombobox", fieldbackground=[("readonly", PAPER)], selectbackground=[("readonly", PAPER)],
              selectforeground=[("readonly", INK)])
    style.configure("TEntry", padding=(8, 6), bordercolor=LINE, fieldbackground=PAPER)
    style.configure("Treeview", rowheight=32, background=PAPER, fieldbackground=PAPER, bordercolor=LINE)
    style.configure("Treeview.Heading", font=("Segoe UI Semibold", 10), background=BG, foreground=INK, padding=(8, 8))
    style.map("Treeview", background=[("selected", "#d9eee9")], foreground=[("selected", INK)])
    style.configure("TProgressbar", troughcolor="#e8eef4", background=TEAL, bordercolor=PAPER, lightcolor=TEAL, darkcolor=TEAL)


def motion_enabled():
    try:
        value = ctypes.c_int()
        ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0)
        return bool(ok and value.value)
    except AttributeError:
        return False


class GuideIllustration(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, width=236, height=126, bg=NAVY, highlightthickness=0, takefocus=False)
        self.allow_motion = motion_enabled()
        self.animation = None
        self.bind("<Destroy>", self.cancel, add="+")
        self.paint(0)

    def cancel(self, _event=None):
        if self.animation is not None:
            self.after_cancel(self.animation)
            self.animation = None

    def transition(self):
        self.cancel()
        self.animate(0 if self.allow_motion else 14)

    def animate(self, frame):
        self.animation = None
        self.paint(math.sin(frame / 14 * math.pi) * 7)
        if frame < 14:
            self.animation = self.after(20, self.animate, frame + 1)

    def paint(self, rise):
        self.delete("all")
        self.create_oval(48, 14, 182, 146, outline="#1c3e58", width=2)
        self.create_oval(75, 38, 158, 118, fill="#173955", outline="")
        self.create_rectangle(86, 45, 136, 104, fill="#2b566d", outline="")
        self.create_polygon(97, 27-rise, 132, 27-rise, 148, 43-rise, 148, 95-rise,
                            97, 95-rise, fill="#eff9f7", outline="")
        self.create_polygon(132, 27-rise, 132, 43-rise, 148, 43-rise, fill="#b9ded5", outline="")
        for y, length in ((51, 22), (60, 30), (69, 19)):
            self.create_line(107, y-rise, 107+length, y-rise, fill="#668a9e", width=2, capstyle="round")
        self.create_oval(133, 69-rise, 167, 103-rise, fill="#65dbc6", outline=NAVY, width=3)
        self.create_line(143, 86-rise, 148, 91-rise, 158, 80-rise, fill=NAVY, width=2, capstyle="round", joinstyle="round")
        for x, y, size in ((60, 43, 4), (177, 42, 3), (190, 80, 2), (63, 91, 2)):
            self.create_oval(x-size, y-size, x+size, y+size, fill="#67dcca", outline="")
