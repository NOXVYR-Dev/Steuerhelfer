"""Lokaler Steuerhelfer-Prototyp. Alle Daten bleiben auf diesem PC."""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


ROOT = Path(__file__).resolve().parent
APP_HOME = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Steuerhelfer"
DATA = APP_HOME / "data"
DOCS = DATA / "documents"
DB = DATA / "steuerhelfer.sqlite3"

from updater import CURRENT_VERSION, download_and_install, get_update


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY, tx_date TEXT NOT NULL, description TEXT NOT NULL,
            amount_cents INTEGER NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(tx_date, description, amount_cents, source)
        );
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY, filename TEXT NOT NULL, stored_path TEXT NOT NULL,
            imported_at TEXT NOT NULL, extracted_text TEXT NOT NULL DEFAULT '',
            UNIQUE(filename, stored_path)
        );
        CREATE TABLE IF NOT EXISTS deadlines (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, due_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Offen', note TEXT NOT NULL DEFAULT '',
            source_document INTEGER, FOREIGN KEY(source_document) REFERENCES documents(id)
        );
    """)
    conn.commit()
    return conn


def parse_amount(value: str) -> int:
    value = re.sub(r"[^0-9,.-]", "", value.strip())
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    amount = Decimal(value)
    return int((amount * 100).quantize(Decimal("1")))


def display_money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100:,}".replace(",", ".") + f",{cents % 100:02d} EUR"


def normalize_date(value: str) -> str:
    value = value.strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value[:10], fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"Datum nicht erkannt: {value}")


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Steuerhelfer - Windows-App")
        self.geometry("1050x690")
        self.minsize(850, 560)
        self.conn = connect()
        APP_HOME.mkdir(parents=True, exist_ok=True)
        summary_path = DATA / "drive_summary.json"
        seed_summary = ROOT / "data" / "drive_summary.json"
        if not summary_path.exists() and seed_summary.exists():
            shutil.copy2(seed_summary, summary_path)
        self.style = ttk.Style(self)
        try:
            self.style.theme_use("vista")
        except tk.TclError:
            pass
        self._build()
        self.refresh_all()
        self.after(2500, lambda: self.check_for_updates(manual=False))

    def _build(self) -> None:
        header = ttk.Frame(self, padding=(18, 14))
        header.pack(fill="x")
        ttk.Label(header, text="Steuerhelfer", font=("Segoe UI", 20, "bold")).pack(side="left")
        ttk.Label(header, text="Deine Unterlagen bleiben auf diesem PC.", foreground="#52606d").pack(side="right", pady=8)
        self.update_button = ttk.Button(header, text="Auf Updates pruefen", command=lambda: self.check_for_updates(manual=True))
        self.update_button.pack(side="right", padx=12)
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.overview = ttk.Frame(self.tabs, padding=18)
        self.bookings = ttk.Frame(self.tabs, padding=14)
        self.letters = ttk.Frame(self.tabs, padding=14)
        self.dates = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(self.overview, text="Ueberblick")
        self.tabs.add(self.bookings, text="Buchungen")
        self.tabs.add(self.letters, text="Schreiben")
        self.tabs.add(self.dates, text="Fristen")
        self._build_overview()
        self._build_bookings()
        self._build_letters()
        self._build_deadlines()

    def _build_overview(self) -> None:
        ttk.Label(self.overview, text="Drive-Auswertung aus dem Gewerbeordner", font=("Segoe UI", 15, "bold")).pack(anchor="w")
        ttk.Label(self.overview, text="Gesichtete Drive-Zahlen. Vor Erklaerungen mit Originalunterlagen abgleichen.", wraplength=900).pack(anchor="w", pady=(6, 14))
        ttk.Button(self.overview, text="Drive-Auswertung laden", command=self.import_drive_summary).pack(anchor="w", pady=(0, 10))
        self.summary_cards = ttk.Frame(self.overview)
        self.summary_cards.pack(fill="x", pady=(0, 14))
        self.review_box = tk.Text(self.overview, height=13, wrap="word", font=("Segoe UI", 10), relief="solid", borderwidth=1)
        self.review_box.pack(fill="both", expand=True)
        self.review_box.configure(state="disabled")
        ttk.Label(self.overview, text="Hinweis: Das Programm berechnet keine Steuer und sendet nichts ans Finanzamt oder ELSTER.", foreground="#8a4b08", wraplength=900).pack(anchor="w", pady=(12, 0))

    def _build_bookings(self) -> None:
        bar = ttk.Frame(self.bookings)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Button(bar, text="CSV importieren", command=self.import_csv).pack(side="left")
        ttk.Button(bar, text="Aktualisieren", command=self.refresh_transactions).pack(side="left", padx=8)
        ttk.Label(bar, text="CSV-Datei: Kontoauszug oder Plattformexport").pack(side="right")
        cols = ("date", "description", "amount", "source")
        self.tx_tree = ttk.Treeview(self.bookings, columns=cols, show="headings")
        for key, title, width in (("date", "Datum", 115), ("description", "Buchungstext", 500), ("amount", "Betrag", 130), ("source", "Importdatei", 220)):
            self.tx_tree.heading(key, text=title)
            self.tx_tree.column(key, width=width, anchor="e" if key == "amount" else "w")
        self.tx_tree.pack(fill="both", expand=True)
        self.tx_status = ttk.Label(self.bookings, text="")
        self.tx_status.pack(anchor="w", pady=(8, 0))

    def _build_letters(self) -> None:
        bar = ttk.Frame(self.letters)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Button(bar, text="Schreiben importieren", command=self.import_document).pack(side="left")
        ttk.Label(bar, text="PDF or TXT can be read locally. Images are stored; OCR is not included yet.").pack(side="right")
        self.doc_tree = ttk.Treeview(self.letters, columns=("name", "date", "status"), show="headings", height=8)
        for key, title, width in (("name", "Datei", 500), ("date", "Importiert", 150), ("status", "Text erkannt", 160)):
            self.doc_tree.heading(key, text=title)
            self.doc_tree.column(key, width=width, anchor="w")
        self.doc_tree.pack(fill="x")
        ttk.Label(self.letters, text="Extracted text and date candidates. Review and add deadlines manually:", wraplength=900).pack(anchor="w", pady=(14, 6))
        self.doc_text = tk.Text(self.letters, height=15, wrap="word", font=("Segoe UI", 10), relief="solid", borderwidth=1)
        self.doc_text.pack(fill="both", expand=True)
        self.doc_tree.bind("<<TreeviewSelect>>", self.show_document)

    def _build_deadlines(self) -> None:
        bar = ttk.Frame(self.dates)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Button(bar, text="Frist hinzufegen", command=self.add_deadline).pack(side="left")
        ttk.Button(bar, text="Als erledigt markieren", command=self.complete_deadline).pack(side="left", padx=8)
        self.deadline_tree = ttk.Treeview(self.dates, columns=("due", "title", "status", "note"), show="headings")
        for key, title, width in (("due", "Fellig am", 125), ("title", "Aufgabe", 280), ("status", "Status", 130), ("note", "Notiz / Herkunft", 420)):
            self.deadline_tree.heading(key, text=title)
            self.deadline_tree.column(key, width=width, anchor="w")
        self.deadline_tree.pack(fill="both", expand=True)
        ttk.Label(self.dates, text="Alte Schreiben aus dem Ordner werden nicht automatisch als offene Fristen eingetragen.", foreground="#52606d").pack(anchor="w", pady=(10, 0))

    def refresh_all(self) -> None:
        self.refresh_summary()
        self.refresh_transactions()
        self.refresh_documents()
        self.refresh_deadlines()

    def import_drive_summary(self) -> None:
        source = filedialog.askopenfilename(title="Drive-Zusammenfassung auswaehlen", filetypes=(("JSON-Dateien", "*.json"),))
        if not source:
            return
        try:
            data = json.loads(Path(source).read_text(encoding="utf-8-sig"))
            if not isinstance(data.get("years"), list) or not isinstance(data.get("review_items"), list):
                raise ValueError("Die Datei ist keine Steuerhelfer-Drive-Zusammenfassung.")
            DATA.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, DATA / "drive_summary.json")
            self.refresh_summary()
            messagebox.showinfo("Drive-Auswertung geladen", "Die Zusammenfassung liegt jetzt lokal im Benutzerprofil.")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            messagebox.showerror("Import fehlgeschlagen", str(exc))

    def refresh_summary(self) -> None:
        for child in self.summary_cards.winfo_children():
            child.destroy()
        path = DATA / "drive_summary.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        years_data = data.get("years", {})
        years = {str(item.get("year")): item for item in years_data} if isinstance(years_data, list) else years_data
        cards = []
        for year in ("2023", "2024", "2025"):
            info = years.get(year, {})
            revenue = self.money_text(info.get("revenue"))
            expenses = self.money_text(info.get("expenses"))
            profit = self.money_text(info.get("profit"))
            if year == "2023":
                value = f"Ergebnis: {profit}"
                detail = f"Einkommensteuer-Erstattung: {self.money_text(info.get('income_tax_refund'))}"
            elif year == "2024":
                value = f"Gewinn: {profit}"
                detail = f"Einnahmen {revenue} | Ausgaben {expenses} | ESt-Erstattung {self.money_text(info.get('income_tax_refund'))}"
            else:
                value = f"Vorlaeufiges Ergebnis: {profit}"
                detail = f"BWA: Einnahmen {revenue} | Ausgaben {expenses}"
            cards.append((year, value, detail))
        for i, (year, value, detail) in enumerate(cards):
            card = ttk.LabelFrame(self.summary_cards, text=year, padding=12)
            card.grid(row=0, column=i, sticky="nsew", padx=(0, 10))
            ttk.Label(card, text=value, font=("Segoe UI", 13, "bold")).pack(anchor="w")
            ttk.Label(card, text=detail, wraplength=390).pack(anchor="w", pady=(5, 0))
            self.summary_cards.columnconfigure(i, weight=1)
        items = data.get("review_items", [])
        text = "\n".join(f"- {item.get('title', '') }: {item.get('detail', '')}" if isinstance(item, dict) else f"- {item}" for item in items) or "Drive-Zusammenfassung nicht gefunden."
        history = data.get("historical_deadlines", [])
        if history:
            text += "\n\nHistorische Fristen (bereits erledigt):\n" + "\n".join(f"- {item['due_date']}: {item['title']} - {item['note']}" for item in history)
        notes = data.get("notes", [])
        if notes:
            text += "\n\nHinweise aus der Durchsicht:\n" + "\n".join(f"- {item}" for item in notes)
        self.review_box.configure(state="normal")
        self.review_box.delete("1.0", "end")
        self.review_box.insert("1.0", text)
        self.review_box.configure(state="disabled")

    @staticmethod
    def money_text(value) -> str:
        if value is None:
            return "e"
        cents = int((Decimal(str(value)) * 100).quantize(Decimal("1")))
        return display_money(cents)

    def check_for_updates(self, manual: bool = True) -> None:
        self.update_button.configure(state="disabled", text="Suche nach Updates...")
        def worker() -> None:
            try:
                result = get_update()
                error = None
            except Exception as exc:
                result, error = None, str(exc)
            self.after(0, lambda: self._finish_update_check(result, error, manual))
        threading.Thread(target=worker, daemon=True).start()

    def _finish_update_check(self, update: dict | None, error: str | None, manual: bool) -> None:
        self.update_button.configure(state="normal", text="Auf Updates pruefen")
        if error:
            if manual:
                messagebox.showerror("Update-Pruefung", f"Die Updates konnten nicht abgerufen werden.\n\n{error}")
            return
        if not update:
            if manual:
                messagebox.showinfo("Update-Pruefung", f"Du verwendest Version {CURRENT_VERSION}. Es ist kein neueres Update verfuegbar.")
            return
        if not messagebox.askyesno("Update verfuegbar", f"Version {update['version']} ist verfuegbar. Jetzt herunterladen und installieren?"):
            return
        self.update_button.configure(state="disabled", text="Update wird geladen...")
        def install_worker() -> None:
            try:
                download_and_install(update["download_url"], self)
            except Exception as exc:
                self.after(0, lambda: self._show_update_error(str(exc)))
        threading.Thread(target=install_worker, daemon=True).start()

    def _show_update_error(self, error: str) -> None:
        self.update_button.configure(state="normal", text="Auf Updates pruefen")
        messagebox.showerror("Update fehlgeschlagen", error)

    def import_csv(self) -> None:
        file = filedialog.askopenfilename(title="CSV auswehlen", filetypes=(("CSV-Dateien", "*.csv"), ("Alle Dateien", "*.*")))
        if not file:
            return
        try:
            raw = Path(file).read_bytes()
            text = raw.decode("utf-8-sig")
            try:
                dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,\t,")
            except csv.Error:
                dialect = csv.excel
            rows = list(csv.reader(text.splitlines(), dialect))
            rows = [r for r in rows if any(cell.strip() for cell in r)]
            if len(rows) < 2:
                raise ValueError("Die CSV enthelt keine Datenzeilen.")
            self.map_csv(Path(file), rows)
        except (OSError, UnicodeDecodeError, csv.Error, ValueError) as exc:
            messagebox.showerror("CSV-Import", str(exc))

    def map_csv(self, path: Path, rows: list[list[str]]) -> None:
        headers = rows[0]
        dialog = tk.Toplevel(self)
        dialog.title("CSV-Spalten zuordnen")
        dialog.transient(self)
        dialog.grab_set()
        ttk.Label(dialog, text="Welche Spalten enthalten Datum, Buchungstext und Betrag?").grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=14)
        options = [f"{i}: {h}" for i, h in enumerate(headers)]
        vars_ = []
        for row, label in enumerate(("Datum", "Buchungstext", "Betrag"), start=1):
            ttk.Label(dialog, text=label).grid(row=row, column=0, sticky="w", padx=14, pady=5)
            var = tk.StringVar(value=options[min(row - 1, len(options) - 1)])
            ttk.Combobox(dialog, textvariable=var, values=options, state="readonly", width=48).grid(row=row, column=1, padx=14, pady=5)
            vars_.append(var)
        def commit() -> None:
            try:
                indices = [int(v.get().split(":", 1)[0]) for v in vars_]
                imported = 0
                skipped = 0
                with self.conn:
                    for row in rows[1:]:
                        if max(indices) >= len(row):
                            skipped += 1
                            continue
                        try:
                            tx_date = normalize_date(row[indices[0]])
                            desc = row[indices[1]].strip() or "(ohne Buchungstext)"
                            cents = parse_amount(row[indices[2]])
                        except (ValueError, InvalidOperation):
                            skipped += 1
                            continue
                        cur = self.conn.execute("INSERT OR IGNORE INTO transactions(tx_date,description,amount_cents,source,created_at) VALUES(?,?,?,?,?)", (tx_date, desc, cents, path.name, datetime.now().isoformat(timespec="seconds")))
                        imported += cur.rowcount
                dialog.destroy()
                self.refresh_transactions()
                messagebox.showinfo("Import abgeschlossen", f"{imported} Buchungen ebernommen; {skipped} Zeilen ebersprungen oder bereits vorhanden.")
            except Exception as exc:
                messagebox.showerror("CSV-Import", str(exc), parent=dialog)
        ttk.Button(dialog, text="Importieren", command=commit).grid(row=4, column=1, sticky="e", padx=14, pady=14)

    def refresh_transactions(self) -> None:
        if not hasattr(self, "tx_tree"):
            return
        self.tx_tree.delete(*self.tx_tree.get_children())
        rows = self.conn.execute("SELECT tx_date,description,amount_cents,source FROM transactions ORDER BY tx_date DESC,id DESC").fetchall()
        for row in rows:
            self.tx_tree.insert("", "end", values=(row[0], row[1], display_money(row[2]), row[3]))
        total = sum(row[2] for row in self.conn.execute("SELECT amount_cents FROM transactions"))
        self.tx_status.configure(text=f"{len(rows)} Buchungen | Saldo der importierten Buchungen: {display_money(total)}")

    def import_document(self) -> None:
        file = filedialog.askopenfilename(title="Schreiben auswehlen", filetypes=(("Dokumente", "*.pdf *.txt *.png *.jpg *.jpeg"), ("Alle Dateien", "*.*")))
        if not file:
            return
        source = Path(file)
        DOCS.mkdir(parents=True, exist_ok=True)
        dest = DOCS / source.name
        if dest.exists():
            dest = DOCS / f"{source.stem}_{datetime.now():%Y%m%d_%H%M%S}{source.suffix}"
        try:
            shutil.copy2(source, dest)
            extracted = ""
            if source.suffix.lower() == ".txt":
                extracted = dest.read_text(encoding="utf-8", errors="replace")
            elif source.suffix.lower() == ".pdf":
                try:
                    from pypdf import PdfReader
                    extracted = "\n".join(page.extract_text() or "" for page in PdfReader(str(dest)).pages)
                except ImportError:
                    extracted = "PDF gesichert. Fer Texterkennung bitte pypdf installieren: pip install pypdf"
                except Exception as exc:
                    extracted = f"PDF gesichert, Text konnte nicht gelesen werden: {exc}"
            else:
                extracted = "Bild lokal gesichert. Texterkennung (OCR) ist im Prototyp noch nicht enthalten."
            with self.conn:
                self.conn.execute("INSERT INTO documents(filename,stored_path,imported_at,extracted_text) VALUES(?,?,?,?)", (source.name, str(dest), datetime.now().isoformat(timespec="seconds"), extracted))
            self.refresh_documents()
            messagebox.showinfo("Schreiben importiert", "Die Datei wurde lokal abgelegt. Erkannte Fristen sind nur Hinweise und messen gepreft werden.")
        except (OSError, sqlite3.Error) as exc:
            messagebox.showerror("Import fehlgeschlagen", str(exc))

    def refresh_documents(self) -> None:
        if not hasattr(self, "doc_tree"):
            return
        self.doc_tree.delete(*self.doc_tree.get_children())
        for row in self.conn.execute("SELECT id,filename,imported_at,extracted_text FROM documents ORDER BY id DESC"):
            status = "Text vorhanden" if row[3].strip() and not row[3].startswith(("PDF gesichert.", "Bild lokal")) else "kein Text/OCR"
            self.doc_tree.insert("", "end", iid=str(row[0]), values=(row[1], row[2][:10], status))

    def show_document(self, _event=None) -> None:
        selected = self.doc_tree.selection()
        if not selected:
            return
        row = self.conn.execute("SELECT extracted_text FROM documents WHERE id=?", (int(selected[0]),)).fetchone()
        extracted = row[0] if row else ""
        dates = sorted(set(re.findall(r"\b(?:0?[1-9]|[12]\d|3[01])[./](?:0?[1-9]|1[0-2])[./](?:20\d{2})\b", extracted)))
        hint = "\n\nDates found in text (please review): " + (", ".join(dates) if dates else "none found")
        self.doc_text.delete("1.0", "end")
        self.doc_text.insert("1.0", extracted[:20000] + hint)

    def refresh_deadlines(self) -> None:
        if not hasattr(self, "deadline_tree"):
            return
        self.deadline_tree.delete(*self.deadline_tree.get_children())
        for row in self.conn.execute("SELECT id,due_date,title,status,note FROM deadlines ORDER BY due_date"):
            self.deadline_tree.insert("", "end", iid=str(row[0]), values=(row[1], row[2], row[3], row[4]))

    def add_deadline(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("Frist eintragen")
        dialog.transient(self)
        dialog.grab_set()
        fields = {}
        for idx, (key, label, default) in enumerate((("title", "Aufgabe", ""), ("due", "Fellig am (TT.MM.JJJJ)", ""), ("note", "Notiz / Herkunft", ""))):
            ttk.Label(dialog, text=label).grid(row=idx, column=0, sticky="w", padx=12, pady=6)
            var = tk.StringVar(value=default)
            ttk.Entry(dialog, textvariable=var, width=48).grid(row=idx, column=1, padx=12, pady=6)
            fields[key] = var
        def save() -> None:
            try:
                due = normalize_date(fields["due"].get())
                if not fields["title"].get().strip():
                    raise ValueError("Bitte eine Aufgabe eintragen.")
                with self.conn:
                    self.conn.execute("INSERT INTO deadlines(title,due_date,note) VALUES(?,?,?)", (fields["title"].get().strip(), due, fields["note"].get().strip()))
                dialog.destroy()
                self.refresh_deadlines()
            except ValueError as exc:
                messagebox.showerror("Frist", str(exc), parent=dialog)
        ttk.Button(dialog, text="Speichern", command=save).grid(row=3, column=1, sticky="e", padx=12, pady=12)

    def complete_deadline(self) -> None:
        selected = self.deadline_tree.selection()
        if not selected:
            messagebox.showinfo("Fristen", "Bitte zuerst eine Frist auswehlen.")
            return
        with self.conn:
            self.conn.execute("UPDATE deadlines SET status='Erledigt' WHERE id=?", (int(selected[0]),))
        self.refresh_deadlines()


if __name__ == "__main__":
    App().mainloop()




