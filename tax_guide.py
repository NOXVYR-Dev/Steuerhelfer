"""Local, year-scoped interview for preparing a German tax return."""

import json
import re
import tkinter as tk
import webbrowser
from decimal import Decimal
from tkinter import messagebox, ttk


YEARS = ("2025", "2026")
NO_ANSWER = "Noch offen"
YES_NO = ("Ja", "Nein", NO_ANSWER)
SOURCES = (
    ("ELSTER-Formulare", "https://www.elster.de/eportal/formulare-leistungen/alleformulare"),
    ("Ehegatten (� 26 EStG)", "https://www.gesetze-im-internet.de/estg/__26.html"),
    ("Gewinn (� 4 EStG)", "https://www.gesetze-im-internet.de/estg/__4.html"),
    ("Kleinunternehmer (� 19 UStG)", "https://www.gesetze-im-internet.de/ustg_1980/__19.html"),
    ("Gewerbesteuer", "https://www.gesetze-im-internet.de/gewstdv_1955/__25.html"),
)

STEPS = (
    ("Eure Ausgangslage", "Beantworte die Fragen f�r das oben gew�hlte Jahr. Ihr k�nnt jederzeit zur�ckgehen und Antworten korrigieren.", (
        ("eligible", "Waren beide im Jahr verheiratet und unbeschr�nkt einkommensteuerpflichtig und habt ihr nicht dauernd getrennt gelebt? Falls sich das im Jahr ge�ndert hat, pr�ft � 26 EStG.", YES_NO),
        ("joint", "Welche Veranlagung wollt ihr vorbereiten?", ("Zusammenveranlagung", "Einzelveranlagung", NO_ANSWER)),
        ("employment", "Hatte mindestens eine Person Arbeitslohn mit Lohnsteuerbescheinigung?", YES_NO),
    )),
    ("Gewerbe und Gewinnermittlung", "Die Anlage G betrifft gewerbliche Eink�nfte. Kl�rt anhand der Vorjahresunterlagen, wie der Gewinn ermittelt wird und wem das Gewerbe zuzurechnen ist.", (
        ("owner", "Wer f�hrt das Gewerbe?", ("Person A", "Person B", "Mehrere Beteiligte / anderer Fall", NO_ANSWER)),
        ("method", "Welche Gewinnermittlung ist f�r das Gewerbe gekl�rt?", ("E�R", "Bilanz", NO_ANSWER)),
        ("request", "Hat das Finanzamt eine Gewerbesteuererkl�rung angefordert?", YES_NO),
    )),
    ("Umsatzsteuer und Plattformen", "�bernimm den gekl�rten Status aus den Unterlagen. Pr�fe bei Etsy, Twitch oder Spreadshirt die Vertragspartner und die Abrechnungen, auch f�r Geb�hren.", (
        ("vat", "Wie wurde das Gewerbe in diesem Jahr umsatzsteuerlich behandelt?", ("Kleinunternehmerregelung", "Regelbesteuerung", NO_ANSWER)),
        ("foreign", "Gab es Rechnungen, Geb�hren oder Leistungen mit Auslandsbezug?", YES_NO),
        ("started", "Wurde das Gewerbe in diesem Jahr neu gegr�ndet?", YES_NO),
    )),
    ("Zahlen f�r die E�R vorbereiten", "Tragt nur die bereits abgeglichenen betrieblichen Betr�ge dieses Jahres ein. Kontoausz�ge und Plattformabrechnungen k�nnen dieselben Vorg�nge enthalten. Privatanteile, Umsatzsteuer, Anlageg�ter und Abschreibungen separat pr�fen.", (
        ("receipts", "Gepr�fte Betriebseinnahmen in EUR (z. B. 1200,50)", None),
        ("expenses", "Gepr�fte Betriebsausgaben in EUR (z. B. 350,25)", None),
    )),
    ("Euer Plan f�r ELSTER", "", ()),
)


def amount(value):
    value = value.strip()
    if not value:
        return None
    if not re.fullmatch(r"[0-9]{1,12}(?:[,.][0-9]{1,2})?", value):
        raise ValueError("Bitte einen positiven Betrag oder 0 eingeben, ohne Tausendertrennzeichen.")
    return Decimal(value.replace(",", "."))


def plan(year, answers):
    def get(key):
        return answers.get(key, NO_ANSWER)

    lines = ["1. Einkommensteuer"]
    if get("joint") == "Zusammenveranlagung" and get("eligible") == "Ja":
        lines += ["Gemeinsamen Hauptvordruck vorbereiten. Pr�ft die Voraussetzungen nach � 26 EStG."]
    elif get("joint") == "Einzelveranlagung":
        lines += ["Hauptvordruck pro Person vorbereiten und die Eink�nfte der jeweiligen Person zuordnen."]
    else:
        lines += ["Veranlagungsart kl�ren. Die gemeinsame Erkl�rung setzt die Voraussetzungen nach � 26 EStG voraus."]
    if get("employment") == "Ja":
        lines += ["Lohnsteuerbescheinigung der jeweiligen Person bereithalten und die Anlage N pr�fen."]
    elif get("employment") == NO_ANSWER:
        lines += ["Kl�ren, ob Arbeitslohn vorlag und Lohnsteuerbescheinigungen fehlen."]

    lines += ["", "2. Gewerbe und Anlage G"]
    owner = get("owner")
    if owner in ("Person A", "Person B"):
        lines += [f"Gewerbeergebnis in ELSTER der gew�hlten Person zuordnen ({owner}). Anlage G vorbereiten."]
    else:
        lines += ["Zurechnung des Betriebs kl�ren. Bei mehreren Beteiligten kann eine eigene Feststellung relevant sein."]
    if get("method") == "E�R":
        lines += [f"Anlage E�R {year} f�r den Betrieb vorbereiten. Das ermittelte Ergebnis f�r die Anlage G verwenden."]
        receipts, expenses = amount(answers.get("receipts", "")), amount(answers.get("expenses", ""))
        if receipts is None or expenses is None:
            lines += ["Gepr�fte Einnahmen und Ausgaben erg�nzen. Ein leeres Feld bleibt offen."]
        else:
            difference = f"{receipts - expenses:.2f}".replace(".", ",")
            lines += [f"Rechnerische Differenz eurer Eingaben: {difference} EUR. Vor �bernahme steuerliche Korrekturen und die Zuordnung zu den E�R-Feldern pr�fen."]
    elif get("method") == "Bilanz":
        lines += ["Bilanzunterlagen verwenden und die Bilanz separat vorbereiten."]
    else:
        lines += ["Gewinnermittlungsart kl�ren. Vorjahreserkl�rung oder Mitteilungen des Finanzamts heranziehen."]
    if get("request") == "Ja":
        lines += ["Angeforderte Gewerbesteuererkl�rung und Frist im Original pr�fen."]
    else:
        lines += ["Gewerbesteuererkl�rung anhand von � 25 GewStDV und den Schreiben des Finanzamts pr�fen."]

    lines += ["", "3. Umsatzsteuer und Sonderf�lle"]
    if get("vat") == "Kleinunternehmerregelung":
        lines += ["Kleinunternehmerstatus und Gesamtumsatz nach � 19 UStG f�r das gew�hlte Jahr pr�fen."]
        if get("started") == "Nein":
            lines += ["Bei einem bestehenden Betrieb im Inland gelten f�r � 19 UStG grunds�tzlich h�chstens 25.000 EUR Gesamtumsatz im Vorjahr und 100.000 EUR im laufenden Jahr. Pr�ft auch, ob auf die Regelung verzichtet wurde."]
    elif get("vat") == "Regelbesteuerung":
        lines += ["Umsatzsteueraufzeichnungen, Voranmeldungen und die Jahreserkl�rung abgleichen."]
    else:
        lines += ["Umsatzsteuerstatus kl�ren, bevor ihr Erkl�rungen oder Betr�ge zuordnet."]
    if get("started") == "Ja":
        lines += ["Bei Neugr�ndung den Umsatzsteuerstatus f�r das Gr�ndungsjahr und den Fragebogen zur steuerlichen Erfassung pr�fen."]
    if get("foreign") != "Nein":
        lines += ["Vertragspartner und Leistungsort ausl�ndischer Plattformen pr�fen. F�r bestimmte Leistungen kann � 13b UStG auch bei Kleinunternehmern relevant sein."]
    lines += ["", "Weitere Eink�nfte, Abz�ge und Sonderf�lle anhand der ELSTER-Formulare des gew�hlten Jahres pr�fen."]
    return "\n".join(lines)


class TaxGuide(ttk.Frame):
    def __init__(self, parent, connection):
        super().__init__(parent, padding=18)
        self.conn = connection
        self.conn.execute("CREATE TABLE IF NOT EXISTS tax_interviews (year TEXT PRIMARY KEY, answers TEXT NOT NULL, step INTEGER NOT NULL)")
        self.conn.commit()
        self.year = tk.StringVar(value=YEARS[0])
        self.answers = {}
        self.inputs = {}
        self.step = 0
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Steuerassistent", font=("Segoe UI", 19, "bold")).pack(side="left")
        picker = ttk.Combobox(top, state="readonly", textvariable=self.year, values=YEARS, width=8)
        picker.pack(side="right")
        ttk.Label(top, text="Steuerjahr").pack(side="right", padx=8)
        picker.bind("<<ComboboxSelected>>", self.change_year)
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True, pady=(14, 8))
        footer = ttk.Frame(self)
        footer.pack(fill="x")
        self.back = ttk.Button(footer, text="Zur�ck", command=lambda: self.move(-1))
        self.back.pack(side="left")
        self.next = ttk.Button(footer, text="Speichern und weiter", command=lambda: self.move(1))
        self.next.pack(side="right")
        links = ttk.Frame(self)
        links.pack(fill="x", pady=(8, 0))
        for label, url in SOURCES:
            ttk.Button(links, text=label, command=lambda address=url: webbrowser.open(address)).pack(side="left", padx=(0, 4))
        self.load(self.year.get())

    def load(self, year):
        self.active_year = year
        row = self.conn.execute("SELECT answers, step FROM tax_interviews WHERE year=?", (year,)).fetchone()
        self.answers, self.step = (json.loads(row[0]), row[1]) if row else ({}, 0)
        self.render()

    def save(self, step):
        changes = {key: value.get() for key, value in self.inputs.items()}
        try:
            for key in ("receipts", "expenses"):
                if key in changes:
                    amount(changes[key])
        except ValueError as exc:
            messagebox.showwarning("Betrag pr�fen", str(exc), parent=self)
            return False
        self.answers.update(changes)
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO tax_interviews(year, answers, step) VALUES(?,?,?)",
                              (self.active_year, json.dumps(self.answers), step))
        return True

    def change_year(self, _event):
        if self.save(self.step):
            self.load(self.year.get())
        else:
            self.year.set(self.active_year)

    def move(self, offset):
        target = self.step + offset
        if target == 3 and self.answers.get("method") != "E�R":
            target += offset
        if 0 <= target < len(STEPS) and self.save(target):
            self.step = target
            self.render()

    def propose_amounts(self):
        rows = self.conn.execute(
            """SELECT source, COUNT(*),
                      SUM(CASE WHEN amount_cents > 0 THEN amount_cents ELSE 0 END),
                      SUM(CASE WHEN amount_cents < 0 THEN -amount_cents ELSE 0 END)
               FROM transactions WHERE tx_date >= ? AND tx_date < ?
               GROUP BY source ORDER BY source COLLATE NOCASE""",
            (self.active_year + "-01-01", str(int(self.active_year) + 1) + "-01-01"),
        ).fetchall()
        if not rows:
            messagebox.showinfo("Kein Vorschlag", "F�r dieses Steuerjahr sind noch keine CSV-Buchungen erfasst. Lade sie im Reiter Buchungen.", parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title("Vorschl�ge aus CSV-Buchungen")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        panel = ttk.Frame(dialog, padding=16)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="W�hle eine Importdatei. Pr�fe, ob die Betr�ge nur betriebliche Vorg�nge enthalten und vollst�ndig sind.", wraplength=670).pack(anchor="w", pady=(0, 10))
        tree = ttk.Treeview(panel, columns=("file", "count", "income", "expense"), show="headings", selectmode="browse", height=7)
        for key, title, width in (("file", "Importdatei", 285), ("count", "Buchungen", 90),
                                  ("income", "Zufl�sse (EUR)", 130), ("expense", "Abfl�sse (EUR)", 130)):
            tree.heading(key, text=title)
            tree.column(key, width=width)
        tree.pack(fill="both", expand=True)

        def eur(cents):
            return f"{Decimal(cents) / 100:.2f}".replace(".", ",")

        for index, (source, count, income, expense) in enumerate(rows):
            tree.insert("", "end", iid=str(index), values=(source, count, eur(income), eur(expense)))

        def copy():
            selected = tree.selection()
            if not selected:
                return
            source, _, income, expense = rows[int(selected[0])]
            self.inputs["receipts"].set(eur(income))
            self.inputs["expenses"].set(eur(expense))
            self.csv_origin.set("Vorschlag aus "" + source + "". Betr�ge vor dem Speichern pr�fen.")
            dialog.destroy()

        ttk.Button(panel, text="Als bearbeitbaren Vorschlag �bernehmen", command=copy).pack(anchor="e", pady=(10, 0))

    def render(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.inputs = {}
        title, note, fields = STEPS[self.step]
        ttk.Label(self.body, text=f"{self.step + 1} von {len(STEPS)} � {title}", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        if note:
            ttk.Label(self.body, text=note, wraplength=760, justify="left").pack(anchor="w", pady=(6, 8))
        for key, label, options in fields:
            ttk.Label(self.body, text=label, wraplength=760, justify="left").pack(anchor="w", pady=(9, 3))
            entry = tk.StringVar(value=self.answers.get(key, NO_ANSWER if options else ""))
            self.inputs[key] = entry
            widget = (ttk.Combobox(self.body, state="readonly", textvariable=entry, values=options, width=42)
                      if options else ttk.Entry(self.body, textvariable=entry, width=25))
            widget.pack(anchor="w")
        if self.step == 3:
            ttk.Button(self.body, text="Vorschl�ge aus Buchungen", command=self.propose_amounts).pack(anchor="w", pady=(12, 4))
            self.csv_origin = tk.StringVar()
            ttk.Label(self.body, textvariable=self.csv_origin, wraplength=760).pack(anchor="w")
        if not fields:
            frame = ttk.Frame(self.body)
            frame.pack(fill="both", expand=True, pady=8)
            text = tk.Text(frame, wrap="word", font=("Segoe UI", 10), padx=10, pady=8)
            scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
            text.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            text.pack(side="left", fill="both", expand=True)
            text.insert("1.0", plan(self.active_year, self.answers))
            text.configure(state="disabled")
        self.back.configure(state="disabled" if self.step == 0 else "normal")
        self.next.configure(state="disabled" if not fields else "normal")

