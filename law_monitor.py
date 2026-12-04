"""Compare public tax guidance and legislation with a locally recorded snapshot."""

import gzip
import hashlib
import http.client
import re
import socket
import ssl
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
import zlib
from datetime import datetime
from functools import lru_cache
from html.parser import HTMLParser
from queue import Empty, Queue
from tkinter import ttk
import truststore

from ui_theme import MUTED, current_color, present_window
from updater import CURRENT_VERSION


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
    ("ao146", "§ 146 AO · Ordnung der Aufzeichnungen", BASE_URL + "ao_1977/__146.html", "Ordnungsvorschriften für die Buchführung"),
    ("ao147", "§ 147 AO · Aufbewahrung von Unterlagen", BASE_URL + "ao_1977/__147.html", "Ordnungsvorschriften für die Aufbewahrung"),
    ("gobd26", "BMF · GoBD, amtliches AO-Handbuch",
     "https://lsth.bundesfinanzministerium.de/ao/2026/Anhaenge/BMF-Schreiben-und-gleichlautende-Laendererlasse/Anhang-33/inhalt.html",
     "Grundsätze zur ordnungsmäßigen Führung und Aufbewahrung"),
)
CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000
BETWEEN_SOURCES_MS = 1000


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


@lru_cache(maxsize=1)
def source_tls_context():
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def certificate_error(reason):
    detail = str(getattr(reason, "verify_message", "") or reason).casefold()
    if "partial_chain" in detail or "local issuer" in detail or "unable to verify" in detail:
        return "TLS · Zertifikatskette unvollständig"
    if "untrusted_root" in detail or "self-signed" in detail:
        return "TLS · Zertifizierungsstelle nicht vertrauenswürdig"
    if "not_time_valid" in detail or "expired" in detail or "not yet valid" in detail:
        return "TLS · Zertifikat außerhalb des Gültigkeitszeitraums"
    if "hostname" in detail or "name_mismatch" in detail:
        return "TLS · Zertifikat passt nicht zum Servernamen"
    return "TLS · Windows konnte das Zertifikat nicht bestätigen"


def public_fingerprint(url, marker, retry_temporary=True):
    request = urllib.request.Request(url, headers={
        "User-Agent": f"Steuerhelfer/{CURRENT_VERSION} (Quellenabgleich)",
        "Accept": "text/html, application/xhtml+xml;q=0.9",
        "Accept-Language": "de-DE,de;q=0.9",
    })
    try:
        with urllib.request.urlopen(request, timeout=12, context=source_tls_context()) as response:
            if response.headers.get("Content-Encoding", "").lower() == "gzip":
                with gzip.GzipFile(fileobj=response) as decoded:
                    payload = decoded.read(3_000_001)
            else:
                payload = response.read(3_000_001)
            if len(payload) > 3_000_000:
                return None, "Quelle zu groß"
            parser = PublicText()
            charset = response.headers.get_content_charset()
            if not charset:
                declaration = re.search(rb"charset\s*=\s*['\"]?([a-z0-9_-]+)", payload[:5000], re.IGNORECASE)
                charset = declaration.group(1).decode("ascii") if declaration else "utf-8"
            try:
                html = payload.decode(charset)
            except (UnicodeError, LookupError):
                html = payload.decode("utf-8", errors="replace")
                if "\ufffd" in html:
                    return None, "Zeichenkodierung unlesbar"
            parser.feed(html)
            parser.close()
    except urllib.error.HTTPError as error:
        code = error.code
        retry_after = error.headers.get("Retry-After", "").strip()
        error.close()
        if retry_temporary and code in (502, 503, 504) and retry_after in ("", "0", "1"):
            time.sleep(1)
            return public_fingerprint(url, marker, retry_temporary=False)
        return None, {
            403: "HTTP 403 · Zugriff abgelehnt", 404: "HTTP 404 · Seite nicht gefunden",
            429: "HTTP 429 · später erneut prüfen", 503: "HTTP 503 · Server nicht verfügbar",
        }.get(code, f"HTTP {code} · Serverantwort")
    except OSError as error:
        reason = error.reason if isinstance(error, urllib.error.URLError) else error
        if isinstance(reason, ssl.SSLCertVerificationError):
            return None, certificate_error(reason)
        if isinstance(reason, ssl.SSLError):
            return None, "TLS-Verbindung fehlgeschlagen"
        if isinstance(reason, socket.gaierror):
            return None, "Adresse nicht auflösbar (DNS)"
        if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
            return None, "Zeitüberschreitung beim Abruf"
        return None, "Netzwerkverbindung fehlgeschlagen"
    except (EOFError, ValueError, AssertionError, http.client.HTTPException, zlib.error):
        return None, "Seitenformat konnte nicht gelesen werden"
    text = " ".join("".join(parser.parts).replace("\u200b", "").replace("\u00ad", "").split())
    position = text.casefold().find(marker.casefold())
    if position < 0 and marker == "Auswahl der Jahresausgaben":
        position = text.casefold().find("amtliches einkommensteuer-handbuch 2025")
    if position < 0:
        return None, "Erwarteter Text fehlt"
    text = text[position:]
    if url == BMF_USTAE:
        edition = re.search(
            r"konsolidierte\s+fassung\s+vom\s*[:–-]?\s*(\d{1,2}\.\s*[^\W\d_]+\s+\d{4})",
            text, re.IGNORECASE,
        )
        if edition:
            text = re.sub(r"\.(?=\S)", ". ", edition.group(1))
        else:
            # The BMF can change the wording of the download link. The verified
            # topic page still provides a comparison snapshot in this case.
            text = "BMF-Themenseite: " + text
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
        self.active_results = {}
        self.summary = ttk.Label(self, style="Muted.TLabel")
        self.summary.pack(side="left")
        ttk.Button(self, text="Rechtsstand", command=self.show_sources).pack(side="right")
        self.retry_button = ttk.Button(self, text="Erneut prüfen", command=self.start_check)
        self.retry_button.pack(side="right", padx=(0, 7))
        self.refresh_badge()
        self.after(750, self.startup_check)

    def startup_check(self):
        self.show_sources()
        present_window(self.source_dialog)
        self.poll()

    def poll(self):
        self.start_check()
        self.after(CHECK_INTERVAL_MS, self.poll)

    def entries(self):
        return {key: (baseline, latest, checked, error) for key, baseline, latest, checked, error
                in self.conn.execute("SELECT key,baseline,latest,checked,error FROM law_source_checks")}

    def refresh_badge(self):
        stored = self.entries()
        records = {key: stored.get(key, ("", "", "", "")) for key, *_ in SOURCES}
        changes = sum(bool(old and new and old != new) for old, new, _, _ in records.values())
        errors = sum(bool(error) for _, _, _, error in records.values())
        unchecked = sum(not latest and not error for _, latest, _, error in records.values())
        if self.running:
            message, color = "●  Amtliche Quellen werden geprüft …", MUTED
        elif changes:
            message, color = f"●  {changes} amtliche {'Quelle geändert' if changes == 1 else 'Quellen geändert'} · prüfen", "#8a4b08"
        elif errors:
            message, color = f"●  Quellenprüfung unvollständig · {errors} Abrufe offen", "#8a4b08"
        elif not unchecked:
            message, color = "●  Quellenprüfung: Up to Date", "#17633a"
        else:
            message, color = "●  Amtliche Quellen noch nicht abgeglichen", MUTED
        self.summary.configure(text=message, foreground=current_color(self, color))
        buttons = [self.retry_button]
        if getattr(self, "source_dialog", None) is not None and self.source_dialog.winfo_exists():
            buttons.append(self.dialog_retry_button)
        for button in buttons:
            button.configure(text="Prüfung läuft …" if self.running else "Erneut prüfen",
                             state="disabled" if self.running else "normal")

    def start_check(self):
        if self.running:
            return
        self.running = True
        self.active_results = {}
        self.check_queue = Queue()
        self.check_snapshot = self.entries()
        self.refresh_badge()
        if self.dialog_open():
            self.fill_source_list()
        self.fetch_source(0)

    def fetch_source(self, index):
        source = SOURCES[index]

        def worker():
            try:
                result = public_fingerprint(source[2], source[3])
            except Exception:
                result = (None, "Unerwarteter Fehler beim Lesen der Quelle")
            self.check_queue.put((source, result))

        threading.Thread(target=worker, daemon=True).start()
        self.after(80, self.next_result)

    def dialog_open(self):
        return getattr(self, "source_dialog", None) is not None and self.source_dialog.winfo_exists()

    def next_result(self):
        try:
            source, result = self.check_queue.get_nowait()
        except Empty:
            self.after(100, self.next_result)
            return
        key = source[0]
        self.active_results[key] = (source, result)
        if self.dialog_open():
            self.fill_source_list()
            if not self.source_tree.selection():
                self.source_tree.see(key)
        if len(self.active_results) == len(SOURCES):
            self.save_checks(self.active_results.values())
        else:
            self.after(BETWEEN_SOURCES_MS, self.fetch_source, len(self.active_results))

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
        self.last_attempt = stamp
        self.refresh_badge()
        if getattr(self, "source_dialog", None) is not None and self.source_dialog.winfo_exists():
            self.fill_source_list()

    def fill_source_list(self):
        records = self.check_snapshot if self.running else self.entries()
        prior_selection = self.source_tree.selection()
        changed_rows = []
        self.source_tree.tag_configure("passed", foreground=current_color(self, "#17633a"))
        self.source_tree.tag_configure("changed", foreground=current_color(self, "#8a4b08"))
        self.source_tree.tag_configure("failed", foreground=current_color(self, "#a32332"))
        self.source_tree.tag_configure("waiting", foreground=current_color(self, MUTED))
        for key, label, _, _ in SOURCES:
            baseline, latest, checked, error = records.get(key, ("", "", "", ""))
            live = self.active_results.get(key) if self.running else None
            if self.running and live is None:
                marker, status, tag = "…", "Wartet auf Ergebnis", "waiting"
            else:
                if live:
                    digest, error = live[1]
                    if digest:
                        baseline, latest = baseline or digest, digest
                        checked = datetime.now().strftime("%d.%m.%Y %H:%M")
                changed = bool(baseline and latest != baseline)
                if error:
                    status = "Grund nicht gespeichert" if error == "Abruf fehlgeschlagen" else error
                    marker, tag = "✕", "failed"
                elif changed:
                    marker, status, tag = "△", "Änderung erkannt", "changed"
                    changed_rows.append(key)
                elif not baseline:
                    marker, status, tag = "–", "Noch nicht geprüft", "waiting"
                else:
                    marker, status, tag = "✓", "Entspricht dem Vergleichsstand", "passed"
            values = (marker, label, status, checked or "–")
            if self.source_tree.exists(key):
                self.source_tree.item(key, values=values, tags=(tag,))
            else:
                self.source_tree.insert("", "end", iid=key, values=values, tags=(tag,))
        if not prior_selection and changed_rows and not self.running:
            self.source_tree.selection_set(changed_rows[0])
            self.source_tree.see(changed_rows[0])
        completed = len(self.active_results) if self.running else sum(key in records for key, *_ in SOURCES)
        self.progress.configure(value=completed)
        status_text = f"{completed} von {len(SOURCES)} Quellen geprüft"
        if self.running and completed < len(SOURCES):
            status_text += f" · Nächste Quelle: {SOURCES[completed][1]}"
        self.progress_text.configure(text=status_text)
        self.close_button.configure(text="Im Hintergrund weiter" if self.running else "Schließen")
        self.show_attempt()

    def show_attempt(self, _event=None):
        selected = self.source_tree.selection()
        record = self.entries().get(selected[0]) if selected else None
        attempt = getattr(self, "last_attempt", "")
        when = f"Prüfung beendet um {attempt}." if attempt else ""
        if self.running:
            live = self.active_results.get(selected[0]) if selected else None
            label = self.source_tree.set(selected[0], "state") if live else "Die Liste zeigt die Ergebnisse, sobald sie eingehen."
            self.attempt_label.configure(text=label)
            return
        if record:
            old, new, checked, error = record
            if error == "Abruf fehlgeschlagen":
                details = "Die alte Version hat den Fehlergrund nicht gespeichert. Bitte erneut prüfen."
            elif error:
                details = error + (f". Letzter erfolgreicher Abruf: {checked}." if checked else ".")
                if old and new and old != new:
                    details += " Beim letzten erfolgreichen Abruf war eine Änderung sichtbar."
            elif old and new and old != new:
                details = "Die Quelle weicht vom gespeicherten Stand ab. Öffne sie, um die Änderung zu prüfen."
            else:
                details = when or ("Zuletzt erfolgreich: " + checked if checked else "Noch nicht geprüft.")
        else:
            details = when or "Wähle eine Quelle für Details zum letzten Abruf."
        self.attempt_label.configure(text=details)

    def show_sources(self):
        if getattr(self, "source_dialog", None) is not None and self.source_dialog.winfo_exists():
            self.source_dialog.lift()
            return
        self.source_dialog = dialog = tk.Toplevel(self)
        dialog.title("Rechtsstand · Amtliche Quellen")
        dialog.transient(self.winfo_toplevel())
        dialog.geometry("900x570")
        dialog.minsize(630, 400)
        panel = ttk.Frame(dialog, padding=16)
        panel.pack(fill="both", expand=True)
        top = ttk.Frame(panel)
        top.pack(fill="x")
        ttk.Label(top, text="Rechtsstand und Quellen", font=("Segoe UI Semibold", 18)).pack(side="left")
        self.dialog_retry_button = ttk.Button(top, text="Erneut prüfen", style="Primary.TButton", command=self.start_check)
        self.dialog_retry_button.pack(side="right")
        ttk.Label(panel, text=f"Quellenauswahl geprüft am {RULES_REVIEWED}. Die App prüft beim Start und alle sechs Stunden, solange sie offen ist. Der erste Abruf speichert den Vergleichsstand. Änderungen an App-Regeln folgen nach fachlicher Prüfung.", style="Muted.TLabel", wraplength=670, justify="left").pack(anchor="w", pady=(5, 9))
        progress_row = ttk.Frame(panel)
        progress_row.pack(fill="x", pady=(0, 9))
        self.progress_text = ttk.Label(progress_row, style="Muted.TLabel")
        self.progress_text.pack(anchor="w", pady=(0, 4))
        self.progress = ttk.Progressbar(progress_row, maximum=len(SOURCES), mode="determinate")
        self.progress.pack(fill="x")
        area = ttk.Frame(panel)
        area.pack(fill="both", expand=True)
        self.source_tree = ttk.Treeview(area, columns=("mark", "name", "state", "checked"), show="headings", selectmode="browse")
        for key, title, size in (("mark", "", 36), ("name", "Amtliche Quelle", 330), ("state", "Status", 265), ("checked", "Zuletzt erreichbar", 150)):
            self.source_tree.heading(key, text=title)
            self.source_tree.column(key, width=size, stretch=key != "mark", anchor="center" if key == "mark" else "w")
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
        self.close_button = ttk.Button(controls, text="Schließen", command=dialog.destroy)
        self.close_button.pack(side="right")
        self.attempt_label = ttk.Label(panel, style="Muted.TLabel", wraplength=780, justify="left")
        self.attempt_label.pack(fill="x", pady=(7, 0))
        self.source_tree.bind("<Double-1>", lambda _event: open_selected())
        self.source_tree.bind("<<TreeviewSelect>>", self.show_attempt)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        self.fill_source_list()
        self.refresh_badge()
