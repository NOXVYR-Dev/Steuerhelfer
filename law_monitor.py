"""Compare public tax guidance and legislation with a locally recorded snapshot."""

import hashlib
import re
import threading
import tkinter as tk
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html.parser import HTMLParser
from tkinter import ttk

from ui_theme import MUTED, TEAL, current_color


RULES_REVIEWED = "04.12.2026"
BASE_URL = "https://www.gesetze-im-internet.de/"
ELSTER_EUER = "https://www.elster.de/eportal/helpGlobal?themaGlobal=help_euer_ufa_77_"
BMF_USTAE = ("https://www.bundesfinanzministerium.de/Web/DE/Themen/Steuern/Steuerarten/"
             "Umsatzsteuer/Umsatzsteuer_Anwendungserlass/umsatzsteuer_anwendungserlass.html")
SOURCES = (
    ("euer25", "ELSTER · Anlage EÜR 2025", ELSTER_EUER + "2025", "Anleitung zur EÜR"),
    ("euer26", "ELSTER · Anlage EÜR 2026", ELSTER_EUER + "2026", "Anleitung zur EÜR"),
    ("est25", "ELSTER · Einkommensteuer 2025",
     "https://www.elster.de/elsterweb/helpGlobal?themaGlobal=help_est_ufa_12_2025", "Anlage G"),
    ("esth25", "BMF · Einkommensteuer-Handbuch 2025", "https://esth.bundesfinanzministerium.de/esth/2025/home.html", "Auswahl der Jahresausgaben"),
    ("ustae", "BMF · Umsatzsteuer-Anwendungserlass", BMF_USTAE, "konsolidierte Fassung vom"),
    ("est4", "§ 4 EStG · Gewinnermittlung und Ausgaben", BASE_URL + "estg/__4.html", "Gewinnbegriff im Allgemeinen"),
    ("est26", "§ 26 EStG · Veranlagung", BASE_URL + "estg/__26.html", "Veranlagung von Ehegatten"),
    ("est26a", "§ 26a EStG · Einzelveranlagung", BASE_URL + "estg/__26a.html", "Einzelveranlagung von Ehegatten"),
    ("est26b", "§ 26b EStG · Zusammenveranlagung", BASE_URL + "estg/__26b.html", "Zusammenveranlagung von Ehegatten"),
    ("est35a", "§ 35a EStG · Haushalt und Handwerker", BASE_URL + "estg/__35a.html", "haushaltsnahe"),
    ("est37", "§ 37 EStG · Vorauszahlungen", BASE_URL + "estg/__37.html", "Einkommensteuer-Vorauszahlung"),
    ("ust18", "§ 18 UStG · Voranmeldungen", BASE_URL + "ustg_1980/__18.html", "Besteuerungsverfahren"),
    ("ust19", "§ 19 UStG · Kleinunternehmer", BASE_URL + "ustg_1980/__19.html", "Besteuerung der Kleinunternehmer"),
    ("ust13b", "§ 13b UStG · Steuerschuldnerschaft", BASE_URL + "ustg_1980/__13b.html", "Leistungsempfänger als Steuerschuldner"),
    ("ustdv46", "§ 46 UStDV · Dauerfristverlängerung", BASE_URL + "ustdv_1980/__46.html", "Fristverlängerung"),
    ("gew19", "§ 19 GewStG · Vorauszahlungen", BASE_URL + "gewstg/__19.html", "Vorauszahlungen"),
    ("gew25", "§ 25 GewStDV · Gewerbesteuererklärung", BASE_URL + "gewstdv_1955/__25.html", "Gewerbesteuererklärung"),
    ("ao108", "§ 108 AO · Fristen und Termine", BASE_URL + "ao_1977/__108.html", "Fristen und Termine"),
)


class PublicText(HTMLParser):
    BLOCKS = {"div", "p", "section", "li", "tr", "h1", "h2", "h3", "h4", "br"}
    SKIP = {"script", "style", "noscript", "nav", "footer", "header", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = []
        self.parts = []

    def handle_starttag(self, tag, _attrs):
        if tag in self.SKIP:
            self.skip.append(tag)
        elif tag in self.BLOCKS and not self.skip:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()
        elif tag in self.BLOCKS and not self.skip:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def public_fingerprint(url, marker):
    request = urllib.request.Request(url, headers={"User-Agent": "Steuerhelfer/0.5.4 (Quellenpruefung)"})
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            payload = response.read(3_000_001)
            if len(payload) > 3_000_000:
                return None, "Quelle zu groß"
            parser = PublicText()
            charset = response.headers.get_content_charset()
            if not charset:
                declaration = re.search(rb"charset\s*=\s*['\"]?([a-z0-9_-]+)", payload[:5000], re.IGNORECASE)
                charset = declaration.group(1).decode("ascii") if declaration else "utf-8"
            parser.feed(payload.decode(charset))
    except (OSError, UnicodeError, LookupError, ValueError, AssertionError):
        return None, "Abruf fehlgeschlagen"
    text = " ".join("".join(parser.parts).split())
    position = text.casefold().find(marker.casefold())
    if position < 0:
        return None, "Erwarteter Text fehlt"
    text = text[position:]
    if url == BMF_USTAE:
        edition = re.match(r"konsolidierte Fassung vom\s+(\d{1,2}\.\s+\w+\s+\d{4})", text, re.IGNORECASE)
        if edition is None:
            return None, "Ausgabedatum fehlt"
        text = edition.group(1)
    if len(text) < 10:
        return None, "Seiteninhalt unvollständig"
    return hashlib.sha256(text.encode("utf-8")).hexdigest(), ""


class LawMonitor(ttk.Frame):
    def __init__(self, parent, connection):
        super().__init__(parent, padding=(14, 4))
        self.conn = connection
        self.conn.execute("""CREATE TABLE IF NOT EXISTS law_source_checks (
            key TEXT PRIMARY KEY, baseline TEXT NOT NULL, latest TEXT NOT NULL,
            checked TEXT NOT NULL, error TEXT NOT NULL)""")
        self.conn.commit()
        self.running = False
        self.summary = ttk.Label(self, style="Muted.TLabel")
        self.summary.pack(side="left")
        ttk.Button(self, text="Rechtsstand", command=self.show_sources).pack(side="right")
        self.refresh_badge()
        self.after(750, self.start_check)

    def entries(self):
        return {key: (baseline, latest, checked, error) for key, baseline, latest, checked, error
                in self.conn.execute("SELECT key,baseline,latest,checked,error FROM law_source_checks")}

    def refresh_badge(self):
        records = self.entries()
        changes = sum(bool(old and new and old != new) for old, new, _, _ in records.values())
        errors = sum(bool(error) for _, _, _, error in records.values())
        if self.running:
            message, color = "●  Amtliche Quellen werden geprüft …", MUTED
        elif changes:
            message, color = f"●  {changes} Quellen geändert · Regeln abgleichen", "#8a4b08"
        elif errors:
            message, color = f"●  Quellenprüfung unvollständig · {errors} Abrufe offen", "#8a4b08"
        elif records:
            message, color = "●  Amtliche Quellen abgeglichen", TEAL
        else:
            message, color = "●  Amtliche Quellen noch nicht abgeglichen", MUTED
        self.summary.configure(text=message, foreground=current_color(self, color))

    def start_check(self):
        if self.running:
            return
        self.running = True
        self.refresh_badge()

        def worker():
            with ThreadPoolExecutor(max_workers=5) as pool:
                checks = pool.map(lambda source: public_fingerprint(source[2], source[3]), SOURCES)
                results = list(zip(SOURCES, checks))
            try:
                self.after(0, self.save_checks, results)
            except (RuntimeError, tk.TclError):
                pass

        threading.Thread(target=worker, daemon=True).start()

    def save_checks(self, results):
        old = self.entries()
        stamp = datetime.now().strftime("%d.%m.%Y %H:%M")
        with self.conn:
            for (key, _, _, _), (digest, error) in results:
                baseline, latest, checked, _ = old.get(key, ("", "", "", ""))
                if digest is not None:
                    baseline, latest, checked = baseline or digest, digest, stamp
                self.conn.execute("INSERT OR REPLACE INTO law_source_checks VALUES (?,?,?,?,?)",
                                  (key, baseline, latest, checked, error))
        self.running = False
        self.refresh_badge()
        if getattr(self, "source_dialog", None) is not None and self.source_dialog.winfo_exists():
            self.fill_source_list()

    def fill_source_list(self):
        records = self.entries()
        self.source_tree.delete(*self.source_tree.get_children())
        for key, label, _, _ in SOURCES:
            baseline, latest, checked, error = records.get(key, ("", "", "", ""))
            if baseline and latest != baseline:
                status = "Änderung erkannt"
            elif error:
                status = error
            elif not baseline:
                status = "Noch nicht geprüft"
            else:
                status = "Entspricht dem Vergleichsstand"
            self.source_tree.insert("", "end", iid=key, values=(label, status, checked or "–"))

    def show_sources(self):
        if getattr(self, "source_dialog", None) is not None and self.source_dialog.winfo_exists():
            self.source_dialog.lift()
            return
        self.source_dialog = dialog = tk.Toplevel(self)
        dialog.title("Rechtsstand · Amtliche Quellen")
        dialog.transient(self.winfo_toplevel())
        dialog.geometry("800x490")
        dialog.minsize(630, 400)
        panel = ttk.Frame(dialog, padding=16)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Rechtsstand und Quellen", font=("Segoe UI Semibold", 18)).pack(anchor="w")
        ttk.Label(panel, text=f"Quellenauswahl geprüft am {RULES_REVIEWED}. Der erste Abruf speichert je Quelle einen Vergleichsstand. Spätere Änderungen werden gemeldet. Die fachliche Prüfung der App-Regeln erfolgt separat.", style="Muted.TLabel", wraplength=670, justify="left").pack(anchor="w", pady=(5, 9))
        area = ttk.Frame(panel)
        area.pack(fill="both", expand=True)
        self.source_tree = ttk.Treeview(area, columns=("name", "state", "checked"), show="headings", selectmode="browse")
        for key, title, size in (("name", "Amtliche Quelle", 295), ("state", "Status", 240), ("checked", "Zuletzt erreichbar", 150)):
            self.source_tree.heading(key, text=title)
            self.source_tree.column(key, width=size)
        scrollbar = ttk.Scrollbar(area, orient="vertical", command=self.source_tree.yview)
        self.source_tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.source_tree.pack(side="left", fill="both", expand=True)

        def open_selected():
            selected = self.source_tree.selection()
            if selected:
                entry = next(source for source in SOURCES if source[0] == selected[0])
                webbrowser.open(entry[2])

        controls = ttk.Frame(panel)
        controls.pack(fill="x", pady=(9, 0))
        ttk.Button(controls, text="Quelle öffnen", command=open_selected).pack(side="left")
        ttk.Button(controls, text="Jetzt prüfen", style="Primary.TButton", command=self.start_check).pack(side="right")
        self.source_tree.bind("<Double-1>", lambda _event: open_selected())
        self.fill_source_list()
