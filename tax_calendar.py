"""Planning dates for recurring German tax tasks confirmed by the user."""

import json
import tkinter as tk
import webbrowser
from datetime import date, timedelta
from tkinter import ttk
from field_help import HelpIcon

from tax_guide import NO_ANSWER, YES_NO, YEARS


EASTER = {2025: date(2025, 4, 20), 2026: date(2026, 4, 5), 2027: date(2027, 3, 28)}
VAT_CYCLES = ("Vierteljährlich", "Monatlich", "Keine regelmäßige Voranmeldung", NO_ANSWER)
FIELDS = (
    ("vat", "Umsatzsteuer-Voranmeldung laut Unterlagen", VAT_CYCLES),
    ("extension", "Dauerfristverlängerung für das Jahr bestätigt?", YES_NO),
    ("income", "Einkommensteuer-Vorauszahlungen festgesetzt?", YES_NO),
    ("trade", "Gewerbesteuer-Vorauszahlungen festgesetzt?", YES_NO),
)
FIELD_HELP = {
    "vat": "Wählt den Voranmeldungsrhythmus, der laut Finanzamt oder euren ELSTER-Unterlagen für dieses Jahr gilt. Bei Unsicherheit lasst das Feld offen.",
    "extension": "Wählt »Ja«, wenn für diesen Voranmeldungsrhythmus eine Dauerfristverlängerung gilt. Schaut dazu in eure Unterlagen oder in Mein ELSTER.",
    "income": "Schaut im Einkommensteuer-Vorauszahlungsbescheid nach, ob für dieses Steuerjahr Zahlungen festgesetzt wurden. Die App zeigt dann die üblichen Plantermine.",
    "trade": "Schaut im Gewerbesteuer-Vorauszahlungsbescheid der zuständigen Stelle nach, ob für das gewählte Jahr Vorauszahlungen festgesetzt wurden.",
}


def planning_date(year, month, day):
    year += (month - 1) // 12
    month = (month - 1) % 12 + 1
    result = date(year, month, day)
    holidays = {date(year, m, d) for m, d in ((1, 1), (5, 1), (10, 3), (12, 25), (12, 26))}
    easter = EASTER[year]
    holidays.update(easter + timedelta(days=offset) for offset in (-2, 1, 39, 50))
    while result.weekday() >= 5 or result in holidays:
        result += timedelta(days=1)
    return result


def tasks_for(year, settings):
    tasks = []
    cycle = settings.get("vat")
    extension = settings.get("extension")
    if cycle in VAT_CYCLES[:2] and extension in YES_NO[:2]:
        months = range(3, 13, 3) if cycle == VAT_CYCLES[0] else range(1, 13)
        for month in months:
            period = f"Q{month // 3} {year}" if cycle == VAT_CYCLES[0] else f"{month:02d}/{year}"
            due = planning_date(year, month + (2 if extension == "Ja" else 1), 10)
            tasks.append((f"vat-{cycle}-{month}", due, "USt-Voranmeldung", period,
                          "Voranmeldung über Mein ELSTER übermitteln und gegebenenfalls Zahllast ausgleichen."))
    for key, name, months, day in (
        ("income", "Einkommensteuer", (3, 6, 9, 12), 10),
        ("trade", "Gewerbesteuer", (2, 5, 8, 11), 15),
    ):
        if settings.get(key) == "Ja":
            for quarter, month in enumerate(months, 1):
                due = planning_date(year, month, day)
                tasks.append((f"{key}-{quarter}", due, name, f"Q{quarter} {year}",
                              "Betrag und Zahlungstermin im Vorauszahlungsbescheid prüfen. Dann Zahlung oder Lastschrift kontrollieren."))
    return sorted(tasks, key=lambda row: (row[1], row[2]))


class TaxCalendar(ttk.Frame):
    def __init__(self, parent, connection):
        super().__init__(parent, padding=16)
        self.conn = connection
        self.conn.execute("CREATE TABLE IF NOT EXISTS tax_calendars (year TEXT PRIMARY KEY, settings TEXT NOT NULL, done TEXT NOT NULL)")
        self.conn.commit()
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Voranmeldungen und Vorauszahlungen", font=("Segoe UI", 16, "bold")).pack(side="left")
        self.year = tk.StringVar(value=str(date.today().year) if str(date.today().year) in YEARS else YEARS[-1])
        year_box = ttk.Combobox(top, state="readonly", values=YEARS, textvariable=self.year, width=8)
        year_box.pack(side="right")
        year_box.bind("<<ComboboxSelected>>", self.load)
        ttk.Label(top, text="Steuerjahr").pack(side="right", padx=8)
        form = ttk.Frame(self)
        form.pack(fill="x", pady=(8, 4))
        self.values = {}
        for index, (key, label, options) in enumerate(FIELDS):
            slot = ttk.Frame(form)
            slot.grid(row=index // 2, column=index % 2, sticky="w", padx=(0, 20), pady=(2, 4))
            ttk.Label(slot, text=label).pack(anchor="w")
            value = tk.StringVar(value=NO_ANSWER)
            self.values[key] = value
            field = ttk.Frame(slot)
            field.pack(anchor="w")
            widget = ttk.Combobox(field, textvariable=value, values=options, state="readonly", width=30)
            widget.pack(side="left")
            HelpIcon(field, label, FIELD_HELP[key]).pack(side="left", padx=(5, 0))
            widget.bind("<<ComboboxSelected>>", self.save_choice)
        self.notice = ttk.Label(self, wraplength=800, justify="left")
        self.notice.pack(fill="x", pady=(4, 8))
        listing = ttk.Frame(self)
        listing.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(listing, columns=("date", "task", "period", "status"), show="headings", selectmode="browse", height=7)
        for column, heading, width in (("date", "Plantermin", 120), ("task", "Aufgabe", 245), ("period", "Zeitraum", 120), ("status", "Status", 175)):
            self.tree.heading(column, text=heading)
            self.tree.column(column, width=width)
        scroll = ttk.Scrollbar(listing, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.show_task)
        self.detail = ttk.Label(self, wraplength=810, justify="left")
        self.detail.pack(fill="x", pady=(7, 3))
        buttons = ttk.Frame(self)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Erledigt / wieder öffnen", command=self.toggle).pack(side="left")
        ttk.Button(buttons, text="§ 18 UStG", command=lambda: webbrowser.open("https://www.gesetze-im-internet.de/ustg_1980/__18.html")).pack(side="right")
        ttk.Button(buttons, text="§ 37 EStG", command=lambda: webbrowser.open("https://www.gesetze-im-internet.de/estg/__37.html")).pack(side="right")
        ttk.Button(buttons, text="§ 19 GewStG", command=lambda: webbrowser.open("https://www.gesetze-im-internet.de/gewstg/__19.html")).pack(side="right")
        self.load()

    def load(self, _event=None):
        row = self.conn.execute("SELECT settings, done FROM tax_calendars WHERE year=?", (self.year.get(),)).fetchone()
        settings, done = (json.loads(row[0]), json.loads(row[1])) if row else ({}, [])
        old_cycle = "Viertelj\ufffdhrlich"
        if settings.get("vat") == old_cycle:
            settings["vat"] = VAT_CYCLES[0]
        self.done = {key.replace(old_cycle, VAT_CYCLES[0]) for key in done}
        for key, field in self.values.items():
            field.set(settings.get(key, NO_ANSWER))
        self.refresh()

    def settings(self):
        return {key: value.get() for key, value in self.values.items()}

    def save_choice(self, _event=None):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO tax_calendars(year, settings, done) VALUES(?,?,?)",
                              (self.year.get(), json.dumps(self.settings()), json.dumps(sorted(self.done))))
        self.refresh()

    def refresh(self):
        settings = self.settings()
        self.rows = {row[0]: row for row in tasks_for(int(self.year.get()), settings)}
        today = date.today()
        self.tree.delete(*self.tree.get_children())
        self.detail.configure(text="Plantermine berücksichtigen Wochenenden und bundesweite Feiertage. Prüft örtliche Feiertage und abweichende Bescheide.")
        for key, due, title, period, _ in self.rows.values():
            status = "Erledigt" if key in self.done else "Datum vorbei · prüfen" if due < today else "Offen"
            self.tree.insert("", "end", iid=key, values=(due.strftime("%d.%m.%Y"), title, period, status))
        upcoming = next((row for row in self.rows.values() if row[0] not in self.done and row[1] >= today), None)
        incomplete = [label for key, label, _ in FIELDS if settings.get(key) == NO_ANSWER
                      and (key != "extension" or settings.get("vat") in VAT_CYCLES[:2])]
        lines = []
        if upcoming:
            key, due, title, period, _ = upcoming
            lines.append(f"Als Nächstes: {title} ({period}) am {due:%d.%m.%Y}.")
            self.tree.selection_set(key)
            self.tree.see(key)
        elif self.rows:
            lines.append("Ältere Termine in der Liste auf Erledigung prüfen.")
        if incomplete:
            lines.append("Offene Angaben oben anhand eurer Bescheide und ELSTER-Unterlagen ergänzen.")
        if not lines:
            lines.append("Für die gewählten Angaben sind hier keine regelmäßigen Termine eingetragen.")
        self.notice.configure(text=" ".join(lines))

    def show_task(self, _event=None):
        selected = self.tree.selection()
        if selected and selected[0] in self.rows:
            self.detail.configure(text=self.rows[selected[0]][4] + " Plantermin mit Original und örtlichen Feiertagen abgleichen.")

    def toggle(self):
        selected = self.tree.selection()
        if selected:
            self.done.symmetric_difference_update(selected)
            self.save_choice()
