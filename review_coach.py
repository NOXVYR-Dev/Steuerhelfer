"""Use the local import inventory to guide the user's own completeness check."""

import json
import re
import tkinter as tk
import webbrowser
from dataclasses import dataclass
from tkinter import ttk

from ui_theme import INK, MINT, MUTED, PAPER, TEAL, current_color, recolor


BELEG = ("Rechnung", "Rechnung / Beleg", "Kassenbeleg")
PLATFORM = ("Etsy-Abrechnung", "Twitch-Abrechnung", "Spreadshirt-Abrechnung", "Plattformabrechnung")


@dataclass(frozen=True)
class Check:
    key: str
    title: str
    tip: str
    evidence: str
    stamp: tuple


def build_checks(conn, year, answers):
    start, end = f"{year}-01-01", f"{int(year) + 1}-01-01"
    count, outgoing, newest, debit_total = conn.execute(
        """SELECT COUNT(*), COUNT(CASE WHEN amount_cents<0 THEN 1 END),
                  COALESCE(MAX(id), 0), COALESCE(SUM(CASE WHEN amount_cents<0 THEN amount_cents END), 0)
             FROM transactions WHERE tx_date>=? AND tx_date<?""",
        (start, end),
    ).fetchone()
    month_rows = conn.execute(
        "SELECT DISTINCT substr(tx_date, 6, 2) FROM transactions WHERE tx_date>=? AND tx_date<?",
        (start, end),
    ).fetchall()
    docs = conn.execute(
        """SELECT id, filename, display_title, category FROM documents
           WHERE trashed_at IS NULL AND category IN (?,?,?,?,?,?,?,?) ORDER BY id""", (*BELEG, *PLATFORM, "Twitch-Analyse"),
    ).fetchall()
    year_token = re.compile(r"(?<!\d)" + re.escape(year) + r"(?!\d)")
    receipts_in_archive = [row for row in docs if row[3] in BELEG]
    named_for_year = [row for row in receipts_in_archive if year_token.search(f"{row[1]} {row[2]}")]
    platforms = [row for row in docs if row[3] in PLATFORM]
    twitch_analytics = [row for row in docs if row[3] == "Twitch-Analyse"]
    platform_tip = "Wenn ihr Etsy, Twitch oder Spreadshirt genutzt habt, vergleicht den Plattformexport mit der Bankauszahlung. Prüft, ob dieselbe Zahlung in beiden Dateien auftaucht."
    if twitch_analytics:
        platform_tip += " Zur Twitch-Analyse bitte zusätzlich den Auszahlungsverlauf und den tatsächlichen Zahlungseingang heranziehen."
    receipts, expenses = answers.get("receipts", ""), answers.get("expenses", "")
    cashflow_stamp = (count, outgoing, newest, debit_total, receipts, expenses)
    evidence = f"{outgoing} CSV-Abflüsse im Steuerjahr {year}." if count else f"Für {year} sind bisher keine CSV-Buchungen erfasst."
    checks = [
        Check("purchases", "Habt ihr alle betrieblichen Käufe angegeben?",
              "Denkt an Software-Abos, Geräte, Versandmaterial, Shopgebühren und bar oder privat bezahlte Käufe. Bei Telefon und Internet den betrieblichen Anteil prüfen.",
              evidence, cashflow_stamp),
        Check("receipts", "Habt ihr die zugehörigen Belege abgelegt?",
              "Kontoauszug und Rechnung nebeneinander prüfen. Holt fehlende PDFs aus dem Shopkonto oder aus E-Mails nach und zieht sie in die App.",
              f"{len(receipts_in_archive)} Rechnungen oder Belege im Archiv, davon {len(named_for_year)} mit {year} im Titel oder Dateinamen. Das ist noch kein Abgleich mit einzelnen Käufen.",
              (tuple(row[0] for row in receipts_in_archive), tuple(row[0] for row in named_for_year), newest, count)),
        Check("platforms", "Sind Verkäufe, Gebühren und Erstattungen erfasst?",
              platform_tip,
              f"{len(platforms)} erkannte Plattformabrechnungen im Archiv, über alle Jahre.",
              (tuple(row[0] for row in platforms), tuple(row[0] for row in twitch_analytics), newest, count, receipts)),
    ]
    if count:
        checks.append(Check("coverage", "Decken die Buchungen euren tatsächlichen Zeitraum ab?",
                            "Wenn das Konto ganzjährig fürs Gewerbe genutzt wurde, prüft auch Monate ohne CSV-Zeilen. Null Buchungen können stimmen.",
                            f"CSV-Buchungen sind für {len(month_rows)} von 12 Monaten im Steuerjahr {year} vorhanden.",
                            (tuple(sorted(row[0] for row in month_rows)), count)))
    if answers.get("employment") == "Ja":
        checks.append(Check("employment", "Habt ihr eure Unterlagen für die Anlage N geprüft?",
                            "Lohnsteuerbescheinigungen bereitlegen. Denkt je nach Situation an Arbeitsweg, Arbeitstage zu Hause und beruflich genutzte Arbeitsmittel.",
                            "Im Assistenten habt ihr Arbeitslohn angegeben.", (answers.get("employment"),)))
    checks.append(Check("household", "Gab es Arbeiten im Haushalt oder Handwerkerrechnungen?",
                        "Prüft auch die Nebenkostenabrechnung. Bei § 35a EStG kommt es unter anderem auf begünstigte Leistungen, Rechnungen und den Zahlungsnachweis an.",
                        "Nur prüfen, wenn bei euch solche Kosten angefallen sind.", ()))
    return checks


class ReviewCoach:
    def __init__(self, conn):
        self.conn = conn
        self.conn.execute("""CREATE TABLE IF NOT EXISTS review_coach (
            year TEXT NOT NULL, item TEXT NOT NULL, stamp TEXT NOT NULL, PRIMARY KEY(year, item))""")
        self.conn.commit()

    def completed(self, year):
        return dict(self.conn.execute("SELECT item,stamp FROM review_coach WHERE year=?", (year,)))

    @staticmethod
    def signature(check):
        return json.dumps(check.stamp, ensure_ascii=True)

    def pending(self, year, checks):
        complete = self.completed(year)
        return [check for check in checks if complete.get(check.key) != self.signature(check)]

    def set_checked(self, year, check, checked):
        with self.conn:
            if checked:
                self.conn.execute("INSERT OR REPLACE INTO review_coach VALUES (?,?,?)",
                                  (year, check.key, self.signature(check)))
            else:
                self.conn.execute("DELETE FROM review_coach WHERE year=? AND item=?", (year, check.key))

    def show(self, parent, year, checks, refresh, go_to_documents):
        dialog = tk.Toplevel(parent)
        dialog.title(f"Belegcheck · {year}")
        dialog.transient(parent.winfo_toplevel())
        dialog.grab_set()
        panel = ttk.Frame(dialog, padding=18)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text=f"Der kurze Belegcheck für {year}", font=("Segoe UI Semibold", 18)).pack(anchor="w")
        ttk.Label(panel, text="Hakt einen Punkt ab, sobald ihr ihn geprüft habt. Wenn sich die zugrunde liegenden Importe ändern, erscheint der betroffene Punkt erneut.", foreground=MUTED, wraplength=590, justify="left").pack(anchor="w", pady=(5, 10))
        done = self.completed(year)
        for check in checks:
            row = ttk.Frame(panel)
            row.pack(fill="x", pady=(0, 5))
            value = tk.BooleanVar(master=dialog, value=done.get(check.key) == self.signature(check))

            def save(item=check, flag=value):
                self.set_checked(year, item, flag.get())
                refresh()

            ttk.Checkbutton(row, text=check.title, variable=value, command=save).pack(anchor="w")
            ttk.Label(row, text=check.evidence, foreground=TEAL, wraplength=560, justify="left").pack(anchor="w", padx=23, pady=(2, 1))
            ttk.Label(row, text=check.tip, foreground=INK, wraplength=560, justify="left").pack(anchor="w", padx=23, pady=(0, 6))
            ttk.Separator(row).pack(fill="x")
        footer = ttk.Frame(panel)
        footer.pack(fill="x")

        def open_documents():
            dialog.destroy()
            go_to_documents()

        if go_to_documents:
            ttk.Button(footer, text="Zum Belegarchiv", command=open_documents).pack(side="left")
        sources = tk.Menubutton(footer, text="Quellen", bg=PAPER, fg=TEAL, activebackground=MINT, activeforeground=INK, relief="flat", padx=12, takefocus=True)
        menu = tk.Menu(sources, tearoff=False, bg=PAPER, fg=INK, activebackground=MINT, activeforeground=INK)
        for label, url in (
            ("ELSTER: Anleitung zur Anlage EÜR", f"https://www.elster.de/eportal/helpGlobal?themaGlobal=help_euer_ufa_77_{year}"),
            ("Gesetz: § 35a EStG", "https://www.gesetze-im-internet.de/estg/__35a.html"),
            ("WISO: Steuer-Checkliste", "https://www.buhl.de/steuer/ratgeber/steuer-checkliste/"),
        ):
            menu.add_command(label=label, command=lambda address=url: webbrowser.open(address))
        sources.configure(menu=menu)
        sources.pack(side="left", padx=8)
        ttk.Button(footer, text="Fertig", style="Primary.TButton", command=dialog.destroy).pack(side="right")
        recolor(dialog, current_color(parent, PAPER) != PAPER)
