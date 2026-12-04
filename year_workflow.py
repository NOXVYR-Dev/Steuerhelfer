"""A local dashboard for preparing, submitting and closing a tax year."""

import tkinter as tk
import webbrowser
from tkinter import ttk
from bookings_report import open_bookings_report
from number_check import open_number_check

from tax_guide import YEARS, has_two_people
from ui_theme import BG, INK, LINE, MINT, MUTED, TEAL, current_color


class YearWorkflow(ttk.Frame):
    def __init__(self, parent, connection, guide, navigate):
        super().__init__(parent, padding=(22, 16))
        self.conn = connection
        self.guide = guide
        self.navigate = navigate
        self.conn.execute("""CREATE TABLE IF NOT EXISTS year_milestones (
            year TEXT PRIMARY KEY, submitted INTEGER NOT NULL, notice_reviewed INTEGER NOT NULL)""")
        self.conn.commit()
        top = ttk.Frame(self)
        top.pack(fill="x")
        self.heading = ttk.Label(top, font=("Segoe UI Semibold", 21))
        self.heading.pack(side="left")
        self.year = tk.StringVar(value=guide.active_year)
        picker = ttk.Combobox(top, state="readonly", values=YEARS, textvariable=self.year, width=8)
        picker.pack(side="right")
        picker.bind("<<ComboboxSelected>>", self.change_year)
        ttk.Label(top, text="Steuerjahr").pack(side="right", padx=8)
        ttk.Label(self, text="Von den ersten Belegen bis zur Prüfung des Steuerbescheids.", style="Muted.TLabel").pack(anchor="w", pady=(2, 10))
        self.items = ttk.Frame(self)
        self.items.pack(fill="both", expand=True)
        self.statuses = {}
        self.markers = {}
        for index, (key, title, action, command) in enumerate((
            ("files", "Unterlagen sammeln", "Belegarchiv", lambda: navigate("letters")),
            ("review", "Zahlen und Belege abgleichen", "Belegcheck", guide.open_review),
            ("guide", "Erklärung vorbereiten", "Steuerassistent", lambda: navigate("guide")),
            ("dates", "Voranmeldungen und Zahlungen", "Steuertermine", lambda: navigate("tax_calendar")),
            ("close", "Erklärung abgeben und Bescheid prüfen", "Mein ELSTER", lambda: webbrowser.open("https://www.elster.de/eportal")),
        ), 1):
            row = tk.Frame(self.items, bg=BG, highlightbackground=LINE, highlightthickness=1, padx=11, pady=7)
            row.pack(fill="x", pady=(0, 7))
            marker = tk.Frame(row, bg=LINE, width=4)
            marker.pack(side="left", fill="y", padx=(0, 10))
            self.markers[key] = marker
            number = tk.Canvas(row, bg=BG, width=34, height=34, highlightthickness=0, takefocus=False)
            number.pack(side="left")
            number.create_oval(1, 1, 33, 33, fill=MINT, outline="", tags=("theme-fill",))
            number.create_text(17, 17, text=f"{index:02d}", fill=TEAL, font=("Segoe UI Semibold", 10), tags=("theme-fill",))
            ttk.Button(row, text=action, command=command, width=16,
                       style="Primary.TButton" if key == "guide" else "TButton").pack(side="right")
            if key == "review":
                ttk.Button(row, text="Zahlencheck", command=self.check_numbers).pack(side="right", padx=(0, 7))
            if key == "close":
                ttk.Button(row, text="Übersicht drucken", command=self.print_report).pack(side="right", padx=(0, 7))
            copy = tk.Frame(row, bg=BG)
            copy.pack(side="left", fill="x", expand=True, padx=8)
            tk.Label(copy, text=title, bg=BG, fg=INK, font=("Segoe UI Semibold", 11)).pack(anchor="w")
            status = tk.Label(copy, bg=BG, fg=MUTED, font=("Segoe UI", 10))
            status.pack(anchor="w")
            self.statuses[key] = status
        closing = ttk.Frame(self)
        closing.pack(fill="x", pady=(6, 0))
        self.submitted = tk.BooleanVar()
        self.notice_reviewed = tk.BooleanVar()
        ttk.Checkbutton(closing, text="Erklärung übermittelt", variable=self.submitted, command=self.save_milestones).pack(side="left")
        ttk.Checkbutton(closing, text="Steuerbescheid abgeglichen", variable=self.notice_reviewed, command=self.save_milestones).pack(side="left", padx=14)
        self.refresh()

    def check_numbers(self):
        open_number_check(self, self.conn, self.guide.active_year, self.guide.answers)

    def print_report(self):
        open_bookings_report(self, self.conn, self.guide.active_year)

    def change_year(self, _event):
        self.guide.year.set(self.year.get())
        self.guide.change_year(None)
        self.refresh()

    def refresh(self):
        year = self.guide.active_year
        self.year.set(year)
        self.heading.configure(text="Euer Steuerjahr" if has_two_people(self.guide.answers) else "Dein Steuerjahr")
        total = self.conn.execute("SELECT COUNT(*) FROM documents WHERE trashed_at IS NULL").fetchone()[0]
        transactions = self.conn.execute("SELECT COUNT(*) FROM transactions WHERE tx_date>=? AND tx_date<?",
                                         (year + "-01-01", str(int(year) + 1) + "-01-01")).fetchone()[0]
        open_checks = len(self.guide.review_coach.pending(year, self.guide.checks()))
        saved = self.conn.execute("SELECT submitted,notice_reviewed FROM year_milestones WHERE year=?", (year,)).fetchone() or (0, 0)
        self.submitted.set(bool(saved[0]))
        self.notice_reviewed.set(bool(saved[1]))
        steps = ("Personen", "Gewerbe", "Umsatzsteuer", "EÜR", "ELSTER")
        messages = {
            "files": f"{total} Dokumente im Archiv aller Jahre",
            "review": f"{transactions} Buchungen für {year} · {open_checks} Prüfpunkte offen",
            "guide": f"Aktueller Schritt: {steps[self.guide.step]}",
            "dates": "Rhythmus, Vorauszahlungen und den nächsten Plantermin prüfen",
            "close": "Abgabe und Bescheid im Blick behalten" if not saved[0] else
                     "Abgabe erfasst · Bescheid geprüft" if saved[1] else "Abgabe erfasst · Bescheid noch prüfen",
        }
        colors = {
            "files": TEAL if total else LINE,
            "review": "#8a4b08" if open_checks else "#17633a",
            "guide": TEAL,
            "dates": LINE,
            "close": "#17633a" if all(saved) else TEAL if saved[0] else LINE,
        }
        for key, message in messages.items():
            self.markers[key].configure(bg=current_color(self, colors[key]))
            foreground = colors[key] if key in {"review", "close"} and colors[key] != LINE else MUTED
            self.statuses[key].configure(text=message, fg=current_color(self, foreground))

    def save_milestones(self):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO year_milestones VALUES (?,?,?)",
                              (self.guide.active_year, int(self.submitted.get()), int(self.notice_reviewed.get())))
        self.refresh()
