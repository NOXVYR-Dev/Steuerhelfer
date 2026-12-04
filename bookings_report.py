"""Printable local reports from imported bookings."""

import hashlib
import json
import os
import tempfile
import tkinter as tk
import webbrowser
from dataclasses import asdict, dataclass
from datetime import date, datetime
from html import escape
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from zipfile import ZIP_DEFLATED, ZipFile

from field_help import HelpIcon
from number_check import euro
from updater import CURRENT_VERSION


MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
          "August", "September", "Oktober", "November", "Dezember")
YEAR_REPORT = "Ganzes Jahr"


@dataclass(frozen=True)
class Booking:
    id: int
    booked: str
    description: str
    cents: int
    source: str
    import_id: int | None
    line: int | None
    link: str | None


def report_rows(connection, year, month=None, source=None):
    start = date(year, month or 1, 1)
    if month is None or month == 12:
        end = date(year + 1, 1, 1)
    else:
        end = date(year, month + 1, 1)
    params = [start.isoformat(), end.isoformat()]
    source_filter = ""
    if source is not None:
        source_filter = "AND t.source = ?"
        params.append(source)
    result = connection.execute(
        f"""SELECT t.id, t.tx_date, t.description, t.amount_cents, t.source, p.import_id, p.line_number, p.link_kind
            FROM transactions AS t LEFT JOIN transaction_provenance AS p ON p.transaction_id=t.id
            WHERE t.tx_date >= ? AND t.tx_date < ? {source_filter} ORDER BY t.tx_date, t.id""",
        params,
    )
    return [Booking(*row) for row in result]


def report_totals(rows):
    incoming = sum(row.cents for row in rows if row.cents > 0)
    outgoing = -sum(row.cents for row in rows if row.cents < 0)
    return incoming, outgoing, incoming - outgoing


def import_sources(connection, rows):
    results = {}
    for import_id in sorted({row.import_id for row in rows if row.import_id is not None}):
        source = connection.execute("SELECT filename,digest,imported_at,mapping,skipped,duplicates FROM csv_imports WHERE id=?", (import_id,)).fetchone()
        if source:
            name, digest, added, mapping, skipped, duplicates = source
            results[import_id] = {"datei": name, "sha256": digest, "importiert": added,
                                  "spaltenzuordnung": json.loads(mapping), "nicht_lesbare_zeilen": skipped,
                                  "identische_buchungsschluessel": duplicates}
    return results


def report_issues(rows, sources, cashier):
    issues = []
    if not cashier:
        issues.append("Name des Betriebs ergänzen, damit der Ausdruck eindeutig zugeordnet werden kann.")
    if not rows:
        issues.append("Für diesen Zeitraum sind keine Buchungen vorhanden. Prüfe, ob noch ein Export fehlt.")
    missing = sum(row.import_id is None for row in rows)
    if missing:
        issues.append(f"{missing} Buchungen haben keine verknüpfte Originaldatei. Suche den zugehörigen Bank- oder Plattformexport.")
    skipped = sum(info["nicht_lesbare_zeilen"] for info in sources.values())
    if skipped:
        issues.append(f"{skipped} Datenzeilen in den gesamten Originalimporten wurden nicht gelesen. Gleiche die CSV-Exporte ab.")
    duplicates = sum(info["identische_buchungsschluessel"] for info in sources.values())
    if duplicates:
        issues.append(f"{duplicates} Importzeilen hatten bereits vorhandene Buchungsschlüssel. Prüfe, ob es echte Mehrfachimporte oder mehrere gleichlautende Buchungen sind.")
    return issues


def report_reference(year, month, source, rows, sources, cashier):
    material = [CURRENT_VERSION, year, month, source, [asdict(row) for row in rows], sources, cashier]
    return hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16].upper()


def create_report(year, month, source, rows, sources, report_id, cashier, include_details, print_on_load=False):
    title = f"Monatsübersicht · {MONTHS[month - 1]} {year}" if month else f"Jahresübersicht · {year}"
    incoming, outgoing, balance = report_totals(rows)
    month_table = ""
    if month is None:
        buckets = [[] for _ in MONTHS]
        for row in rows:
            buckets[int(row.booked[5:7]) - 1].append(row)
        month_rows = ""
        for name, entries in zip(MONTHS, buckets):
            values = report_totals(entries)
            numbers = "".join(f'<td class="amount">{escape(euro(value))}</td>' for value in values)
            month_rows += f"<tr><th scope='row'>{name}</th><td>{len(entries)}</td>{numbers}</tr>"
        month_table = ("<h2>Monatssummen</h2><table><thead><tr><th>Monat</th><th>Buchungen</th>"
                       "<th>Zuflüsse</th><th>Abflüsse</th><th>Saldo</th></tr></thead>"
                       f"<tbody>{month_rows}</tbody></table>")
    details = ""
    if include_details and rows:
        detail_rows = []
        for row in rows:
            booked_date = date.fromisoformat(row.booked).strftime("%d.%m.%Y")
            reference = (f"Import {row.import_id}, Zeile {row.line}" if row.import_id is not None
                         else f"{row.source} · Original nicht verknüpft")
            if row.link == "Nachträglich zugeordnet":
                reference += " · nachträglich zugeordnet"
            detail_rows.append(f"<tr><td>{row.id}</td><td>{booked_date}</td><td>{escape(row.description)}</td>"
                               f"<td>{escape(reference)}</td><td class='amount'>{escape(euro(row.cents))}</td></tr>")
        details = ("<h2>Einzelbuchungen</h2><table><thead><tr><th>ID</th><th>Datum</th>"
                   "<th>Buchungstext</th><th>Herkunft</th><th>Betrag</th></tr></thead>"
                   f"<tbody>{''.join(detail_rows)}</tbody></table>")
    source_rows = []
    for key, info in sources.items():
        mapping = ", ".join(f"{label}: Spalte {item['spalte']} ({item['titel']})"
                            for label, item in info["spaltenzuordnung"].items())
        source_rows.append(f"<tr><td>{key}</td><td>{escape(info['datei'])}<br>{escape(info['importiert'])}</td>"
                           f"<td>{escape(mapping)}<br>Nicht lesbar: {info['nicht_lesbare_zeilen']} · "
                           f"Gleicher Buchungsschlüssel: {info['identische_buchungsschluessel']}"
                           f"<br><small>SHA-256: {escape(info['sha256'])}</small></td></tr>")
    source_table = ("<h2>Importnachweise</h2><table><thead><tr><th>Import-ID</th><th>Datei und Zeit</th>"
                    "<th>Spaltenzuordnung und Kontrolle</th></tr></thead>"
                    f"<tbody>{''.join(source_rows)}</tbody></table>") if source_rows else ""
    issues = report_issues(rows, sources, cashier)
    checklist = ("<h2>Ablagecheck</h2><ul>" + "".join(f"<li>{escape(value)}</li>" for value in issues) + "</ul>"
                 if issues else "<h2>Ablagecheck</h2><p>Bei den automatischen Importprüfungen sind keine offenen Punkte aufgefallen.</p>")
    empty = "<p>Für diesen Zeitraum sind keine Buchungen in der Auswahl vorhanden.</p>" if not rows else ""
    print_script = "<script>window.addEventListener('load', () => window.print(), {once: true})</script>" if print_on_load else ""
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8"><title>{escape(title)} | Steuerhelfer</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
@page {{ size: A4; margin: 15mm; }}
* {{ box-sizing: border-box; }}
body {{ font: 10.5pt/1.45 'Segoe UI', sans-serif; color: #17283e; margin: auto; max-width: 190mm; padding: 18px; }}
h1 {{ font-size: 24pt; margin: 8px 0 4px; }}
h2 {{ font-size: 14pt; margin: 22px 0 7px; break-after: avoid; }}
p {{ margin: 5px 0; }}
header {{ border-bottom: 2px solid #006c66; padding-bottom: 12px; }}
.summary {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 14px 0; }}
.summary div {{ border: 1px solid #c8d6df; padding: 8px; }}
.summary strong {{ display: block; font-size: 14pt; }}
table {{ width: 100%; border-collapse: collapse; }}
thead {{ display: table-header-group; }}
th, td {{ text-align: left; vertical-align: top; border-bottom: 1px solid #c8d6df; padding: 6px; overflow-wrap: anywhere; }}
thead th {{ border-bottom: 2px solid #628281; }}
tr {{ break-inside: avoid; }}
.amount {{ white-space: nowrap; text-align: right; font-variant-numeric: tabular-nums; }}
.note {{ color: #415569; font-size: 9.5pt; }}
button {{ font: inherit; padding: 7px 12px; cursor: pointer; }}
@media print {{ body {{ max-width: none; padding: 0; }} .screen-only {{ display: none; }} }}
</style></head>
<body>
<p class="screen-only"><button onclick="window.print()">Drucken / als PDF speichern</button></p>
<header><strong>Steuerhelfer · Buchungsübersicht für die Ablage</strong><h1>{escape(title)}</h1>
<p>{escape(cashier or 'Betrieb nicht angegeben')} · {len(rows)} Buchungen · {escape(source or 'Alle Importdateien')}</p>
<p class="note">Bericht {escape(report_id)} · erstellt am {datetime.now().astimezone():%d.%m.%Y %H:%M %z} · Steuerhelfer {escape(CURRENT_VERSION)}</p></header>
<div class="summary">
<div>Zuflüsse<strong>{escape(euro(incoming))}</strong></div>
<div>Abflüsse<strong>{escape(euro(outgoing))}</strong></div>
<div>Saldo<strong>{escape(euro(balance))}</strong></div>
</div>
<p class="note">Grundlage: importierte Buchungszeilen in der Auswahl. Der Saldo ist eine Rechengröße der ausgewählten Buchungen. Prüfbericht für die Ablage; steuerliche Zuordnung, Vollständigkeit und elektronische Originale separat prüfen.</p>
{checklist}{empty}{month_table}{source_table}{details}{print_script}
</body></html>"""


def create_review_bundle(target, connection, year, month, import_name, rows, sources, report_id, cashier, attachments):
    target = Path(target)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".Steuerhelfer-", suffix=".zip", delete=False) as temp:
        temporary = Path(temp.name)
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as bundle:
            report = create_report(year, month, import_name, rows, sources, report_id, cashier, include_details=True)
            bundle.writestr("Buchungsuebersicht.html", report)
            files = []
            for key, info in sources.items():
                digest = info["sha256"]
                stored = connection.execute("SELECT payload FROM csv_originals WHERE digest=?", (digest,)).fetchone()
                if not stored or hashlib.sha256(stored[0]).hexdigest() != digest:
                    raise ValueError(f"Original zum Import {key} fehlt oder stimmt nicht mit seiner Prüfsumme überein.")
                name = f"originale/{key}-{Path(info['datei']).name}"
                bundle.writestr(name, stored[0])
                files.append({"datei": name, "sha256": digest, "import_id": key})
            for index, file in enumerate(attachments, 1):
                path = Path(file)
                name = f"belege/{index:03d}-{path.name}"
                digest = hashlib.sha256()
                with path.open("rb") as source, bundle.open(name, "w") as copy:
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(block)
                        copy.write(block)
                files.append({"datei": name, "sha256": digest.hexdigest(), "zuordnung": "Für diesen Bericht ausgewählt"})
            data = {
                "format_version": 1, "steuerhelfer_version": CURRENT_VERSION, "bericht_id": report_id,
                "erstellt": datetime.now().astimezone().isoformat(timespec="seconds"),
                "betrieb": cashier, "jahr": year, "monat": month, "importdatei_filter": import_name,
                "betraege": "Euro-Cent", "buchungen": [asdict(row) for row in rows],
                "importe": sources, "dateien": files,
                "buchungen_ohne_original": [row.id for row in rows if row.import_id is None],
                "offene_pruefpunkte": report_issues(rows, sources, cashier),
                "hinweis": "Unveränderte Originaldateien können auch Buchungen aus anderen Zeiträumen enthalten. Zusätzlich ausgewählte Belege sind nicht einzelnen Buchungen zugeordnet.",
            }
            bundle.writestr("Buchungen-und-Nachweise.json", json.dumps(data, ensure_ascii=False, indent=2))
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def open_bookings_report(parent, connection, preferred_year):
    years = {str(preferred_year), str(date.today().year)}
    years.update(year for (year,) in connection.execute("SELECT DISTINCT substr(tx_date, 1, 4) FROM transactions")
                 if year.isdigit() and 1 <= int(year) < 9999)
    dialog = tk.Toplevel(parent)
    dialog.title("Buchungsübersicht drucken")
    dialog.transient(parent.winfo_toplevel())
    dialog.grab_set()
    panel = ttk.Frame(dialog, padding=18)
    panel.pack(fill="both", expand=True)
    ttk.Label(panel, text="Buchungsübersicht für die Ablage", font=("Segoe UI Semibold", 17)).pack(anchor="w")
    ttk.Label(panel, text="Wähle einen Zeitraum für den Ausdruck. Das Prüfarchiv enthält die verknüpften elektronischen Originale und maschinenlesbare Buchungsdaten.", style="Muted.TLabel", wraplength=560, justify="left").pack(anchor="w", pady=(4, 12))
    fields = ttk.Frame(panel)
    fields.pack(fill="x")
    year_pick = ttk.Combobox(fields, state="readonly", values=sorted(years, reverse=True), width=12)
    year_pick.set(str(preferred_year))
    period = ttk.Combobox(fields, state="readonly", values=(YEAR_REPORT, *MONTHS), width=30)
    period.current(0)
    source = ttk.Combobox(fields, state="readonly", width=39)
    cashier = ttk.Entry(fields, width=39)
    for row, (label, widget) in enumerate((("Steuerjahr", year_pick), ("Zeitraum", period), ("Importdatei", source), ("Betrieb / Name", cashier))):
        ttk.Label(fields, text=label).grid(row=row, column=0, sticky="w", padx=(0, 9), pady=4)
        widget.grid(row=row, column=1, sticky="ew", pady=4)
    HelpIcon(fields, "Importdatei", "Wähle eine einzelne Datei, falls mehrere Exporte dieselben Buchungen enthalten können.").grid(row=2, column=2, padx=4)
    details = tk.BooleanVar(master=dialog, value=True)
    ttk.Checkbutton(panel, text="Einzelbuchungen mitdrucken (empfohlen für die Ablage)", variable=details).pack(anchor="w", pady=(8, 4))
    summary = ttk.Label(panel, style="Muted.TLabel", wraplength=560, justify="left")
    summary.pack(anchor="w", pady=(4, 9))
    alerts = ttk.Label(panel, style="Muted.TLabel", wraplength=560, justify="left")
    alerts.pack(anchor="w", pady=(0, 7))
    sources = []
    attachments = ()

    def selection():
        return int(year_pick.get()), period.current() or None, sources[source.current() - 1] if source.current() > 0 else None

    def refresh_summary(_event=None):
        rows = report_rows(connection, *selection())
        incoming, outgoing, balance = report_totals(rows)
        summary.configure(text=f"{len(rows)} Buchungen · Zuflüsse {euro(incoming)} · Abflüsse {euro(outgoing)} · Saldo {euro(balance)}")
        issues = report_issues(rows, import_sources(connection, rows), cashier.get().strip())
        alerts.configure(text="\n".join(f"• {issue}" for issue in issues) if issues else "Automatische Importprüfungen: keine offenen Punkte.")

    def refresh_filters(_event=None):
        year, month, _ = selection()
        sources[:] = sorted({row.source for row in report_rows(connection, year, month)}, key=str.casefold)
        source.configure(values=("Alle Importdateien", *sources))
        source.current(0)
        refresh_summary()

    def export(mode):
        year, month, import_name = selection()
        rows = report_rows(connection, year, month, import_name)
        originals = import_sources(connection, rows)
        business = cashier.get().strip()
        report_id = report_reference(year, month, import_name, rows, originals, business)
        period_name = f"{year}-{month:02d}" if month else str(year)
        try:
            if mode == "print":
                html = create_report(year, month, import_name, rows, originals, report_id, business, details.get(), print_on_load=True)
                report_dir = Path(tempfile.mkdtemp(prefix="Steuerhelfer-Druck-"))
                report_path = report_dir / "Buchungsuebersicht.html"
                report_path.write_text(html, encoding="utf-8")
                if not webbrowser.open(report_path.as_uri()):
                    messagebox.showwarning("Druckvorschau", "Der Standardbrowser konnte nicht geöffnet werden. Die Druckübersicht liegt auch im ZIP-Prüfarchiv.", parent=dialog)
            else:
                target = filedialog.asksaveasfilename(parent=dialog, initialfile=f"Steuerhelfer-Pruefarchiv-{period_name}.zip",
                                                      defaultextension=".zip", filetypes=(("ZIP-Prüfarchiv", "*.zip"),))
                if target:
                    create_review_bundle(target, connection, year, month, import_name, rows, originals, report_id, business, attachments)
                    messagebox.showinfo("Prüfarchiv gespeichert", f"Bericht {report_id}\n{len(originals)} verknüpfte CSV-Importe · {len(attachments)} zusätzlich gewählte Belege", parent=dialog)
        except (OSError, ValueError) as error:
            messagebox.showerror("Druckbericht", f"Die Datei konnte nicht erstellt werden. {error}", parent=dialog)

    def choose_attachments():
        nonlocal attachments
        chosen = filedialog.askopenfilenames(parent=dialog, title="Belege für das Prüfarchiv auswählen")
        if chosen:
            attachments = chosen
            attachments_button.configure(text=f"Belege wählen ({len(attachments)})")
            reset_button.state(["!disabled"])

    def reset_attachments():
        nonlocal attachments
        attachments = ()
        attachments_button.configure(text="Belege wählen (0)")
        reset_button.state(["disabled"])

    supporting = ttk.Frame(panel)
    supporting.pack(fill="x", pady=(2, 6))
    attachments_button = ttk.Button(supporting, text="Belege wählen (0)", command=choose_attachments)
    attachments_button.pack(side="left")
    reset_button = ttk.Button(supporting, text="Auswahl leeren", command=reset_attachments, state="disabled")
    reset_button.pack(side="left", padx=6)
    HelpIcon(supporting, "Digitale Originale", "Nur die ausgewählten Belege werden zusätzlich ins ZIP kopiert. Originale der verknüpften Buchungen werden vollständig übernommen, auch wenn sie weitere Monate enthalten.").pack(side="left")

    actions = ttk.Frame(panel)
    actions.pack(fill="x", pady=(6, 0))
    ttk.Button(actions, text="Prüfarchiv speichern", command=lambda: export("archive")).pack(side="left")
    ttk.Button(actions, text="Drucken / PDF", style="Primary.TButton", command=lambda: export("print")).pack(side="right")
    year_pick.bind("<<ComboboxSelected>>", refresh_filters)
    period.bind("<<ComboboxSelected>>", refresh_filters)
    source.bind("<<ComboboxSelected>>", refresh_summary)
    cashier.bind("<FocusOut>", refresh_summary)
    dialog.bind("<Escape>", lambda _event: dialog.destroy())
    refresh_filters()
