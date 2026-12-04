"""Mouse and keyboard help for form fields."""

import tkinter as tk

from ui_theme import BG, INK, LINE, MINT, NAVY, PAPER, TEAL, current_color, motion_enabled, recolor


def rounded_shape(canvas, x, y, width, height, radius, **style):
    right, bottom = x + width, y + height
    r = radius
    return canvas.create_polygon(
        x+r, y, right-r, y, right, y, right, y+r, right, bottom-r,
        right, bottom, right-r, bottom, x+r, bottom, x, bottom,
        x, bottom-r, x, y+r, x, y,
        smooth=True, splinesteps=20, **style,
    )


class HelpIcon(tk.Button):
    def __init__(self, parent, title, explanation):
        super().__init__(parent, text="\u24d8", width=2, font=("Segoe UI Symbol", 13),
                         bg=PAPER, fg=TEAL, activebackground=MINT, activeforeground=INK,
                         relief="flat", borderwidth=0, highlightthickness=1,
                         highlightbackground=PAPER, highlightcolor=TEAL, takefocus=True,
                         cursor="hand2", command=self.toggle)
        self.title = title
        self.explanation = explanation
        self.pending = None
        self.popup = None
        self.animation = None
        self.bind("<Enter>", self.schedule)
        self.bind("<Leave>", self.hide)
        self.bind("<FocusOut>", self.hide)
        self.bind("<Escape>", self.hide)
        self.bind("<Return>", lambda _event: self.toggle())
        self.bind("<Destroy>", self.hide, add="+")
        recolor(self, current_color(self, PAPER) != PAPER)

    def schedule(self, _event=None):
        if self.pending is None and self.popup is None:
            self.pending = self.after(350, self.show)

    def toggle(self):
        if self.popup is not None:
            self.hide()
        else:
            self.show()

    def show(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None
        if self.popup is not None or not self.winfo_viewable():
            return
        popup = tk.Toplevel(self)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.transient(self.winfo_toplevel())
        cutout = "#ff00fa"
        try:
            popup.wm_attributes("-transparentcolor", cutout)
        except tk.TclError:
            cutout = current_color(self, BG)
        popup.configure(bg=cutout)
        canvas = tk.Canvas(popup, bg=cutout, highlightthickness=0, borderwidth=0, takefocus=False)
        canvas.pack()
        paper, ink, accent, tint, border = (current_color(self, color) for color in (PAPER, INK, TEAL, MINT, LINE))
        card = tk.Frame(canvas, bg=paper)
        heading = tk.Frame(card, bg=paper)
        heading.pack(fill="x")
        tk.Label(heading, text="\u24d8", font=("Segoe UI Symbol", 11), bg=tint, fg=accent, padx=4, pady=1).pack(side="left", padx=(0, 7))
        tk.Label(heading, text=self.title, font=("Segoe UI Semibold", 11), bg=paper, fg=accent,
                 wraplength=310, justify="left").pack(anchor="w")
        tk.Label(card, text=self.explanation, font=("Segoe UI", 11), bg=paper, fg=ink,
                 wraplength=330, justify="left").pack(anchor="w", pady=(7, 0))
        popup.update_idletasks()
        body_width, body_height = card.winfo_reqwidth() + 32, card.winfo_reqheight() + 26
        width, height = body_width + 8, body_height + 18
        owner = self.winfo_toplevel()
        edge_x, edge_y = owner.winfo_rootx() + owner.winfo_width(), owner.winfo_rooty() + owner.winfo_height()
        pin_x = self.winfo_rootx() + self.winfo_width() // 2
        x = pin_x - 32
        y = self.winfo_rooty() + self.winfo_height() + 5
        if x + width > edge_x:
            x = max(owner.winfo_rootx() + 4, edge_x - width - 8)
        above = y + height > edge_y
        if above:
            y = self.winfo_rooty() - height - 4
        x = max(owner.winfo_rootx() + 4, x)
        arrow_x = min(body_width - 20, max(20, pin_x - x))
        top = 2 if above else 12
        canvas.configure(width=width, height=height)
        rounded_shape(canvas, 5, top + 5, body_width, body_height, 12, fill=NAVY, outline="")
        rounded_shape(canvas, 1, top, body_width, body_height, 12, fill=paper, outline=border)
        edge = top + body_height if above else top
        tip = edge + 9 if above else edge - 9
        canvas.create_polygon(arrow_x - 7, edge, arrow_x, tip, arrow_x + 7, edge,
                              fill=paper, outline=border)
        canvas.create_line(arrow_x - 6, edge, arrow_x + 6, edge, fill=paper, width=2)
        canvas.create_window(17, top + 12, anchor="nw", window=card)
        self.popup = popup
        if motion_enabled():
            self.animate_popup(x, y, -1 if above else 1)
        else:
            popup.geometry(f"{x:+d}{y:+d}")
        popup.deiconify()
        popup.lift()

    def animate_popup(self, x, y, direction, frame=0):
        self.animation = None
        if self.popup is None:
            return
        distance = round(8 * (1 - frame / 8) ** 2)
        self.popup.geometry(f"{x:+d}{y + direction * distance:+d}")
        if frame < 8:
            self.animation = self.after(17, self.animate_popup, x, y, direction, frame + 1)

    def hide(self, _event=None):
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None
        if self.animation is not None:
            self.after_cancel(self.animation)
            self.animation = None
        if self.popup is not None:
            popup, self.popup = self.popup, None
            if popup.winfo_exists():
                popup.destroy()
