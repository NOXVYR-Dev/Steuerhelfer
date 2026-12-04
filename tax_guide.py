"""Local, year-scoped interview for preparing a German tax return."""

import json
import re
import tkinter as tk
import webbrowser
from decimal import Decimal
from tkinter import messagebox, ttk
from review_coach import ReviewCoach, build_checks
from ui_theme import BG, INK, LINE, MINT, MUTED, PAPER, TEAL, GuideIllustration


YEARS = ("2025", "2026")
NO_ANSWER = "Noch offen"
YES_NO = ("Ja", "Nein", NO_ANSWER)
SOURCES = (
    ("ELSTER-Formulare", "https://www.elster.de/eportal/formulare-leistungen/alleformulare"),
    ("Ehegatten (§ 26 EStG)", "https://www.gesetze-im-internet.de/estg/__26.html"),
    ("Einzelveranlagung (§ 26a EStG)", "https://www.gesetze-im-internet.de/estg/__26a.html"),
    ("Zusammenveranlagung (§ 26b EStG)", "https://www.gesetze-im-internet.de/estg/__26b.html"),
    ("Gewinn (§ 4 EStG)", "https://www.gesetze-im-internet.de/estg/__4.html"),
    ("Kleinunternehmer (§ 19 UStG)", "https://www.gesetze-im-internet.de/ustg_1980/__19.html"),
    ("Gewerbesteuer", "https://www.gesetze-im-internet.de/gewstdv_1955/__25.html"),
)

STEPS = (
    ("Eure Ausgangslage", "Tragt zuerst eure Namen ein und beantwortet die Fragen für das gewählte Steuerjahr. Die Angaben werden auf diesem PC gespeichert.", (
        ("eligible", "Erfüllt ihr die Voraussetzungen für die Ehegattenveranlagung nach § 26 EStG?", YES_NO),
        ("joint", "Welche Veranlagung wollt ihr vorbereiten?", ("Zusammenveranlagung", "Einzelveranlagung", NO_ANSWER)),
        ("employment", "Hatte mindestens eine Person Arbeitslohn mit Lohnsteuerbescheinigung?", YES_NO),
    )),
    ("Gewerbe und Gewinnermittlung", "Die Anlage G betrifft gewerbliche Einkünfte. Klärt anhand der Vorjahresunterlagen, wie der Gewinn ermittelt wird und wem das Gewerbe zuzurechnen ist.", (
        ("owner", "Wer führt das Gewerbe?", ("Person A", "Person B", "Mehrere Beteiligte / anderer Fall", NO_ANSWER)),
        ("method", "Welche Gewinnermittlung ist für das Gewerbe geklärt?", ("EÜR", "Bilanz", NO_ANSWER)),
        ("request", "Hat das Finanzamt eine Gewerbesteuererklärung angefordert?", YES_NO),
    )),
    ("Umsatzsteuer und Plattformen", "Übernimm den geklärten Status aus den Unterlagen. Prüfe bei Etsy, Twitch oder Spreadshirt die Vertragspartner und die Abrechnungen, auch für Gebühren.", (
        ("vat", "Wie wurde das Gewerbe in diesem Jahr umsatzsteuerlich behandelt?", ("Kleinunternehmerregelung", "Regelbesteuerung", NO_ANSWER)),
        ("foreign", "Gab es Rechnungen, Gebühren oder Leistungen mit Auslandsbezug?", YES_NO),
        ("started", "Wurde das Gewerbe in diesem Jahr neu gegründet?", YES_NO),
    )),
    ("Zahlen für die EÜR vorbereiten", "Tragt nur die bereits abgeglichenen betrieblichen Beträge dieses Jahres ein. Kontoauszüge und Plattformabrechnungen können dieselben Vorgänge enthalten. Privatanteile, Umsatzsteuer, Anlagegüter und Abschreibungen separat prüfen.", (
        ("receipts", "Geprüfte Betriebseinnahmen in EUR (z. B. 1200,50)", None),
        ("expenses", "Geprüfte Betriebsausgaben in EUR (z. B. 350,25)", None),
    )),
    ("Euer Plan für ELSTER", "", ()),
)

STEP_LABELS = ("Personen", "Gewerbe", "Umsatzsteuer", "EÜR", "ELSTER")
STEP_TIPS = (
    ("Wer gehört zur Erklärung?", "Vornamen genügen für die Anzeige. Nach § 26 EStG sind unter anderem die unbeschränkte Einkommensteuerpflicht beider Personen und das Zusammenleben maßgeblich. Den Gesetzestext findet ihr unter Quellen."),
    ("Wer führt das Gewerbe?", "Nutzt die Namen aus dem ersten Schritt. Die Vorjahreserklärung hilft euch, die bisherige Gewinnermittlung zu finden."),
    ("Plattformen im Blick", "Prüft anhand der Abrechnungen, wer euer Vertragspartner war. Bei Leistungen mit Auslandsbezug können zusätzliche Umsatzsteuerfragen entstehen."),
    ("Buchungen abgleichen", "Ihr könnt eine CSV-Datei als Grundlage nehmen und die vorgeschlagenen Beträge vor dem Speichern anpassen."),
    ("Beide Varianten vergleichen", "Vergleicht die Berechnung für die gemeinsame Erklärung mit der Summe beider Einzelberechnungen. Nutzt dafür jeweils dasselbe Steuerjahr und denselben Datenstand."),
)


def owner_labels(answers):
    a = answers.get("first_name") or "Erste Person"
    b = answers.get("second_name") or "Zweite Person"
    if a.casefold() == b.casefold():
        return {"Person A": f"{a} (erste Person)", "Person B": f"{b} (zweite Person)"}
    return {"Person A": a, "Person B": b}


def restore_choices(answers):
    if answers.get("method") == "E\ufffdR":
        answers["method"] = "EÜR"
    return answers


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
        lines += ["Gemeinsamen Hauptvordruck vorbereiten. Prüft die Voraussetzungen nach § 26 EStG."]
    elif get("joint") == "Einzelveranlagung":
        lines += ["Hauptvordruck pro Person vorbereiten und die Einkünfte der jeweiligen Person zuordnen."]
    else:
        lines += ["Veranlagungsart klären. Die gemeinsame Erklärung setzt die Voraussetzungen nach § 26 EStG voraus."]
    if get("employment") == "Ja":
        lines += ["Lohnsteuerbescheinigung der jeweiligen Person bereithalten und die Anlage N prüfen."]
    elif get("employment") == NO_ANSWER:
        lines += ["Klären, ob Arbeitslohn vorlag und Lohnsteuerbescheinigungen fehlen."]

    lines += ["", "2. Gewerbe und Anlage G"]
    owner = get("owner")
    if owner in ("Person A", "Person B"):
        lines += [f"Gewerbeergebnis in ELSTER {owner_labels(answers)[owner]} zuordnen. Anlage G vorbereiten."]
    else:
        lines += ["Zurechnung des Betriebs klären. Bei mehreren Beteiligten kann eine eigene Feststellung relevant sein."]
    if get("method") == "EÜR":
        lines += [f"Anlage EÜR {year} für den Betrieb vorbereiten. Das ermittelte Ergebnis für die Anlage G verwenden."]
        receipts, expenses = amount(answers.get("receipts", "")), amount(answers.get("expenses", ""))
        if receipts is None or expenses is None:
            lines += ["Geprüfte Einnahmen und Ausgaben ergänzen. Ein leeres Feld bleibt offen."]
        else:
            difference = f"{receipts - expenses:.2f}".replace(".", ",")
            lines += [f"Rechnerische Differenz eurer Eingaben: {difference} EUR. Vor Übernahme steuerliche Korrekturen und die Zuordnung zu den EÜR-Feldern prüfen."]
    elif get("method") == "Bilanz":
        lines += ["Bilanzunterlagen verwenden und die Bilanz separat vorbereiten."]
    else:
        lines += ["Gewinnermittlungsart klären. Vorjahreserklärung oder Mitteilungen des Finanzamts heranziehen."]
    if get("request") == "Ja":
        lines += ["Angeforderte Gewerbesteuererklärung und Frist im Original prüfen."]
    else:
        lines += ["Gewerbesteuererklärung anhand von § 25 GewStDV und den Schreiben des Finanzamts prüfen."]

    lines += ["", "3. Umsatzsteuer und Sonderfälle"]
    if get("vat") == "Kleinunternehmerregelung":
        lines += ["Kleinunternehmerstatus und Gesamtumsatz nach § 19 UStG für das gewählte Jahr prüfen."]
        if get("started") == "Nein":
            lines += ["Bei einem bestehenden Betrieb im Inland gelten für § 19 UStG grundsätzlich höchstens 25.000 EUR Gesamtumsatz im Vorjahr und 100.000 EUR im laufenden Jahr. Prüft auch, ob auf die Regelung verzichtet wurde."]
    elif get("vat") == "Regelbesteuerung":
        lines += ["Umsatzsteueraufzeichnungen, Voranmeldungen und die Jahreserklärung abgleichen."]
    else:
        lines += ["Umsatzsteuerstatus klären, bevor ihr Erklärungen oder Beträge zuordnet."]
    if get("started") == "Ja":
        lines += ["Bei Neugründung den Umsatzsteuerstatus für das Gründungsjahr und den Fragebogen zur steuerlichen Erfassung prüfen."]
    if get("foreign") != "Nein":
        lines += ["Vertragspartner und Leistungsort ausländischer Plattformen prüfen. Für bestimmte Leistungen kann § 13b UStG auch bei Kleinunternehmern relevant sein."]
    lines += ["", "Weitere Einkünfte, Abzüge und Sonderfälle anhand der ELSTER-Formulare des gewählten Jahres prüfen."]
    return "\n".join(lines)


class TaxGuide(ttk.Frame):
    def __init__(self, parent, connection, go_to_documents=None):
        super().__init__(parent, padding=(22, 14))
        self.conn = connection
        self.review_coach = ReviewCoach(connection)
        self.go_to_documents = go_to_documents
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
        self.progress = ttk.Frame(self)
        self.progress.pack(fill="x", pady=(8, 10))
        self.progress_items = []
        for i, caption in enumerate(STEP_LABELS):
            slot = tk.Frame(self.progress, bg=PAPER)
            slot.grid(row=0, column=i, sticky="ew", padx=(0, 5))
            self.progress.columnconfigure(i, weight=1, uniform="steps")
            label = tk.Label(slot, text=f"{i + 1:02d}   {caption}", anchor="w", bg=PAPER, font=("Segoe UI Semibold", 9))
            label.pack(fill="x", pady=(0, 4))
            line = tk.Frame(slot, height=3)
            line.pack(fill="x")
            self.progress_items.append((label, line))
        content = ttk.Frame(self)
        content.pack(fill="both", expand=True)
        self.body = ttk.Frame(content)
        self.body.pack(side="left", fill="both", expand=True, padx=(0, 20))
        sidebar = tk.Frame(content, bg=BG, width=251, highlightthickness=1, highlightbackground=LINE)
        sidebar.pack(side="right", fill="y")
        sidebar.pack_propagate(False)
        self.illustration = GuideIllustration(sidebar)
        self.illustration.pack(fill="x", padx=6, pady=(6, 0))
        pointer = tk.Canvas(sidebar, bg=BG, height=12, highlightthickness=0)
        pointer.pack(fill="x", padx=12)
        pointer.create_polygon(16, 12, 27, 1, 38, 12, fill=MINT, outline="")
        bubble = tk.Frame(sidebar, bg=MINT, padx=12, pady=10)
        bubble.pack(fill="x", padx=12)
        self.tip_title = tk.Label(bubble, bg=MINT, fg=TEAL, font=("Segoe UI Semibold", 11), wraplength=198, justify="left")
        self.tip_title.pack(anchor="w")
        self.tip_text = tk.Label(bubble, bg=MINT, fg=INK, font=("Segoe UI", 9), wraplength=198, justify="left")
        self.tip_text.pack(anchor="w", pady=(4, 0))
        ttk.Button(sidebar, text="Belegcheck öffnen", command=self.open_review).pack(fill="x", padx=12, pady=(8, 0))
        footer = ttk.Frame(self)
        footer.pack(fill="x", pady=(7, 0))
        self.back = ttk.Button(footer, text="Zurück", command=lambda: self.move(-1))
        self.back.pack(side="left")
        self.next = ttk.Button(footer, text="Speichern und weiter", style="Primary.TButton", command=lambda: self.move(1))
        self.next.pack(side="right")
        sources = tk.Menubutton(footer, text="Amtliche Quellen", bg=PAPER, fg=TEAL, activebackground=MINT,
                               relief="flat", padx=12, pady=6, font=("Segoe UI Semibold", 10), takefocus=True)
        menu = tk.Menu(sources, tearoff=False)
        for label, url in SOURCES:
            menu.add_command(label=label, command=lambda address=url: webbrowser.open(address))
        sources.configure(menu=menu)
        sources.pack(side="left", padx=8)
        self.load(self.year.get())

    def checks(self):
        answers = dict(self.answers)
        answers.update({key: value.get() for key, value in self.inputs.items()})
        return build_checks(self.conn, self.active_year, answers)

    def open_review(self):
        def refresh():
            self.refresh_tip()
            refresh_workflow = getattr(self.winfo_toplevel(), "refresh_workflow", None)
            if refresh_workflow:
                refresh_workflow()

        self.review_coach.show(self, self.active_year, self.checks(), refresh, self.go_to_documents)

    def refresh_tip(self):
        title, tip = STEP_TIPS[self.step]
        if self.step in (3, 4):
            pending = self.review_coach.pending(self.active_year, self.checks())
            if pending:
                first = pending[0]
                title, tip = first.title, f"{first.evidence} {len(pending)} Punkte im Belegcheck offen."
        self.tip_title.configure(text=title)
        self.tip_text.configure(text=tip)

    def load(self, year):
        self.active_year = year
        row = self.conn.execute("SELECT answers, step FROM tax_interviews WHERE year=?", (year,)).fetchone()
        self.answers, self.step = (json.loads(row[0]), row[1]) if row else ({}, 0)
        restore_choices(self.answers)
        if "first_name" not in self.answers:
            self.step = 0
        self.render()

    def save(self, step):
        changes = {key: value.get() for key, value in self.inputs.items()}
        for key in ("first_name", "second_name"):
            if key in changes:
                changes[key] = changes[key].strip()
        if "owner" in changes:
            labels = {label: code for code, label in owner_labels(self.answers).items()}
            changes["owner"] = labels.get(changes["owner"], changes["owner"])
        try:
            for key in ("receipts", "expenses"):
                if key in changes:
                    amount(changes[key])
        except ValueError as exc:
            messagebox.showwarning("Betrag prüfen", str(exc), parent=self)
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
        if offset > 0 and self.step == 0 and not self.inputs["first_name"].get().strip():
            messagebox.showinfo("Dein Name", "Trag bitte deinen Vornamen ein. Bei einer gemeinsamen Erklärung kannst du auch den zweiten Namen ergänzen.", parent=self)
            return
        if offset > 0 and self.step == 0 and self.inputs["joint"].get() == "Zusammenveranlagung" and not self.inputs["second_name"].get().strip():
            messagebox.showinfo("Zweiter Name", "Tragt bitte beide Vornamen für eure gemeinsame Erklärung ein.", parent=self)
            return
        if target == 3 and self.answers.get("method") != "EÜR":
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
            messagebox.showinfo("Kein Vorschlag", "Für dieses Steuerjahr sind noch keine CSV-Buchungen erfasst. Lade sie im Reiter Buchungen.", parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title("Vorschläge aus CSV-Buchungen")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        panel = ttk.Frame(dialog, padding=16)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Wähle eine Importdatei. Prüfe, ob die Beträge nur betriebliche Vorgänge enthalten und vollständig sind.", wraplength=670).pack(anchor="w", pady=(0, 10))
        tree = ttk.Treeview(panel, columns=("file", "count", "income", "expense"), show="headings", selectmode="browse", height=7)
        for key, title, width in (("file", "Importdatei", 285), ("count", "Buchungen", 90),
                                  ("income", "Zuflüsse (EUR)", 130), ("expense", "Abflüsse (EUR)", 130)):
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
            self.csv_origin.set("Vorschlag aus „" + source + "“. Beträge vor dem Speichern prüfen.")
            dialog.destroy()

        ttk.Button(panel, text="Als bearbeitbaren Vorschlag übernehmen", command=copy).pack(anchor="e", pady=(10, 0))

    def compare_assessments(self):
        if self.answers.get("eligible") != "Ja":
            messagebox.showinfo("Veranlagung vergleichen", "Bestätigt zuerst im Schritt Personen, ob die Voraussetzungen nach § 26 EStG bei euch erfüllt sind.", parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title(f"Veranlagung vergleichen · {self.active_year}")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        panel = ttk.Frame(dialog, padding=18)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Welche Variante bringt euch mehr?", font=("Segoe UI Semibold", 16)).pack(anchor="w")
        ttk.Label(panel, text="Übertragt die drei Ergebnisse aus Mein ELSTER für dasselbe Jahr und denselben Datenstand. Bei einem ausgeglichenen Ergebnis gebt ihr 0 ein.", wraplength=560, justify="left").pack(anchor="w", pady=(5, 10))
        form = ttk.Frame(panel)
        form.pack(fill="x")
        labels = owner_labels(self.answers)
        fields = {}
        saved = self.answers.get("assessment_comparison", {})
        for i, (key, title) in enumerate((
            ("joint", "Gemeinsame Berechnung"),
            ("first", f"Einzelberechnung: {labels['Person A']}"),
            ("second", f"Einzelberechnung: {labels['Person B']}"),
        )):
            previous = saved.get(key, {})
            kind = tk.StringVar(value=previous.get("kind", "Erstattung"))
            value = tk.StringVar(value=previous.get("value", ""))
            fields[key] = (kind, value)
            ttk.Label(form, text=title, wraplength=245).grid(row=i, column=0, sticky="w", padx=(0, 10), pady=4)
            ttk.Combobox(form, state="readonly", values=("Erstattung", "Nachzahlung"), textvariable=kind, width=14).grid(row=i, column=1, padx=4)
            ttk.Entry(form, textvariable=value, width=12).grid(row=i, column=2, padx=4)
            ttk.Label(form, text="EUR").grid(row=i, column=3)
        result = tk.StringVar()
        ttk.Label(panel, textvariable=result, foreground=TEAL, wraplength=560, justify="left", font=("Segoe UI Semibold", 10)).pack(fill="x", pady=(12, 4))

        def compare():
            amounts = {}
            entries = {}
            try:
                for key, (kind, field) in fields.items():
                    value = amount(field.get())
                    if value is None:
                        raise ValueError("Bitte alle drei Ergebnisse eintragen, auch wenn ein Ergebnis 0 EUR beträgt.")
                    amounts[key] = value if kind.get() == "Erstattung" else -value
                    entries[key] = {"kind": kind.get(), "value": field.get().strip()}
            except ValueError as exc:
                result.set(str(exc))
                return
            difference = amounts["joint"] - amounts["first"] - amounts["second"]
            if difference:
                better = "Zusammenveranlagung" if difference > 0 else "Einzelveranlagung"
                figure = f"{abs(difference):.2f}".replace(".", ",")
                result.set(f"Nach euren Eingaben ist die {better} zusammen um {figure} EUR günstiger.")
            else:
                result.set("Beide Varianten haben nach euren Eingaben das gleiche Ergebnis.")
            self.answers["assessment_comparison"] = entries
            self.save(self.step)

        ttk.Button(panel, text="Ergebnisse vergleichen", style="Primary.TButton", command=compare).pack(anchor="e", pady=(4, 0))

    def render(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.inputs = {}
        title, note, fields = STEPS[self.step]
        for index, (caption, line) in enumerate(self.progress_items):
            caption.configure(fg=TEAL if index == self.step else INK if index < self.step else MUTED)
            line.configure(bg=TEAL if index == self.step else "#9dccbf" if index < self.step else LINE)
        self.illustration.transition()
        ttk.Label(self.body, text=title, font=("Segoe UI Semibold", 17)).pack(anchor="w")
        if note:
            ttk.Label(self.body, text=note, style="Muted.TLabel", wraplength=490, justify="left").pack(anchor="w", pady=(4, 6))
        if self.step == 0:
            names = ttk.Frame(self.body)
            names.pack(fill="x", pady=(2, 2))
            for column, (key, label) in enumerate((("first_name", "Dein Name"), ("second_name", "Zweiter Name (optional)"))):
                group = ttk.Frame(names)
                group.grid(row=0, column=column, sticky="w", padx=(0, 10))
                ttk.Label(group, text=label).pack(anchor="w", pady=(0, 3))
                value = tk.StringVar(value=self.answers.get(key, ""))
                self.inputs[key] = value
                ttk.Entry(group, textvariable=value, width=21).pack(anchor="w")
        for key, label, options in fields:
            ttk.Label(self.body, text=label, wraplength=490, justify="left").pack(anchor="w", pady=(6, 2))
            saved_value = self.answers.get(key, NO_ANSWER if options else "")
            if key == "owner":
                labels = owner_labels(self.answers)
                options = tuple(labels.get(option, option) for option in options)
                saved_value = labels.get(saved_value, saved_value)
            entry = tk.StringVar(value=saved_value)
            self.inputs[key] = entry
            widget = (ttk.Combobox(self.body, state="readonly", textvariable=entry, values=options, width=42)
                      if options else ttk.Entry(self.body, textvariable=entry, width=25))
            widget.pack(anchor="w")
        if self.step == 3:
            ttk.Button(self.body, text="Vorschläge aus Buchungen", command=self.propose_amounts).pack(anchor="w", pady=(12, 4))
            self.csv_origin = tk.StringVar()
            ttk.Label(self.body, textvariable=self.csv_origin, wraplength=490).pack(anchor="w")
        if not fields:
            ttk.Button(self.body, text="Veranlagung vergleichen", style="Primary.TButton", command=self.compare_assessments).pack(anchor="w", pady=(6, 0))
            frame = ttk.Frame(self.body)
            frame.pack(fill="both", expand=True, pady=8)
            text = tk.Text(frame, wrap="word", font=("Segoe UI", 10), padx=10, pady=8, width=1, height=8,
                           bg=BG, fg=INK, relief="flat", highlightthickness=0)
            scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
            text.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            text.pack(side="left", fill="both", expand=True)
            text.insert("1.0", plan(self.active_year, self.answers))
            text.configure(state="disabled")
        self.back.configure(state="disabled" if self.step == 0 else "normal")
        self.next.configure(state="disabled" if not fields else "normal")
        self.refresh_tip()
        register_drag = getattr(self.winfo_toplevel(), "register_drag_targets", None)
        if register_drag:
            register_drag(self.body)
