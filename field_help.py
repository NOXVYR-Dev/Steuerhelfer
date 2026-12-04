"""Mouse and keyboard help for form fields."""

import tkinter as tk

from ui_theme import INK, LINE, MINT, PAPER, TEAL, current_color, recolor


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
        card = tk.Frame(popup, bg=PAPER, padx=13, pady=10, highlightthickness=1, highlightbackground=LINE)
        card.pack()
        tk.Label(card, text=self.title, font=("Segoe UI Semibold", 11), bg=PAPER, fg=TEAL,
                 wraplength=310, justify="left").pack(anchor="w")
        tk.Label(card, text=self.explanation, font=("Segoe UI", 11), bg=PAPER, fg=INK,
                 wraplength=310, justify="left").pack(anchor="w", pady=(5, 0))
        recolor(popup, current_color(self, PAPER) != PAPER)
        popup.update_idletasks()
        width, height = popup.winfo_reqwidth(), popup.winfo_reqheight()
        owner = self.winfo_toplevel()
        edge_x, edge_y = owner.winfo_rootx() + owner.winfo_width(), owner.winfo_rooty() + owner.winfo_height()
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + 6
        if x + width > edge_x:
            x = max(owner.winfo_rootx() + 4, edge_x - width - 8)
        if y + height > edge_y:
            y = self.winfo_rooty() - height - 6
        popup.geometry(f"{x:+d}{y:+d}")
        self.popup = popup
        popup.deiconify()
        popup.lift()

    def hide(self, _event=None):
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None
        if self.popup is not None:
            popup, self.popup = self.popup, None
            if popup.winfo_exists():
                popup.destroy()
