"""Local consistency checks with traceable candidates and no automatic corrections."""

import re
import tkinter as tk
from collections import defaultdict
from datetime import date
from decimal import Decimal
from tkinter import ttk

from ui_theme import BG, INK, current_color


MONTHS = ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez")
ALL_SOURCES = "Alle Importdateien"
DOC_TOTAL = re.compile(
    r"(?im)\b(?:gesamtbetrag|rechnungsbetrag|endbetrag|zu zahlen|betrag brutto|bruttobetrag)"
    r"\b(?:[ \t]*\(brutto\))?[ \t:]*(?:EUR|\u20ac)?[ \t]*([0-9][0-9. ]*,[0-9]{2})(?!\d)"
)
DATE_LABEL = re.compile(r"(?im)\b(?:rechnungsdatum|belegdatum|ausstellungsdatum)[ \t:]*"
                        r"(\d{1,2})\.(\d{1,2})\.(\d{4})")


def euro(cents):
    sign = "−" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}{whole:,}".replace(",", ".") + f",{part:02d} EUR"


def receipt_totals(documents):
    results = defaultdict(list)
    for filename, text in documents:
        totals = {int(Decimal(value.replace(".", "").replace(" ", "").replace(",", ".")) * 100)
                  for value in DOC_TOTAL.findall(text)}
        if len(totals) != 1:
            continue
        dates = set(DATE_LABEL.findall(text))
        invoice_date = None
        if len(dates) == 1:
            day, month, year = map(int, next(iter(dates)))
            try:
                invoice_date = date(year, month, day)
            except ValueError:
                pass
        results[next(iter(totals))].append((filename, invoice_date))
    return results


def find_issues(rows, documents, year, source=ALL_SOURCES, compare=None):
    subset = [row for row in rows if source == ALL_SOURCES or row[3] == source]
    if not subset:
        return [("Import", "Keine Buchungen für diese Auswahl", "Ladet einen Konto- oder Plattformexport für dieses Steuerjahr unter Buchungen.")]

    issues = []
    if compare is not None:
        for field, name, actual in (
            ("receipts", "Einnahmen", sum(row[2] for row in subset if row[2] > 0)),
            ("expenses", "Ausgaben", -sum(row[2] for row in subset if row[2] < 0)),
        ):
            expected = compare.get(field, "").strip()
            if not re.fullmatch(r"[0-9]+(?:[,.][0-9]{1,2})?", expected):
                issues.append(("EÜR-Abgleich", f"{name}: Eingabe fehlt noch",
                               f"Die gewählte CSV zeigt {euro(actual)}. Prüft den betrieblichen Anteil und ergänzt den abgeglichenen Betrag im Steuerassistenten."))
                continue
            expected_cents = int(Decimal(expected.replace(",", ".")) * 100)
            if actual != expected_cents:
                issues.append(("EÜR-Abgleich", f"{name}: {euro(abs(actual - expected_cents))} Unterschied",
                               f"CSV: {euro(actual)}. Im Steuerassistenten: {euro(expected_cents)}. Prüft Privatbuchungen, Barvorgänge, weitere Konten und steuerliche Abweichungen."))
            else:
                issues.append(("EÜR-Abgleich", f"{name}: Summen stimmen überein",
                               f"Für diese Auswahl zeigen CSV und Steuerassistent {euro(actual)}. Prüft die Belege und die steuerliche Zuordnung separat."))
    scope = "allen angezeigten Importen" if source == ALL_SOURCES else source
    today = date.today()
    last_month = 12 if int(year) < today.year else today.month - 1 if int(year) == today.year else 0
    seen = {int(row[0][5:7]) for row in subset}
    gaps = ", ".join(MONTHS[month - 1] for month in range(1, last_month + 1) if month not in seen)
    if gaps:
        issues.append(("Zeitraum", f"Keine Buchungszeilen in {gaps}",
                       f"Prüft für {scope}, ob Exporte fehlen oder in den Monaten tatsächlich nichts gebucht wurde."))

    groups = defaultdict(list)
    for booked, description, cents, import_name in rows:
        label = " ".join(re.findall(r"[^\W_]+", description.casefold()))
        if len(label) >= 4 and label != "ohne buchungstext":
            groups[(booked, label, cents)].append((description, import_name))
    for (booked, _, cents), entries in groups.items():
        sources = sorted({name for _, name in entries})
        if len(sources) < 2 or (source != ALL_SOURCES and source not in sources):
            continue
        issues.append(("Mögliches Doppel", f"{booked} · {euro(cents)} · {entries[0][0][:90]}",
                       f"Gleicher Tag, Betrag und Buchungstext in: {', '.join(sources)}. Prüft die Originale, bevor ihr denselben Vorgang zweimal berücksichtigt."))

    totals = receipt_totals(documents)
    debits = [row for row in subset if row[2] < 0]
    if debits and not totals:
        issues.append(("Belege", "Keine eindeutigen Rechnungssummen erkannt",
                       "Importiert die Kaufbelege. Bei Scans können Beträge unleserlich sein. Gleiche Zahlungen und Belege dann im Original ab."))
    if debits:
        missing = 0
        for booked, description, cents, import_name in debits:
            booked_date = date.fromisoformat(booked)
            candidates = totals.get(-cents, [])
            nearby = [name for name, when in candidates if when and abs((booked_date - when).days) <= 45]
            if len(nearby) == 1:
                continue
            missing += 1
            if missing > 75:
                continue
            if len(nearby) > 1:
                names = ", ".join(dict.fromkeys(nearby))[:230]
                detail = f"Mehrere Belege mit passendem Betrag und ähnlichem Datum: {names}. Vergleicht Zahlungsempfänger und Belegnummer."
            elif candidates:
                names = ", ".join(dict.fromkeys(name for name, _ in candidates))[:230]
                detail = f"Gleicher Betrag in {names}, aber kein passendes erkanntes Rechnungsdatum. Prüft die Zuordnung zu {import_name}."
            else:
                detail = f"Kein gleich hoher Rechnungsbetrag im ausgelesenen Archiv gefunden. Prüft {import_name} und den Beleg. Sammelzahlungen, Teilzahlungen und private Vorgänge können abweichen."
            issues.append(("Beleg abgleichen", f"{booked} · {euro(cents)} · {description[:90]}", detail))
        if missing > 75:
            issues.append(("Belege", f"{missing - 75} weitere Abbuchungen ohne klaren Treffer",
                           "Wählt eine einzelne Importdatei für eine kürzere Liste."))
    return issues


def open_number_check(parent, connection, year, guide_answers):
    start, end = f"{year}-01-01", f"{int(year) + 1}-01-01"
    rows = connection.execute(
        """SELECT tx_date,description,amount_cents,source FROM transactions
           WHERE tx_date>=? AND tx_date<? ORDER BY tx_date, id""", (start, end),
    ).fetchall()
    docs = connection.execute(
        """SELECT filename,extracted_text FROM documents WHERE trashed_at IS NULL
           AND category IN ('Rechnung','Rechnung / Beleg','Kassenbeleg') AND extracted_text<>''""",
    ).fetchall()
    dialog = tk.Toplevel(parent, bg=current_color(parent, BG))
    dialog.title(f"Zahlencheck · {year}")
    dialog.transient(parent.winfo_toplevel())
    dialog.geometry("800x510")
    dialog.minsize(630, 400)
    dialog.grab_set()
    frame = ttk.Frame(dialog, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=f"Zahlencheck {year}", font=("Segoe UI Semibold", 18)).pack(anchor="w")
    ttk.Label(frame, text="Der Check markiert mögliche Lücken. Eine Übereinstimmung von Betrag und Datum ist ein Hinweis für eure Prüfung.", style="Muted.TLabel", wraplength=680, justify="left").pack(anchor="w", pady=(3, 10))
    controls = ttk.Frame(frame)
    controls.pack(fill="x")
    source = tk.StringVar(value=ALL_SOURCES)
    ttk.Label(controls, text="Importdatei").pack(side="left")
    picker = ttk.Combobox(controls, state="readonly", textvariable=source,
                          values=(ALL_SOURCES, *sorted({row[3] for row in rows})), width=35)
    picker.pack(side="left", padx=8)
    compare = tk.BooleanVar(master=dialog)
    comparison_button = ttk.Checkbutton(frame, text="Gewählte CSV deckt dieselben Vorgänge ab wie meine EÜR-Eingabe",
                                        variable=compare, command=lambda: refresh())
    comparison_button.pack(anchor="w", pady=(5, 0))
    table = ttk.Frame(frame)
    table.pack(fill="both", expand=True, pady=9)
    tree = ttk.Treeview(table, columns=("type", "finding"), show="headings", selectmode="browse", height=7)
    for column, heading, width in (("type", "Prüfung", 155), ("finding", "Wo ist etwas aufgefallen?", 555)):
        tree.heading(column, text=heading)
        tree.column(column, width=width)
    scroll = ttk.Scrollbar(table, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)
    detail = tk.Text(frame, height=3, wrap="word", relief="flat", padx=8, pady=6,
                     bg=current_color(frame, BG), fg=current_color(frame, INK), font=("Segoe UI", 11))
    detail.pack(fill="x")
    findings = []

    def show_text(value):
        detail.configure(state="normal")
        detail.delete("1.0", "end")
        detail.insert("1.0", value)
        detail.configure(state="disabled")

    def select(_event=None):
        selected = tree.selection()
        if selected:
            show_text(findings[int(selected[0])][2])

    def refresh(_event=None):
        nonlocal findings
        if source.get() == ALL_SOURCES:
            comparison_button.state(["disabled"])
            compare.set(False)
        else:
            comparison_button.state(["!disabled"])
        findings = find_issues(rows, docs, year, source.get(), guide_answers if compare.get() else None)
        tree.delete(*tree.get_children())
        for index, (category, title, _) in enumerate(findings):
            tree.insert("", "end", iid=str(index), values=(category, title))
        if findings:
            tree.selection_set("0")
            select()
        else:
            show_text("Bei diesen Prüfungen ist nichts aufgefallen. Nutzt den Belegcheck, um die Vollständigkeit zu bestätigen.")

    picker.bind("<<ComboboxSelected>>", refresh)
    tree.bind("<<TreeviewSelect>>", select)
    ttk.Button(frame, text="Schließen", command=dialog.destroy).pack(anchor="e", pady=(7, 0))
    dialog.bind("<Escape>", lambda _event: dialog.destroy())
    refresh()
