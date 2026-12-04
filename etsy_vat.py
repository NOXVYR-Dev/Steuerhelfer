"""Erkennung und belegbezogene Prüfung von Etsy-Verkäufergebühren."""

import re
import sqlite3
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from ui_theme import recolor

FEE_INVOICE = "Etsy-Gebührenrechnung"
ETSY_HELP = "https://help.etsy.com/hc/de/articles/360040584433"
LAW = "https://www.gesetze-im-internet.de/ustg_1980/__13b.html"
RC_WORDING = r"\breverse[\s-]+charge\b|\bsteuerschuldnerschaft\s+des\s+leistungsempfangers\b"
REVIEW_STATES = (
    "Prüfung offen",
    "Etsy weist Umsatzsteuer aus – Rechnung prüfen",
    "§ 13b für diese Gebühren nicht einschlägig (geprüft)",
    "§ 13b für diese Gebühren bestätigt",
)


def fee_invoice_kind(filename: str, content: str) -> tuple[str, str, str] | None:
    # Beide Argumente werden vom Dokumentimport bereits normalisiert.
    if not re.search(r"\betsy\b", filename + " " + content):
        return None
    title = r"\b(?:vat invoice|tax invoice|umsatzsteuerrechnung|ust rechnung|gebuhrenrechnung|seller fee invoice)\b"
    fees = r"\b(?:seller fees?|listing fees?|transaction fees?|verkaufergebuhren|einstellgebuhren|transaktionsgebuhren)\b"
    if re.search(title, content[:3500]) and (
        re.search(fees, content) or re.search(RC_WORDING, content)
        or re.search(r"\betsy\s+(?:ireland|payments)\b", content)
    ):
        return FEE_INVOICE, "Hoch", "Etsy und Merkmale einer Gebührenrechnung im Beleg erkannt"
    if re.search(r"\betsy\b", filename) and re.search(title, filename):
        return FEE_INVOICE, "Mittel", "Etsy-Gebührenrechnung aus Dateinamen vermutet; bitte Original prüfen"
    return None


def open_review(app, doc_id, filename, parse_amount, display_money):
    row = app.conn.execute(
        "SELECT status, supplier, amount_cents FROM etsy_fee_reviews WHERE document_id=?", (doc_id,)
    ).fetchone()
    status, supplier, amount = row or (0, "", None)
    dialog = tk.Toplevel(app)
    dialog.title("Etsy-Gebühren auf Reverse Charge prüfen")
    dialog.transient(app)
    dialog.bind("<Escape>", lambda _event: dialog.destroy())
    panel = ttk.Frame(dialog, padding=18)
    panel.pack(fill="both", expand=True)
    ttk.Label(panel, text=filename, wraplength=620).pack(anchor="w")
    ttk.Label(
        panel,
        text="Vergleiche die Originalrechnung. Prüfe, welche Etsy-Gesellschaft die Leistung erbracht hat, "
             "wo sie ansässig ist und ob sie für dein Unternehmen in Deutschland steuerpflichtig ist. "
             "Achte auf ausgewiesene Umsatzsteuer und einen Hinweis wie „Reverse charge“.",
        wraplength=620, justify="left",
    ).pack(anchor="w", pady=(8, 12))

    ttk.Label(panel, text="Rechnungsteller und Sitz laut Original").pack(anchor="w")
    issuer = ttk.Entry(panel, width=48)
    issuer.pack(anchor="w", pady=(0, 8))
    issuer.insert(0, supplier)
    ttk.Label(panel, text="Ergebnis deiner Prüfung").pack(anchor="w")
    outcome = ttk.Combobox(panel, values=REVIEW_STATES, state="readonly", width=48)
    outcome.current(status)
    outcome.pack(anchor="w", pady=(0, 8))
    ttk.Label(panel, text="Geprüfte Nettogebühren zum Regelsatz (in EUR)").pack(anchor="w")
    amount_field = ttk.Entry(panel, width=23)
    amount_field.pack(anchor="w", pady=(0, 8))
    if amount is not None:
        amount_field.insert(0, f"{amount // 100},{amount % 100:02d}")
    ttk.Label(
        panel, text="Bei USD-Rechnungen zuerst den EUR-Betrag für die Umsatzsteuer ermitteln. "
                    "Bei § 13b auch als Kleinunternehmer die Meldepflicht prüfen. "
                    "Der Vorsteuerabzug ist gesondert zu prüfen.",
        wraplength=620, justify="left",
    ).pack(anchor="w", pady=(0, 12))

    def save():
        selection = outcome.current()
        supplier_name = issuer.get().strip()
        cents = None
        if selection == 3:
            if not supplier_name:
                messagebox.showwarning("Etsy Reverse Charge", "Bitte zuerst Rechnungsteller und Sitz eintragen.", parent=dialog)
                return
            try:
                # Die Währung muss ausdrücklich als EUR eingegeben sein.
                value = amount_field.get().strip()
                if not re.fullmatch(r"[0-9][0-9., ]{0,14}", value):
                    raise ValueError
                cents = parse_amount(value)
                if cents <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showwarning("Etsy Reverse Charge", "Bitte die geprüften positiven Nettogebühren in EUR eingeben, z. B. 12,34.", parent=dialog)
                return
        try:
            with app.conn:
                app.conn.execute(
                    """INSERT INTO etsy_fee_reviews(document_id, status, supplier, amount_cents)
                       VALUES (?, ?, ?, ?) ON CONFLICT(document_id) DO UPDATE SET
                       status=excluded.status, supplier=excluded.supplier, amount_cents=excluded.amount_cents""",
                    (doc_id, selection, supplier_name, cents),
                )
        except sqlite3.Error as exc:
            messagebox.showerror("Etsy Reverse Charge", f"Prüfung konnte nicht gespeichert werden. {exc}", parent=dialog)
            return
        dialog.destroy()
        app.refresh_documents()
        if app.doc_tree.exists(str(doc_id)):
            app.doc_tree.selection_set(str(doc_id))
            app.show_document()
        if cents is not None:
            tax = display_money((cents * 19 + 50) // 100)
            messagebox.showinfo("Etsy Reverse Charge", f"Prüfung gespeichert. Rechnerische Umsatzsteuer bei 19 %: {tax}.", parent=app)

    controls = ttk.Frame(panel)
    controls.pack(fill="x")
    ttk.Button(controls, text="§ 13b UStG", command=lambda: webbrowser.open(LAW)).pack(side="left")
    ttk.Button(controls, text="Etsy-Hilfe", command=lambda: webbrowser.open(ETSY_HELP)).pack(side="left", padx=8)
    ttk.Button(controls, text="Prüfung speichern", style="Primary.TButton", command=save).pack(side="right")
    recolor(dialog, app.dark_mode)
    dialog.grab_set()
    issuer.focus_set()
