"""Typography, colors and the small illustration in the desktop assistant."""

import ctypes
import math
import tkinter as tk
from ctypes import wintypes


BG = "#f3f6fa"
PAPER = "#ffffff"
INK = "#162844"
MUTED = "#50627a"
LINE = "#dce5ef"
NAVY = "#10233f"
TEAL = "#006c66"
MINT = "#e7f6f2"

DARK_COLORS = {
    BG: "#121a28", PAPER: "#1d293b", INK: "#eaf1fc", MUTED: "#aec0d8",
    LINE: "#3d5069", TEAL: "#77dece", MINT: "#183f3b",
    "#52606d": "#b2c4dc", "#8a4b08": "#ffcc8f", "#9dccbf": "#44877f",
    "#17633a": "#80e3a9",
    "#a32332": "#ff9ba7",
    "#344054": "#c5d5e9", "#172b4d": "#edf5ff", "#d8dee8": "#41546b",
    "#eaf2ff": "#243a55", "#fff0d6": "#4c3824", "#e9f7ef": "#204032",
    "#fde8e7": "#462c39", "#8190a3": "#8496ae",
}


def current_color(widget, value):
    root = widget.nametowidget(".")
    return DARK_COLORS.get(value, value) if getattr(root, "dark_mode", False) else value


def recolor(widget, dark):
    """Recolor hand-drawn panels and native Tk fields without rebuilding forms."""
    colors = DARK_COLORS if dark else {value: key for key, value in DARK_COLORS.items()}
    for key in ("background", "foreground", "highlightbackground", "highlightcolor",
                "activebackground", "activeforeground", "insertbackground", "selectbackground", "selectforeground"):
        try:
            value = str(widget.cget(key)).lower()
            if value in colors:
                widget.configure(**{key: colors[value]})
        except tk.TclError:
            pass
    if isinstance(widget, tk.Canvas):
        for item in widget.find_withtag("theme-fill"):
            color = widget.itemcget(item, "fill").lower()
            if color in colors:
                widget.itemconfigure(item, fill=colors[color])
    for child in widget.winfo_children():
        recolor(child, dark)


def configure_theme(style, dark=False):
    if style.theme_use() != "clam":
        style.theme_use("clam")
    colors = DARK_COLORS if dark else {}
    paper, bg, ink, muted, line, teal, mint = (colors.get(color, color) for color in (PAPER, BG, INK, MUTED, LINE, TEAL, MINT))
    select_bg = "#254d49" if dark else "#d9eee9"
    pressed = "#31554f" if dark else "#d5eee8"
    primary = "#17756b" if dark else TEAL
    style.configure(".", font=("Segoe UI", 11), background=paper, foreground=ink, bordercolor=line,
                    lightcolor=paper, darkcolor=paper, troughcolor=bg)
    style.configure("TFrame", background=paper)
    style.configure("TLabel", background=paper, foreground=ink)
    style.configure("Muted.TLabel", foreground=muted)
    style.configure("TNotebook", background=bg, borderwidth=0, tabmargins=(0, 3, 0, 0))
    style.configure("TNotebook.Tab", padding=(11, 9), font=("Segoe UI Semibold", 11), borderwidth=0, background=bg, foreground=muted)
    style.map("TNotebook.Tab", background=[("selected", paper), ("active", mint)], foreground=[("selected", teal)])
    style.configure("TButton", padding=(12, 7), background=paper, bordercolor=line, lightcolor=paper, darkcolor=paper)
    style.map("TButton", background=[("pressed", pressed), ("active", mint)], foreground=[("disabled", muted)])
    style.configure("Primary.TButton", font=("Segoe UI Semibold", 11), background=primary, foreground="#ffffff", bordercolor=primary, lightcolor=primary, darkcolor=primary)
    style.map("Primary.TButton", background=[("disabled", line), ("pressed", "#004e48"), ("active", "#005a53")],
              foreground=[("disabled", muted), ("!disabled", "#ffffff")])
    ready = "#176b3e"
    style.configure("UpdateAvailable.TButton", font=("Segoe UI Semibold", 11), background=ready, foreground="#ffffff", bordercolor="#51b77d", lightcolor=ready, darkcolor=ready, padding=(12, 7))
    style.map("UpdateAvailable.TButton", background=[("disabled", line), ("pressed", "#0c4c28"), ("active", "#145c36")],
              foreground=[("disabled", muted), ("!disabled", "#ffffff")])
    style.configure("TCombobox", padding=(8, 5), bordercolor=line, background=paper, fieldbackground=paper, foreground=ink, arrowcolor=ink, arrowsize=13, insertcolor=ink)
    style.map("TCombobox", fieldbackground=[("readonly", paper)], selectbackground=[("readonly", paper)],
              selectforeground=[("readonly", ink)])
    style.configure("TEntry", padding=(8, 6), bordercolor=line, fieldbackground=paper, insertcolor=ink, selectbackground=select_bg)
    style.configure("TCheckbutton", indicatorbackground=bg, indicatorforeground=teal, indicatordiameter=14)
    style.map("TCheckbutton", background=[("active", mint)])
    style.configure("Treeview", rowheight=35, background=paper, fieldbackground=paper, bordercolor=line)
    style.configure("Treeview.Heading", font=("Segoe UI Semibold", 11), background=bg, foreground=ink, padding=(8, 8))
    style.map("Treeview", background=[("selected", select_bg)], foreground=[("selected", ink)])
    style.configure("TProgressbar", troughcolor=bg, background=teal, bordercolor=paper, lightcolor=teal, darkcolor=teal)


def motion_enabled():
    try:
        value = ctypes.c_int()
        ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0)
        return bool(ok and value.value)
    except AttributeError:
        return False


def present_window(window):
    """Raise a newly opened window once, without leaving it always on top."""
    window.deiconify()
    window.update_idletasks()
    window.attributes("-topmost", True)
    window.lift()
    try:
        handle = wintypes.HWND(int(str(window.wm_frame()), 0))
        ctypes.windll.user32.SetForegroundWindow(handle)
    except (AttributeError, ValueError):
        pass
    window.focus_force()

    def clear_topmost():
        if window.winfo_exists():
            window.attributes("-topmost", False)

    window.after(180, clear_topmost)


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
