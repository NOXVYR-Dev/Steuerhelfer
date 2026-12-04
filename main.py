"""Lokaler Steuerhelfer-Prototyp. Alle Daten bleiben auf diesem PC."""

from __future__ import annotations

import csv
import hashlib
import io
from itertools import islice
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinterdnd2 import DND_FILES, TkinterDnD


ROOT = Path(__file__).resolve().parent
APP_HOME = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Steuerhelfer"
DATA = APP_HOME / "data"
DOCS = DATA / "documents"
DB = DATA / "steuerhelfer.sqlite3"

from updater import CURRENT_VERSION, download_and_install, get_update
from bookings_report import open_bookings_report
from etsy_vat import FEE_INVOICE, RC_WORDING, REVIEW_STATES, fee_invoice_kind, open_review
from field_help import HelpIcon
from law_monitor import LawMonitor
from tax_guide import TaxGuide
from tax_calendar import TaxCalendar
from ui_theme import BG, INK, NAVY, PAPER, configure_theme, current_color, present_window, recolor
from year_workflow import YearWorkflow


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
        CREATE TABLE IF NOT EXISTS csv_originals (
            digest TEXT PRIMARY KEY, payload BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS csv_imports (
            id INTEGER PRIMARY KEY, filename TEXT NOT NULL, digest TEXT NOT NULL REFERENCES csv_originals(digest),
            imported_at TEXT NOT NULL, mapping TEXT NOT NULL,
            skipped INTEGER NOT NULL DEFAULT 0, duplicates INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS transaction_provenance (
            transaction_id INTEGER PRIMARY KEY REFERENCES transactions(id),
            import_id INTEGER NOT NULL REFERENCES csv_imports(id),
            line_number INTEGER NOT NULL, link_kind TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY, filename TEXT NOT NULL, stored_path TEXT NOT NULL,
            imported_at TEXT NOT NULL, extracted_text TEXT NOT NULL DEFAULT '',
            relative_path TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT 'Dokument',
            sha256 TEXT NOT NULL DEFAULT '', file_type TEXT NOT NULL DEFAULT '',
            classification_confidence TEXT NOT NULL DEFAULT 'Niedrig',
            classification_reason TEXT NOT NULL DEFAULT '',
            UNIQUE(filename, stored_path)
        );
        CREATE TABLE IF NOT EXISTS deadlines (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, due_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Offen', note TEXT NOT NULL DEFAULT '',
            source_document INTEGER, FOREIGN KEY(source_document) REFERENCES documents(id)
        );
        CREATE TABLE IF NOT EXISTS app_preferences (
            name TEXT PRIMARY KEY, value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS etsy_fee_reviews (
            document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
            status INTEGER NOT NULL, supplier TEXT NOT NULL, amount_cents INTEGER
        );
    """)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(documents)")}
    for name, definition in (
        ("relative_path", "TEXT NOT NULL DEFAULT ''"),
        ("category", "TEXT NOT NULL DEFAULT 'Dokument'"),
        ("sha256", "TEXT NOT NULL DEFAULT ''"),
        ("file_type", "TEXT NOT NULL DEFAULT ''"),
        ("classification_confidence", "TEXT NOT NULL DEFAULT 'Niedrig'"),
        ("classification_reason", "TEXT NOT NULL DEFAULT ''"),
        ("display_title", "TEXT NOT NULL DEFAULT ''"),
        ("trashed_at", "TEXT"),
    ):
        if name not in columns:
            conn.execute(f"ALTER TABLE documents ADD COLUMN {name} {definition}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(sha256)")
    schema_version = conn.execute("PRAGMA user_version").fetchone()[0]
    upgrade_names = schema_version < 4
    old_docs = conn.execute("SELECT id,filename,extracted_text FROM documents WHERE classification_confidence!='Manuell' AND (? OR file_type='')", (upgrade_names,)).fetchall()
    for doc_id, filename, extracted in old_docs:
        file_type = document_category(Path(filename))
        new_category, new_confidence, reason = classify_document(Path(filename), extracted or "")
        conn.execute("UPDATE documents SET file_type=?,category=?,classification_confidence=?,classification_reason=? WHERE id=?", (file_type, new_category, new_confidence, reason, doc_id))
    if schema_version < 2:
        conn.execute("UPDATE documents SET category=? WHERE category='Zu pruefen'", ("Zu prüfen",))
        for category in BASE_CATEGORIES | DOCUMENT_TITLES.keys():
            damaged = re.sub(r"[^\x00-\x7f]", "\ufffd", category)
            if damaged != category:
                conn.execute("UPDATE documents SET category=? WHERE category=?", (category, damaged))
    if schema_version < 5:
        if not upgrade_names:
            etsy_candidates = conn.execute("""SELECT id, filename, extracted_text FROM documents
                WHERE classification_confidence!='Manuell' AND file_type!='CSV'
                AND (filename LIKE '%etsy%' OR extracted_text LIKE '%etsy%')""").fetchall()
            for doc_id, filename, extracted in etsy_candidates:
                category, confidence, reason = classify_document(Path(filename), extracted)
                if category == FEE_INVOICE:
                    conn.execute("""UPDATE documents SET category=?, classification_confidence=?,
                        classification_reason=? WHERE id=?""", (category, confidence, reason, doc_id))
        conn.execute("PRAGMA user_version=5")
    conn.commit()
    return conn


def parse_amount(value: str) -> int:
    value = re.sub(r"\s+|EUR|€", "", value.strip(), flags=re.IGNORECASE).replace("−", "-")
    negative = value.startswith("-") or value.endswith("-") or (value.startswith("(") and value.endswith(")"))
    if negative:
        value = value[1:-1] if value.startswith("(") else value.removeprefix("-") if value.startswith("-") else value[:-1]
    else:
        value = value.removeprefix("+")
    if re.fullmatch(r"(?:\d{1,3}(?:\.\d{3})+|\d+),\d{1,2}", value):
        value = value.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d{1,2}", value):
        value = value.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", value):
        value = value.replace(".", "")
    elif not re.fullmatch(r"\d+(?:\.\d{1,2})?", value):
        raise ValueError("Eurobetrag nicht eindeutig.")
    return int(Decimal(value) * 100) * (-1 if negative else 1)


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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def document_category(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return "PDF"
    if ext == ".csv":
        return "CSV"
    if ext in {".xls", ".xlsx", ".ods"}:
        return "Tabelle"
    if ext in {".doc", ".docx", ".odt", ".rtf"}:
        return "Textdokument"
    if ext in {".eml", ".msg"}:
        return "E-Mail"
    if ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}:
        return "Bild"
    if ext in {".zip", ".7z", ".rar"}:
        return "Archiv"
    if ext in {".txt", ".md", ".html", ".htm", ".json", ".xml"}:
        return "Textdatei"
    return "Sonstiges"


def _tesseract_setup() -> tuple[Path | None, Path | None]:
    base = Path(getattr(sys, "_MEIPASS", ROOT))
    bundled = base / "tesseract" / "tesseract.exe"
    data = base / "tesseract" / "tessdata"
    if bundled.is_file():
        return bundled, data
    installed = shutil.which("tesseract")
    return (Path(installed), None) if installed else (None, None)


def ocr_image(image) -> str:
    try:
        import pytesseract
        executable, data_dir = _tesseract_setup()
        if not executable:
            return ""
        pytesseract.pytesseract.tesseract_cmd = str(executable)
        config = f'--tessdata-dir "{data_dir}" --psm 3' if data_dir else "--psm 3"
        return pytesseract.image_to_string(image, lang="deu+eng", config=config)
    except Exception:
        return ""


def decode_text(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def extract_document_text(path: Path) -> str:
    ext = path.suffix.lower()
    try:
        if ext in {".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm", ".rtf"}:
            with path.open("rb") as stream:
                return decode_text(stream.read(128 * 1024))[:30000]
        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            pieces = []
            pdf = None
            try:
                for index, page in enumerate(reader.pages[:40]):
                    page_text = page.extract_text() or ""
                    if len(page_text.strip()) < 80 and index < 30:
                        import pypdfium2 as pdfium
                        if pdf is None:
                            pdf = pdfium.PdfDocument(str(path))
                        scanned_page = pdf[index]
                        try:
                            bitmap = scanned_page.render(scale=2)
                            try:
                                scanned_text = ocr_image(bitmap.to_pil())
                            finally:
                                bitmap.close()
                        finally:
                            scanned_page.close()
                        if len(scanned_text.strip()) > len(page_text.strip()):
                            page_text = scanned_text
                    pieces.append(page_text)
                    if sum(map(len, pieces)) >= 30000:
                        break
            finally:
                if pdf is not None:
                    pdf.close()
            return "\n".join(pieces)[:30000]
        if ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}:
            from PIL import Image, ImageOps
            with Image.open(path) as image:
                return ocr_image(ImageOps.exif_transpose(image).convert("RGB"))[:30000]
        if ext == ".xlsx":
            from openpyxl import load_workbook
            workbook = load_workbook(path, read_only=True, data_only=True)
            pieces = []
            for sheet in workbook.worksheets[:4]:
                pieces.append(f"[Blatt: {sheet.title}]")
                for row in sheet.iter_rows(min_row=1, max_row=100, max_col=20, values_only=True):
                    values = [str(value) for value in row if value is not None]
                    if values:
                        pieces.append(" | ".join(values))
            workbook.close()
            return "\n".join(pieces)[:30000]
        if ext == ".xls":
            import xlrd
            workbook = xlrd.open_workbook(str(path), on_demand=True)
            pieces = []
            for sheet in workbook.sheets()[:4]:
                pieces.append(f"[Blatt: {sheet.name}]")
                for row_index in range(min(sheet.nrows, 100)):
                    values = [str(value) for value in sheet.row_values(row_index)[:20] if value not in (None, "")]
                    if values:
                        pieces.append(" | ".join(values))
            workbook.release_resources()
            return "\n".join(pieces)[:30000]
        if ext == ".ods":
            from odf.opendocument import load
            from odf.table import Table, TableCell, TableRow
            from odf.teletype import extractText
            document = load(str(path))
            pieces = []
            for sheet in document.spreadsheet.getElementsByType(Table)[:4]:
                pieces.append(f"[Blatt: {sheet.getAttribute('name')}]")
                rows = sheet.getElementsByType(TableRow)[:100]
                for row in rows:
                    values = [extractText(cell) for cell in row.getElementsByType(TableCell)[:20]]
                    values = [value for value in values if value.strip()]
                    if values:
                        pieces.append(" | ".join(values))
            return "\n".join(pieces)[:30000]
        if ext == ".docx":
            from docx import Document
            document = Document(str(path))
            pieces = [paragraph.text for paragraph in document.paragraphs]
            for table in document.tables:
                pieces.extend(" | ".join(cell.text for cell in row.cells) for row in table.rows)
            return "\n".join(pieces)[:30000]
        if ext == ".eml":
            from email import policy
            from email.parser import BytesParser
            with path.open("rb") as stream:
                message = BytesParser(policy=policy.default).parse(stream)
            body = message.get_body(preferencelist=("plain",))
            return "\n".join(str(message.get(key, "")) for key in ("subject", "from", "to", "date")) + "\n" + (body.get_content() if body else "")
        if ext == ".msg":
            import extract_msg
            message = extract_msg.Message(str(path))
            try:
                return "\n".join(str(value or "") for value in (message.subject, message.sender, message.date, message.body))[:30000]
            finally:
                message.close()
    except Exception as exc:
        return f"Datei abgelegt; Textvorschau nicht verfügbar: {exc}"
    return ""


DOCUMENT_TITLES = {
    "Gewerbeanmeldung": r"\b(?:gew\s*a\s*1|gewerbe[\s-]*anmeldung)\b",
    "Gewerbeummeldung": r"\b(?:gew\s*a\s*2|gewerbe[\s-]*ummeldung)\b",
    "Gewerbeabmeldung": r"\b(?:gew\s*a\s*3|gewerbe[\s-]*abmeldung)\b",
    "Einkommensteuerbescheid": r"\beinkommensteuer[\s-]*bescheid\b|\bbescheid\b[^\r\n]{0,80}\beinkommensteuer\b",
    "Umsatzsteuerbescheid": r"\bumsatzsteuer[\s-]*bescheid\b|\bbescheid\b[^\r\n]{0,80}\bumsatzsteuer\b",
    "Gewerbesteuerbescheid": r"\bgewerbesteuer[\s-]*bescheid\b",
    "Fragebogen zur steuerlichen Erfassung": r"\bfragebogen\s+zur\s+steuerlichen\s+erfassung\b",
    "Kontoauszug": r"\bkontoauszug\b",
    "Etsy-Abrechnung": r"\betsy\b[\s\S]{0,80}\b(?:statement|abrechnung|auszahlung)\b",
    "Twitch-Abrechnung": r"\btwitch\b[\s\S]{0,80}\b(?:payout|abrechnung|auszahlung)\b",
    "Spreadshirt-Abrechnung": r"\bspread(?:shirt|shop)\b[\s\S]{0,80}\b(?:payout|abrechnung|auszahlung)\b",
    "Betriebswirtschaftliche Auswertung": r"\b(?:bwa|betriebswirtschaftliche\s+auswertung)\b",
    "Einnahmenüberschussrechnung": r"\b(?:euer|einnahmen[\s-]*(?:uberschuss|ueberschuss)[\s-]*rechnung)\b",
    "Rechnung": r"(?m)^\s*(?:rechnung|invoice)\b|\brechnungs(?:nummer|datum)\b",
    "Mahnung": r"(?m)^\s*(?:(?:\d\.|erste|zweite|letzte)\s+)?(?:mahnung|zahlungserinnerung)\b",
    "Kassenbeleg": r"(?m)^\s*(?:kassenbeleg|kassenbon|quittung)\b|\b(?:tse[- ]signatur|kassen[- ]id)\b",
    "Lohnsteuerbescheinigung": r"\b(?:elektronische[nr]?\s+)?lohnsteuerbescheinigung\b",
    "Spendenbescheinigung": r"\b(?:spendenbescheinigung|zuwendungsbestatigung)\b",
    "Gutschrift": r"(?m)^\s*(?:gutschrift|credit\s+note)\s*(?:nr\.?|[0-9:#]|$)",
}

BASE_CATEGORIES = {
    FEE_INVOICE,
    "Zu prüfen", "Finanzamt / Bescheid", "Bank / Kontoauszug", "Plattformabrechnung",
    "Buchhaltung / BWA", "Rechnung / Beleg", "Vertrag / Versicherung", "Sonstiges", "Buchungstabelle", "Twitch-Analyse",
}


def plain(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    return "".join(ch for ch in value if not unicodedata.combining(ch))


COLUMN_ALIASES = {
    "date": {"datum", "buchungstag", "buchungsdatum", "buchung", "date", "booking date", "transaction date", "datum buchung"},
    "description": {"buchungstext", "verwendungszweck", "beschreibung", "empfanger", "text", "description", "title", "details", "vorgang"},
    "amount": {"betrag", "umsatz", "amount", "betrag eur", "amount eur", "umsatz eur", "buchungsbetrag", "bruttobetrag"},
}


def column_names(row):
    return [re.sub(r"[^a-z0-9]+", " ", plain(value)).strip() for value in row]


def suggested_columns(row):
    names = column_names(row)
    return [[index for index, name in enumerate(names) if name in aliases]
            for aliases in COLUMN_ALIASES.values()]


def twitch_analytics_header(names):
    twitch_signals = {
        "prime einnahmen", "prime revenue", "bits einnahmen", "bits revenue",
        "turbo einnahmen", "turbo revenue", "geschenk abos gesamt", "gifted subs",
        "einnahmen von geschenk abos", "gifted sub revenue",
    }
    analytics_signals = {
        "gestreamte minuten", "minutes streamed", "werbepausen minuten", "ad break minutes",
        "neue interagierende zuschauer", "new engaged viewers", "bezahlte abos gesamt",
        "paid subs total", "werbeeinnahmen", "ad revenue",
    }
    payout_signals = {"auszahlungsdatum", "auszahlungsbetrag", "payout date", "payout amount", "payment date"}
    return (len(names & twitch_signals) >= 2 and bool(names & analytics_signals)
            and bool(names & {"datum", "date"}) and not names & payout_signals)


def csv_document_kind(text, filename):
    """Recognize CSV families from headings, avoiding matches in booking text."""
    for delimiter in (";", ",", "\t"):
        try:
            headings = list(islice(csv.reader(io.StringIO(text[:8000]), delimiter=delimiter), 12))
        except csv.Error:
            continue
        for header in headings:
            names = set(column_names(header))
            if len(names) < 3:
                continue
            if twitch_analytics_header(names):
                return "Twitch-Analyse", "Hoch", "Twitch-Statistikspalten für Streams, Abos und Einnahmen erkannt"
            if {"date", "type", "amount", "net"} <= names and names & {"fees taxes", "fees and taxes", "tax details"}:
                return "Etsy-Abrechnung", "Hoch", "CSV-Spalten für Transaktionen, Gebühren und Nettobetrag erkannt"
            for platform, category in (("twitch", "Twitch-Abrechnung"), ("spreadshirt", "Spreadshirt-Abrechnung"),
                                       ("spreadshop", "Spreadshirt-Abrechnung"), ("etsy", "Etsy-Abrechnung")):
                if platform in filename.split() and names & {"payout", "payout amount", "auszahlung", "net", "netto", "fees"}:
                    return category, "Mittel", "Plattform im Dateinamen und Abrechnungsspalten erkannt"
            date_cols, description_cols, amount_cols = suggested_columns(header)
            bank_fields = {"buchungstag", "buchungsdatum", "valuta", "wertstellung", "iban", "verwendungszweck", "kontostand", "buchungstext"}
            if date_cols and amount_cols and names & bank_fields and (description_cols or len(names & bank_fields) >= 2):
                return "Kontoauszug", "Hoch", "Banktypische Spalten für Datum, Betrag und Buchung erkannt"
            if date_cols and description_cols and amount_cols:
                return "Buchungstabelle", "Mittel", "CSV enthält Datum, Text und Betrag; Herkunft oder Typ bitte prüfen"
    return None


def classify_document(path: Path, text: str) -> tuple[str, str, str]:
    filename = re.sub(r"[_-]+", " ", plain(path.stem))
    content = plain(text[:30000])
    if path.suffix.casefold() == ".csv":
        from_headers = csv_document_kind(text, filename)
        if from_headers:
            return from_headers
    else:
        etsy_invoice = fee_invoice_kind(filename, content)
        if etsy_invoice:
            return etsy_invoice
    header = content[:3500]
    matches = [
        title for title, pattern in DOCUMENT_TITLES.items()
        if re.search(pattern, header)
    ]
    if "Rechnung" in matches and any(kind in matches for kind in ("Mahnung", "Kassenbeleg", "Gutschrift")):
        matches.remove("Rechnung")
    if len(matches) == 1:
        return matches[0], "Hoch", "Dokumenttyp im gelesenen Text erkannt"
    if len(matches) > 1:
        return "Zu prüfen", "Niedrig", "Mehrere Dokumenttypen erkannt: " + ", ".join(matches)
    filename_matches = [
        title for title, pattern in DOCUMENT_TITLES.items()
        if re.search(pattern, filename)
    ]
    if len(filename_matches) == 1:
        return filename_matches[0], "Mittel", "Vorschlag aus dem Dateinamen; bitte im Dokument prüfen"
    rules = {
        "Finanzamt / Bescheid": ("finanzamt", "steuerbescheid", "einkommensteuer", "umsatzsteuer", "gewerbesteuer", "festsetzung", "elster", "veranlagung", "verspatungszuschlag", "steuerliche identifikationsnummer"),
        "Bank / Kontoauszug": ("kontoauszug", "iban", "wertstellung", "buchungstext", "kontostand", "saldo", "sepa", "lastschrift", "gutschrift"),
        "Plattformabrechnung": ("etsy", "twitch", "spreadshirt", "billbee", "payout", "auszahlung", "settlement", "seller report", "transaktionsbericht", "creator payout"),
        "Buchhaltung / BWA": ("bwa", "einnahmen uberschuss", "euer", "buchfuhrung", "buchhaltung", "journal", "jahresabschluss", "steuerberater"),
        "Rechnung / Beleg": ("rechnung", "invoice", "rechnungsnummer", "rechnungsnr", "brutto", "netto", "gesamtbetrag", "lieferung"),
        "Vertrag / Versicherung": ("vertrag", "versicherung", "versicherungsschein", "police", "beitragsrechnung"),
    }
    scores = []
    for category, terms in rules.items():
        found = [term for term in terms if term in filename or term in content]
        score = sum(4 if term in filename else 1 for term in found)
        if score:
            scores.append((score, category, found))
    scores.sort(reverse=True)
    if not scores or scores[0][0] < 2:
        return "Zu prüfen", "Niedrig", "Keine eindeutigen Schlagwörter erkannt"
    best = scores[0]
    tied = len(scores) > 1 and scores[1][0] == best[0]
    confidence = "Niedrig" if tied else "Mittel"
    reason = "Erkannt: " + ", ".join(best[2][:4])
    if tied:
        return "Zu prüfen", confidence, reason + "; mehrere Kategorien passen"
    return best[1], confidence, reason


def document_display_name(filename: str, category: str) -> str:
    if category in {"Dokument", "Zu prüfen", "Sonstiges"}:
        return Path(filename).stem
    return category.replace(" / ", " – ")


def document_next_step(category: str) -> str:
    if category == "Zu prüfen":
        return "Vorschau mit dem Original vergleichen und die passende Kategorie auswählen."
    if category.startswith("Gewerbe") and category.endswith(("anmeldung", "ummeldung", "abmeldung")):
        return "Tätigkeit, Betriebsanschrift und Datum im Original kontrollieren und das Schreiben bei den Gewerbeunterlagen ablegen."
    if category.endswith("bescheid") or category in {"Finanzamt / Bescheid", "Fragebogen zur steuerlichen Erfassung", "Mahnung"}:
        return "Im Original prüfen, ob eine Antwort, Zahlung oder ein Nachweis verlangt wird. Bestätigte Termine unter Fristen eintragen."
    if category in {"Kontoauszug", "Bank / Kontoauszug", "Buchungstabelle"}:
        return "Zeitraum auf Lücken prüfen. Für die Buchungsliste bei Bedarf den CSV-Export des Kontos im Reiter Buchungen laden."
    if category == "Twitch-Analyse":
        return "Für den Auszahlungsabgleich im Twitch-Creator-Dashboard den Auszahlungsverlauf öffnen und den tatsächlichen Zahlungseingang auf dem Konto prüfen."
    if category == FEE_INVOICE:
        return "Im Original Rechnungsteller, Sitz, Leistungsmonat und Umsatzsteuerausweis prüfen. Das Ergebnis über „Etsy-Gebühren prüfen“ am Beleg speichern."
    if category == "Etsy-Abrechnung":
        return "Verkäufe, Gebühren, Erstattungen und Auszahlungen mit dem Konto abgleichen. Für Reverse Charge die monatliche Gebührenrechnung als PDF aus dem Etsy-Zahlkonto laden."
    if category.endswith("-Abrechnung") or category == "Plattformabrechnung":
        return "Verkäufe, Gebühren, Erstattungen und Auszahlungen mit dem Konto abgleichen. Eine Auszahlung kann mehrere Vorgänge zusammenfassen."
    if category in {"Rechnung", "Rechnung / Beleg", "Kassenbeleg", "Gutschrift"}:
        return "Betrag, Zahlung und geschäftlichen Bezug prüfen und den passenden Kontoumsatz suchen."
    return "Vorschau und Original vergleichen. Prüfen, zu welchem Jahr und Vorgang das Dokument gehört."


def possible_deadline_lines(text: str) -> list[str]:
    matches = (
        line.strip() for line in text.splitlines()
        if re.search(r"\b(?:frist|spatestens|spaetestens|fallig|faellig|innerhalb|zahlen sie|reichen sie|bis zum)\b", plain(line))
    )
    return list(dict.fromkeys(line[:220] for line in matches))[:6]


class App(TkinterDnD.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Steuerhelfer - Windows-App")
        self.geometry("1120x735")
        self.minsize(890, 640)
        self.conn = connect()
        self.pending_update = None
        self.update_busy = False
        preference = self.conn.execute("SELECT value FROM app_preferences WHERE name='appearance'").fetchone()
        self.dark_mode = preference is None or preference[0] == "dark"
        APP_HOME.mkdir(parents=True, exist_ok=True)
        summary_path = DATA / "drive_summary.json"
        seed_summary = ROOT / "data" / "drive_summary.json"
        if not summary_path.exists() and seed_summary.exists():
            shutil.copy2(seed_summary, summary_path)
        self.style = ttk.Style(self)
        self.option_add("*TCombobox*Listbox.font", "{Segoe UI} 11")
        self._build()
        self.apply_appearance()
        self.set_fullscreen(True)
        self.bind("<F11>", self.toggle_fullscreen)
        self.bind("<Escape>", self.leave_fullscreen, add="+")
        self.register_drag_targets(self)
        self.refresh_all()
        self.after_idle(present_window, self)
        self.after(2500, self.poll_updates)

    def _build(self) -> None:
        header = tk.Frame(self, background=NAVY, padx=22, pady=12)
        header.pack(fill="x")
        mark = tk.Canvas(header, width=40, height=40, background=NAVY, highlightthickness=0)
        mark.pack(side="left", padx=(0, 12))
        mark.create_oval(2, 2, 38, 38, fill="#66dbc7", outline="")
        mark.create_rectangle(13, 10, 27, 30, outline=NAVY, width=2)
        mark.create_line(16, 20, 19, 23, 24, 17, fill=NAVY, width=2)
        brand = tk.Frame(header, background=NAVY)
        brand.pack(side="left")
        tk.Label(brand, text="Steuerhelfer", font=("Segoe UI Semibold", 21), bg=NAVY, fg="#f5faff").pack(anchor="w")
        tk.Label(brand, text="Unterlagen, Buchungen und Steuertermine", font=("Segoe UI", 11), bg=NAVY, fg="#c1d1e4").pack(anchor="w")
        controls = tk.Frame(header, background=NAVY)
        controls.pack(side="right")
        tk.Label(controls, text=f"Version {CURRENT_VERSION}", bg=NAVY, fg="#c1d1e4", font=("Segoe UI", 10)).grid(
            row=0, column=0, columnspan=4, sticky="e", pady=(0, 3))
        self.appearance_button = ttk.Button(controls, command=self.toggle_appearance)
        self.appearance_button.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        self.update_button = ttk.Button(controls, text="Nach Updates suchen", command=self.update_clicked)
        self.update_button.grid(row=1, column=1, sticky="nsew")
        self.fullscreen_button = ttk.Button(controls, command=self.toggle_fullscreen)
        self.fullscreen_button.grid(row=1, column=2, sticky="nsew", padx=(8, 0))
        ttk.Button(controls, text="×", command=self.destroy, width=2).grid(row=1, column=3, sticky="nsew", padx=(8, 0))
        self.law_monitor = LawMonitor(self, self.conn)
        self.law_monitor.pack(fill="x")
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.overview = ttk.Frame(self.tabs, padding=18)
        self.bookings = ttk.Frame(self.tabs, padding=14)
        self.letters = ttk.Frame(self.tabs, padding=14)
        self.dates = ttk.Frame(self.tabs, padding=14)
        self.tasks = ttk.Frame(self.tabs, padding=14)
        self.guide = TaxGuide(self.tabs, self.conn, go_to_documents=lambda: self.tabs.select(self.letters))
        self.workflow = YearWorkflow(self.tabs, self.conn, self.guide, self.open_workflow_tab)
        self.tabs.add(self.workflow, text="Jahresfahrplan")
        self.tabs.add(self.guide, text="Steuerassistent")
        self.tax_calendar = TaxCalendar(self.tabs, self.conn)
        self.tabs.add(self.tax_calendar, text="Steuertermine")
        self.tabs.add(self.overview, text="Überblick")
        self.tabs.add(self.bookings, text="Buchungen")
        self.tabs.add(self.letters, text="Schreiben")
        self.tabs.add(self.dates, text="Fristen")
        self.tabs.add(self.tasks, text="Nächste Schritte")
        self._build_overview()
        self._build_bookings()
        self._build_letters()
        self._build_deadlines()
        self._build_tasks()
        self.tabs.bind("<<NotebookTabChanged>>", self.refresh_workflow)

    def set_fullscreen(self, on: bool):
        self.attributes("-fullscreen", on)
        self.fullscreen_button.configure(text="Fenster (F11)" if on else "Vollbild (F11)")

    def toggle_fullscreen(self, _event=None):
        self.set_fullscreen(not self.attributes("-fullscreen"))
        return "break"

    def leave_fullscreen(self, _event=None):
        if self.attributes("-fullscreen"):
            self.set_fullscreen(False)
            return "break"

    def apply_appearance(self):
        configure_theme(self.style, self.dark_mode)
        self.configure(background=current_color(self, BG))
        self.option_add("*TCombobox*Listbox.background", current_color(self, PAPER))
        self.option_add("*TCombobox*Listbox.foreground", current_color(self, INK))
        self.option_add("*TCombobox*Listbox.selectBackground", "#254d49" if self.dark_mode else "#d9eee9")
        self.option_add("*TCombobox*Listbox.selectForeground", current_color(self, INK))
        recolor(self, self.dark_mode)
        self.appearance_button.configure(text="Dunkelmodus: An" if self.dark_mode else "Dunkelmodus: Aus")
        self.doc_tree.tag_configure("review", background=current_color(self, "#fff0d6"), foreground=current_color(self, INK))
        self.law_monitor.refresh_badge()

    def toggle_appearance(self):
        dark = not self.dark_mode
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO app_preferences VALUES ('appearance', ?)", ("dark" if dark else "light",))
        self.dark_mode = dark
        self.apply_appearance()

    def open_workflow_tab(self, key):
        if key == "tax_calendar":
            self.tax_calendar.year.set(self.guide.active_year)
            self.tax_calendar.load()
        self.tabs.select(getattr(self, key))

    def refresh_workflow(self, _event=None):
        if self.tabs.select() == str(self.workflow):
            self.workflow.refresh()
        elif self.tabs.select() == str(self.guide):
            self.guide.refresh_tip()

    def _build_tasks(self) -> None:
        ttk.Label(self.tasks, text="Was ist als Nächstes dran?", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        ttk.Label(self.tasks, text="Bestandscheck anhand deiner Importe. Prüfe Zeiträume und Vollständigkeit am Original.").pack(anchor="w", pady=(5, 12))
        frame = ttk.Frame(self.tasks)
        frame.pack(fill="both", expand=True)
        self.task_list = ttk.Treeview(frame, columns=("area", "status", "step"), show="headings", selectmode="none")
        for column, heading, width in (("area", "Bereich", 185), ("status", "Im Steuerhelfer", 230), ("step", "Nächster Schritt", 570)):
            self.task_list.heading(column, text=heading)
            self.task_list.column(column, width=width)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.task_list.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.task_list.xview)
        self.task_list.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
        self.task_list.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

    def refresh_tasks(self) -> None:
        if not hasattr(self, "task_list"):
            return
        categories = dict(self.conn.execute("SELECT category, COUNT(*) FROM documents WHERE trashed_at IS NULL GROUP BY category"))
        documents = sum(categories.values())
        transactions = self.conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        review = self.conn.execute("SELECT COUNT(*) FROM documents WHERE trashed_at IS NULL AND (classification_confidence IN ('Mittel','Niedrig') OR category='Zu prüfen')").fetchone()[0]
        deadlines = self.conn.execute("SELECT COUNT(*) FROM deadlines WHERE status='Offen'").fetchone()[0]
        groups = (
            ("Gewerbeunterlagen", ("Gewerbeanmeldung", "Gewerbeummeldung", "Gewerbeabmeldung"), "Falls vorhanden, Gewerbemeldung ergänzen und Tätigkeit sowie Beginn prüfen."),
            ("Kontoauszüge", ("Kontoauszug", "Bank / Kontoauszug"), "Kontoauszüge des gewünschten Jahres sammeln und auf Lücken prüfen."),
            ("Plattformen", ("Etsy-Abrechnung", "Twitch-Abrechnung", "Spreadshirt-Abrechnung", "Plattformabrechnung"), "Für genutzte Plattformen Abrechnungen sammeln und Auszahlungen abgleichen."),
            ("Rechnungen und Belege", ("Rechnung", "Rechnung / Beleg"), "Belege sammeln und mit den Zahlungen abgleichen."),
            ("Finanzamt", ("Finanzamt / Bescheid", "Einkommensteuerbescheid", "Umsatzsteuerbescheid", "Gewerbesteuerbescheid", "Fragebogen zur steuerlichen Erfassung"), "Falls vorhanden, Schreiben auf verlangte Antworten und Termine prüfen."),
        )
        self.task_list.delete(*self.task_list.get_children())
        for title, kinds, step in groups:
            count = sum(categories.get(kind, 0) for kind in kinds)
            self.task_list.insert("", "end", values=(title, f"{count} erkannt" if count else "Noch nichts erkannt", step))
        self.task_list.insert("", "end", values=("CSV-Buchungen", f"{transactions} Buchungen", "Bank-CSV laden und die Spalten für Datum, Text und Betrag prüfen."))
        self.task_list.insert("", "end", values=("Dokumenttypen prüfen", f"{review} von {documents} Unterlagen", "Markierte Zeilen unter Schreiben öffnen und die Kategorie bestätigen."))
        self.task_list.insert("", "end", values=("Fristen", f"{deadlines} offen", "Termine erst nach Abgleich mit dem Original unter Fristen eintragen."))

    def register_drag_targets(self, widget) -> None:
        try:
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", self.handle_drop)
        except (AttributeError, tk.TclError):
            pass
        for child in widget.winfo_children():
            self.register_drag_targets(child)

    def handle_drop(self, event):
        paths = [Path(path) for path in self.tk.splitlist(event.data)]
        self.start_import_paths(paths, "Dateien")
        return event.action

    @staticmethod
    def _ignored_path(path: Path) -> bool:
        return path.name.lower() in {"desktop.ini", "thumbs.db", ".ds_store"} or path.name.startswith("~$") or path.suffix.lower() in {".tmp", ".partial"}

    def collect_import_entries(self, paths: list[Path]):
        entries = []
        seen = set()
        for selected in paths:
            if not selected.exists():
                continue
            if selected.is_dir():
                root = selected
                for source in root.rglob("*"):
                    if not source.is_file() or source.is_symlink() or self._ignored_path(source):
                        continue
                    key = str(source.resolve()).casefold()
                    if key not in seen:
                        entries.append((source, root.name, source.relative_to(root)))
                        seen.add(key)
            elif selected.is_file() and not self._ignored_path(selected):
                key = str(selected.resolve()).casefold()
                if key not in seen:
                    entries.append((selected, selected.parent.name or "Ablage", Path(selected.name)))
                    seen.add(key)
        return entries

    def start_import_paths(self, paths: list[Path], label: str) -> None:
        entries = self.collect_import_entries(paths)
        if not entries:
            messagebox.showinfo("Import", "Keine passenden Dateien gefunden.")
            return
        if not messagebox.askyesno("Dateiimport", f"{len(entries)} Dateien aus {label} lokal übernehmen und einordnen?"):
            return
        self.folder_button.configure(state="disabled")
        self.drop_hint.configure(text=f"Import läuft: 0 von {len(entries)} Dateien ...")
        threading.Thread(target=self._import_folder_worker, args=(entries,), daemon=True).start()

    def _build_overview(self) -> None:
        ttk.Label(self.overview, text="Gewerbe im Blick", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(self.overview, text="Belege, Buchungen und Fristen an einem Ort. Alles bleibt lokal auf diesem PC.", wraplength=900, foreground="#52606d").pack(anchor="w", pady=(4, 12))
        self.dashboard_cards = ttk.Frame(self.overview)
        self.dashboard_cards.pack(fill="x", pady=(0, 8))
        quick = ttk.Frame(self.overview)
        quick.pack(fill="x", pady=(0, 10))
        ttk.Button(quick, text="Zu prüfende Belege ansehen", command=lambda: self.tabs.select(self.letters)).pack(side="left")
        ttk.Button(quick, text="Fristen ansehen", command=lambda: self.tabs.select(self.dates)).pack(side="left", padx=8)
        ttk.Button(quick, text="Drive-Auswertung laden", command=self.import_drive_summary).pack(side="right")
        ttk.Label(self.overview, text="Drive-Auswertung", font=("Segoe UI", 14, "bold")).pack(anchor="w", pady=(4, 6))
        ttk.Label(self.overview, text="Gesichtete Zahlen aus dem Gewerbeordner; bitte mit Originalunterlagen abgleichen.", wraplength=900, foreground="#52606d").pack(anchor="w", pady=(0, 8))
        self.summary_cards = ttk.Frame(self.overview)
        self.summary_cards.pack(fill="x", pady=(0, 10))
        self.review_box = tk.Text(self.overview, height=13, wrap="word", font=("Segoe UI", 11), relief="solid", borderwidth=1,
                                  bg=PAPER, fg=INK, insertbackground=INK)
        self.review_box.pack(fill="both", expand=True)
        self.review_box.configure(state="disabled")
        ttk.Label(self.overview, text="Hinweis: Das Programm berechnet keine Steuer und sendet nichts ans Finanzamt oder ELSTER.", foreground="#8a4b08", wraplength=900).pack(anchor="w", pady=(12, 0))

    def _build_bookings(self) -> None:
        bar = ttk.Frame(self.bookings)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Button(bar, text="CSV importieren", command=self.import_csv).pack(side="left")
        ttk.Button(bar, text="Aktualisieren", command=self.refresh_transactions).pack(side="left", padx=8)
        ttk.Button(bar, text="Buchungen exportieren", command=self.export_transactions).pack(side="left")
        ttk.Button(bar, text="Übersicht drucken", command=lambda: open_bookings_report(self, self.conn, self.guide.active_year)).pack(side="right")
        cols = ("date", "description", "amount", "source")
        self.tx_tree = ttk.Treeview(self.bookings, columns=cols, show="headings")
        for key, title, width in (("date", "Datum", 115), ("description", "Buchungstext", 500), ("amount", "Betrag", 130), ("source", "Importdatei", 220)):
            self.tx_tree.heading(key, text=title)
            self.tx_tree.column(key, width=width, anchor="e" if key == "amount" else "w")
        self.tx_tree.pack(fill="both", expand=True)
        self.tx_status = ttk.Label(self.bookings, text="")
        self.tx_status.pack(anchor="w", pady=(8, 0))

    def _build_letters(self) -> None:
        self.drop_hint = ttk.Label(
            self.letters,
            text="Dateien hierher ziehen und ablegen: PDF, CSV, Bilder, Tabellen, Schreiben und mehr",
            anchor="center",
            padding=10,
            relief="ridge",
        )
        self.drop_hint.pack(fill="x", pady=(0, 10))
        bar = ttk.Frame(self.letters)
        bar.pack(fill="x", pady=(0, 10))
        self.folder_button = ttk.Button(bar, text="Gewerbeordner importieren", command=self.import_folder)
        self.folder_button.pack(side="left")
        ttk.Button(bar, text="Datei hinzufügen", command=self.import_document).pack(side="left", padx=8)
        ttk.Label(bar, text="Alles wird lokal kopiert; Originale bleiben unverändert.").pack(side="right")

        filters = ttk.Frame(self.letters)
        filters.pack(fill="x", pady=(0, 8))
        ttk.Label(filters, text="Suche:").pack(side="left")
        self.doc_search_var = tk.StringVar()
        search = ttk.Entry(filters, textvariable=self.doc_search_var, width=27)
        search.pack(side="left", padx=(6, 14))
        ttk.Label(filters, text="Typ:").pack(side="left")
        self.doc_category_var = tk.StringVar(value="Alle")
        self.doc_category_filter = ttk.Combobox(filters, textvariable=self.doc_category_var, values=("Alle",), state="readonly", width=18)
        self.doc_category_filter.pack(side="left", padx=6)
        HelpIcon(filters, "Kategorie filtern", "Wähle einen Dokumenttyp, um nur passende Unterlagen anzuzeigen. Bei »Alle« bleibt das gesamte Archiv sichtbar.").pack(side="left")
        self.trash_button = ttk.Button(filters, text="Papierkorb", command=self.open_trash)
        self.trash_button.pack(side="right")
        self.trash_selection = ttk.Button(filters, text="In den Papierkorb", command=self.trash_documents)
        self.trash_selection.pack(side="right", padx=(8, 7))
        self.trash_selection.state(["disabled"])
        self.doc_search_var.trace_add("write", lambda *_: self.refresh_documents())
        self.doc_category_filter.bind("<<ComboboxSelected>>", lambda *_: self.refresh_documents())

        tree_frame = ttk.Frame(self.letters)
        tree_frame.pack(fill="both", expand=True)
        columns = ("category", "name", "file_type", "location", "imported", "confidence")
        self.doc_tree = ttk.Treeview(tree_frame, columns=columns, show="headings", height=12)
        for key, title, width in (("category", "Dokumenttitel", 235), ("name", "Originaldatei", 205), ("file_type", "Format", 75), ("location", "Ordner", 140), ("imported", "Importiert", 100), ("confidence", "Sicherheit", 85)):
            self.doc_tree.heading(key, text=title)
            self.doc_tree.column(key, width=width, anchor="w")
        yscroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.doc_tree.yview)
        xscroll = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.doc_tree.xview)
        self.doc_tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.doc_tree.tag_configure("review", background="#fff0d6")
        self.doc_tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        self.doc_status = ttk.Label(self.letters, text="")
        self.doc_status.pack(anchor="w", pady=(5, 5))
        preview_bar = ttk.Frame(self.letters)
        preview_bar.pack(fill="x", pady=(3, 5))
        ttk.Label(preview_bar, text="Kategorie:").pack(side="left")
        self.doc_reclassify_var = tk.StringVar(value="Zu prüfen")
        self.doc_reclassify = ttk.Combobox(preview_bar, textvariable=self.doc_reclassify_var, state="readonly", width=28)
        self.doc_reclassify.configure(values=sorted(BASE_CATEGORIES | DOCUMENT_TITLES.keys()))
        self.doc_reclassify.pack(side="left", padx=6)
        ttk.Button(preview_bar, text="Kategorie speichern", command=self.save_document_category).pack(side="left", padx=(0, 10))
        ttk.Button(preview_bar, text="Titel ändern", command=self.rename_document).pack(side="left")
        self.archive_csv_button = ttk.Button(preview_bar, text="CSV in Buchungen übernehmen", command=self.import_archived_csv, state="disabled")
        self.archive_csv_button.pack(side="left", padx=6)
        self.etsy_fee_button = ttk.Button(preview_bar, text="Etsy-Gebühren prüfen", command=self.review_etsy_fee)
        ttk.Button(preview_bar, text="Originaldatei öffnen", command=self.open_document).pack(side="right")
        self.doc_text = tk.Text(self.letters, height=8, wrap="word", font=("Segoe UI", 11), relief="solid", borderwidth=1,
                                bg=PAPER, fg=INK, insertbackground=INK)
        self.doc_text.pack(fill="both", expand=True)
        self.doc_tree.bind("<<TreeviewSelect>>", self.show_document)
        self.doc_tree.bind("<Double-1>", lambda _event: self.open_document())
        self.doc_tree.bind("<Delete>", lambda _event: self.trash_documents())

    def _build_deadlines(self) -> None:
        bar = ttk.Frame(self.dates)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Button(bar, text="Frist hinzufügen", command=self.add_deadline).pack(side="left")
        ttk.Button(bar, text="Als erledigt markieren", command=self.complete_deadline).pack(side="left", padx=8)
        self.deadline_tree = ttk.Treeview(self.dates, columns=("due", "title", "status", "note"), show="headings")
        for key, title, width in (("due", "Fällig am", 125), ("title", "Aufgabe", 280), ("status", "Status", 130), ("note", "Notiz / Herkunft", 420)):
            self.deadline_tree.heading(key, text=title)
            self.deadline_tree.column(key, width=width, anchor="w")
        self.deadline_tree.pack(fill="both", expand=True)
        ttk.Label(self.dates, text="Alte Schreiben aus dem Ordner werden nicht automatisch als offene Fristen eingetragen.", foreground="#52606d").pack(anchor="w", pady=(10, 0))

    def refresh_all(self) -> None:
        self.refresh_summary()
        self.refresh_transactions()
        self.refresh_documents()
        self.refresh_deadlines()
        self.refresh_dashboard()

    def refresh_dashboard(self) -> None:
        if not hasattr(self, "dashboard_cards"):
            return
        self.refresh_tasks()
        for child in self.dashboard_cards.winfo_children():
            child.destroy()
        document_count = self.conn.execute("SELECT COUNT(*) FROM documents WHERE trashed_at IS NULL").fetchone()[0]
        review_count = self.conn.execute("SELECT COUNT(*) FROM documents WHERE trashed_at IS NULL AND (classification_confidence IN ('Niedrig','Mittel') OR category='Zu prüfen')").fetchone()[0]
        open_deadlines = self.conn.execute("SELECT COUNT(*) FROM deadlines WHERE status='Offen'").fetchone()[0]
        overdue = self.conn.execute("SELECT COUNT(*) FROM deadlines WHERE status='Offen' AND due_date<?", (date.today().isoformat(),)).fetchone()[0]
        income, expense = self.conn.execute("SELECT COALESCE(SUM(CASE WHEN amount_cents>0 THEN amount_cents ELSE 0 END),0), COALESCE(SUM(CASE WHEN amount_cents<0 THEN -amount_cents ELSE 0 END),0) FROM transactions").fetchone()
        items = (
            ("Belege", str(document_count), "lokal archiviert", "#eaf2ff"),
            ("Noch prüfen", str(review_count), "Kategorie unsicher", "#fff0d6" if review_count else "#e9f7ef"),
            ("Offene Fristen", str(open_deadlines), f"{overdue} überfällig" if overdue else "keine überfällig", "#fde8e7" if overdue else "#e9f7ef"),
            ("CSV-Buchungen", str(self.conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]), f"Einnahmen {display_money(income)} | Ausgaben {display_money(expense)}", "#e9f7ef"),
        )
        for index, (title, value, detail, color) in enumerate(items):
            card = tk.Frame(self.dashboard_cards, bg=color, padx=14, pady=10, highlightthickness=1, highlightbackground="#d8dee8")
            card.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 6, 0 if index == len(items) - 1 else 6))
            tk.Label(card, text=title, bg=color, fg="#344054", font=("Segoe UI", 11, "bold")).pack(anchor="w")
            tk.Label(card, text=value, bg=color, fg="#172b4d", font=("Segoe UI", 20, "bold")).pack(anchor="w", pady=(2, 0))
            tk.Label(card, text=detail, bg=color, fg="#52606d", font=("Segoe UI", 10), wraplength=215, justify="left").pack(anchor="w", pady=(2, 0))
            self.dashboard_cards.columnconfigure(index, weight=1, uniform="dashboard")
        recolor(self.dashboard_cards, self.dark_mode)

    def import_drive_summary(self) -> None:
        source = filedialog.askopenfilename(title="Drive-Zusammenfassung auswählen", filetypes=(("JSON-Dateien", "*.json"),))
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
                value = f"Vorläufiges Ergebnis: {profit}"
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
            return "-"
        cents = int((Decimal(str(value)) * 100).quantize(Decimal("1")))
        return display_money(cents)

    def poll_updates(self) -> None:
        self.check_for_updates(manual=False)
        self.after(30 * 60 * 1000, self.poll_updates)

    def update_clicked(self) -> None:
        if self.pending_update:
            self.offer_update(self.pending_update)
        else:
            self.check_for_updates(manual=True)

    def paint_update_button(self) -> None:
        if self.pending_update:
            text = f"Update {self.pending_update['version']} verfügbar"
            style = "UpdateAvailable.TButton"
        else:
            text, style = "Nach Updates suchen", "TButton"
        self.update_button.configure(state="normal", text=text, style=style)

    def check_for_updates(self, manual: bool = True) -> None:
        if self.update_busy:
            return
        self.update_busy = True
        if manual or self.pending_update is None:
            self.update_button.configure(state="disabled", text="Suche Updates …")

        def worker() -> None:
            try:
                result = get_update()
                error = None
            except Exception as exc:
                result, error = None, str(exc)
            self.after(0, lambda: self._finish_update_check(result, error, manual))
        threading.Thread(target=worker, daemon=True).start()

    def _finish_update_check(self, update: dict | None, error: str | None, manual: bool) -> None:
        self.update_busy = False
        if not error:
            self.pending_update = update
        self.paint_update_button()
        if error:
            if manual:
                messagebox.showerror("Updateprüfung", f"Die Updates konnten nicht abgerufen werden.\n\n{error}")
            return
        if not update:
            if manual:
                messagebox.showinfo("Updateprüfung", f"Du verwendest Version {CURRENT_VERSION}. Es ist kein neueres Update verfügbar.")
            return
        if manual:
            self.offer_update(update)

    def offer_update(self, update: dict) -> None:
        if self.update_busy:
            return
        if not messagebox.askyesno("Update verfügbar", f"Version {update['version']} ist verfügbar. Jetzt herunterladen und installieren?", parent=self):
            return
        self.update_busy = True
        self.update_button.configure(state="disabled", text="Update wird geladen …")
        def install_worker() -> None:
            try:
                download_and_install(update["download_url"], self)
            except Exception as exc:
                self.after(0, self._show_update_error, str(exc))
        threading.Thread(target=install_worker, daemon=True).start()

    def _show_update_error(self, error: str) -> None:
        self.update_busy = False
        self.paint_update_button()
        messagebox.showerror("Update fehlgeschlagen", error)

    def import_archived_csv(self):
        selected = self.doc_tree.selection()
        if not selected:
            return
        record = self.conn.execute("SELECT filename,stored_path FROM documents WHERE id=? AND trashed_at IS NULL AND file_type='CSV'",
                                   (int(selected[0]),)).fetchone()
        if record:
            self.import_csv(Path(record[1]), record[0])

    def import_csv(self, archived_file=None, original_name=None) -> None:
        file = archived_file or filedialog.askopenfilename(title="CSV auswählen", filetypes=(("CSV-Dateien", "*.csv"), ("Alle Dateien", "*.*")))
        if not file:
            return
        try:
            raw = Path(file).read_bytes()
            text = decode_text(raw)
            detected = csv_document_kind(text, re.sub(r"[_-]+", " ", plain(Path(original_name or file).stem)))
            if detected and detected[0] == "Twitch-Analyse":
                self.tabs.select(self.letters)
                if archived_file:
                    messagebox.showinfo("Twitch-Analyse", "Der Statistikexport liegt bereits unter Schreiben. Für Buchungen nutze den Kontoauszug mit dem tatsächlichen Twitch-Zahlungseingang.", parent=self)
                else:
                    self.import_document(Path(file))
                return
            try:
                dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,\t,")
            except csv.Error:
                dialect = csv.excel
            reader = csv.reader(io.StringIO(text, newline=""), dialect)
            rows = []
            while True:
                first_line = reader.line_num + 1
                row = next(reader, None)
                if row is None:
                    break
                if any(cell.strip() for cell in row):
                    rows.append((first_line, row))
            if len(rows) < 2:
                raise ValueError("Die CSV enthält keine Datenzeilen.")
            for index, (_, heading) in enumerate(rows[:12]):
                if all(suggested_columns(heading)) and index < len(rows) - 1:
                    rows = rows[index:]
                    break
            self.map_csv(Path(original_name or file), rows, raw)
        except (OSError, UnicodeDecodeError, csv.Error, ValueError) as exc:
            messagebox.showerror("CSV-Import", str(exc))

    def map_csv(self, path: Path, rows: list[tuple[int, list[str]]], raw: bytes) -> None:
        headers = rows[0][1]
        dialog = tk.Toplevel(self)
        dialog.title("CSV-Spalten zuordnen")
        dialog.transient(self)
        dialog.grab_set()
        ttk.Label(dialog, text="Welche Spalten enthalten Datum, Buchungstext und Betrag?").grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=14)
        options = [f"{i}: {h}" for i, h in enumerate(headers)]
        suggested = suggested_columns(headers)
        unset = "Bitte Spalte auswählen"
        vars_ = []
        explanations = (
            "Wähle die CSV-Spalte mit dem Buchungsdatum, zum Beispiel »Buchungstag«.",
            "Wähle die Spalte mit Verwendungszweck, Beschreibung oder Buchungstext.",
            "Wähle die Spalte mit dem Buchungsbetrag. Prüfe, ob Ausgaben in der CSV ein Minuszeichen haben.",
        )
        for row, label in enumerate(("Datum", "Buchungstext", "Betrag"), start=1):
            ttk.Label(dialog, text=label).grid(row=row, column=0, sticky="w", padx=14, pady=5)
            matches = suggested[row - 1]
            var = tk.StringVar(value=options[matches[0]] if len(matches) == 1 else unset)
            ttk.Combobox(dialog, textvariable=var, values=(unset, *options), state="readonly", width=48).grid(row=row, column=1, padx=14, pady=5)
            HelpIcon(dialog, label, explanations[row - 1]).grid(row=row, column=2, sticky="w", padx=(0, 10))
            vars_.append(var)
        def commit() -> None:
            try:
                if any(v.get() == unset for v in vars_):
                    raise ValueError("Bitte zuerst alle drei Spalten auswählen.")
                indices = [int(v.get().split(":", 1)[0]) for v in vars_]
                if len(set(indices)) != 3:
                    raise ValueError("Bitte drei verschiedene Spalten für Datum, Text und Betrag auswählen.")
                imported = skipped = duplicates = linked = 0
                imported_at = datetime.now().astimezone().isoformat(timespec="seconds")
                digest = hashlib.sha256(raw).hexdigest()
                mapping = json.dumps({name: {"spalte": index + 1, "titel": headers[index]}
                                      for name, index in zip(("Datum", "Buchungstext", "Betrag"), indices)}, ensure_ascii=False)
                with self.conn:
                    self.conn.execute("INSERT OR IGNORE INTO csv_originals(digest,payload) VALUES(?,?)", (digest, raw))
                    import_id = self.conn.execute("INSERT INTO csv_imports(filename,digest,imported_at,mapping) VALUES(?,?,?,?)",
                                                  (path.name, digest, imported_at, mapping)).lastrowid
                    for line, row in rows[1:]:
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
                        key = (tx_date, desc, cents, path.name)
                        cur = self.conn.execute("INSERT OR IGNORE INTO transactions(tx_date,description,amount_cents,source,created_at) VALUES(?,?,?,?,?)", (*key, imported_at))
                        if cur.rowcount:
                            imported += 1
                            tx_id, kind = cur.lastrowid, "Beim Import erfasst"
                        else:
                            duplicates += 1
                            old = self.conn.execute("SELECT id FROM transactions WHERE tx_date=? AND description=? AND amount_cents=? AND source=?", key).fetchone()
                            if old is None:
                                continue
                            tx_id, kind = old[0], "Nachträglich zugeordnet"
                        link = self.conn.execute("INSERT OR IGNORE INTO transaction_provenance VALUES(?,?,?,?)", (tx_id, import_id, line, kind))
                        if kind == "Nachträglich zugeordnet":
                            linked += link.rowcount
                    self.conn.execute("UPDATE csv_imports SET skipped=?,duplicates=? WHERE id=?", (skipped, duplicates, import_id))
                dialog.destroy()
                self.refresh_transactions()
                messagebox.showinfo("Import abgeschlossen", f"Neu übernommen: {imported}\nBereits vorhanden: {duplicates}\nZeilen mit nicht lesbaren Daten: {skipped}\nAltbuchungen mit Originaldatei verknüpft: {linked}")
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
        self.refresh_dashboard()

    def export_transactions(self) -> None:
        target = filedialog.asksaveasfilename(title="Buchungen exportieren", defaultextension=".csv", filetypes=(("CSV-Datei", "*.csv"),))
        if not target:
            return
        try:
            rows = self.conn.execute("SELECT tx_date,description,amount_cents,source FROM transactions ORDER BY tx_date,id").fetchall()
            with open(target, "w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow(("Datum", "Buchungstext", "Betrag EUR", "Importdatei"))
                for tx_date, description, cents, source in rows:
                    writer.writerow((tx_date, description, f"{Decimal(cents) / Decimal(100):.2f}".replace(".", ","), source))
            messagebox.showinfo("Export abgeschlossen", f"{len(rows)} Buchungen wurden als CSV exportiert.")
        except OSError as exc:
            messagebox.showerror("Export fehlgeschlagen", str(exc))

    def import_folder(self) -> None:
        selected = filedialog.askdirectory(title="Gewerbe-Ordner auswählen")
        if not selected:
            return
        self.start_import_paths([Path(selected)], Path(selected).name)

    def _import_folder_worker(self, entries) -> None:
        conn = connect()
        imported = duplicates = errors = 0
        try:
            # Hash records from older app versions so repeat imports are deduplicated too.
            for doc_id, stored_path in conn.execute("SELECT id,stored_path FROM documents WHERE sha256='' OR sha256 IS NULL").fetchall():
                path = Path(stored_path)
                if path.is_file():
                    try:
                        conn.execute("UPDATE documents SET sha256=? WHERE id=?", (sha256_file(path), doc_id))
                    except OSError:
                        pass
            conn.commit()
            batch = []
            pending_hashes = set()
            total = len(entries)
            for index, (source, group, relative) in enumerate(entries, start=1):
                try:
                    digest = sha256_file(source)
                    if digest in pending_hashes or conn.execute("SELECT 1 FROM documents WHERE sha256=? LIMIT 1", (digest,)).fetchone():
                        duplicates += 1
                        continue
                    destination = DOCS / "Import" / group / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if destination.exists():
                        destination = destination.with_name(f"{destination.stem}_{digest[:8]}{destination.suffix}")
                    shutil.copy2(source, destination)
                    extracted = extract_document_text(destination)
                    category, confidence, reason = classify_document(source, extracted)
                    relative_name = f"{group}/{relative.as_posix()}"
                    batch.append((source.name, str(destination), datetime.now().isoformat(timespec="seconds"), extracted, relative_name, category, digest, document_category(source), confidence, reason))
                    pending_hashes.add(digest)
                    imported += 1
                    if len(batch) >= 20:
                        conn.executemany("INSERT OR IGNORE INTO documents(filename,stored_path,imported_at,extracted_text,relative_path,category,sha256,file_type,classification_confidence,classification_reason) VALUES(?,?,?,?,?,?,?,?,?,?)", batch)
                        conn.commit()
                        batch.clear()
                        pending_hashes.clear()
                except Exception:
                    errors += 1
                if index % 10 == 0 or index == total:
                    self.after(0, lambda done=index: self.drop_hint.configure(text=f"Import läuft: {done} von {total} Dateien verarbeitet ..."))
            if batch:
                conn.executemany("INSERT OR IGNORE INTO documents(filename,stored_path,imported_at,extracted_text,relative_path,category,sha256,file_type,classification_confidence,classification_reason) VALUES(?,?,?,?,?,?,?,?,?,?)", batch)
                conn.commit()
        finally:
            conn.close()
        self.after(0, lambda: self._finish_folder_import(imported, duplicates, errors))

    def _finish_folder_import(self, imported: int, duplicates: int, errors: int) -> None:
        self.folder_button.configure(state="normal")
        if imported:
            self.tabs.select(self.letters)
        self.refresh_documents()
        self.drop_hint.configure(text="Dateien hierher ziehen und ablegen: PDF, CSV, Bilder, Tabellen, Schreiben und mehr")
        self.doc_status.configure(text=f"{imported} neu importiert | {duplicates} Dubletten übersprungen | {errors} Fehler")
        note = "\n\nBereits vorhandene Dateien können auch im Papierkorb liegen." if duplicates else ""
        messagebox.showinfo("Ordnerimport abgeschlossen", f"Neu importiert: {imported}\nBereits vorhanden: {duplicates}\nFehler: {errors}{note}")

    def import_document(self, source_file=None) -> None:
        file = source_file or filedialog.askopenfilename(title="Dateien auswählen", filetypes=(("Unterlagen", "*.pdf *.txt *.csv *.xlsx *.docx *.eml *.png *.jpg *.jpeg"), ("Alle Dateien", "*.*")))
        if not file:
            return
        source = Path(file)
        try:
            digest = sha256_file(source)
            existing = self.conn.execute("SELECT trashed_at FROM documents WHERE sha256=? ORDER BY trashed_at IS NOT NULL LIMIT 1", (digest,)).fetchone()
            if existing:
                message = "Diese Datei liegt im Papierkorb. Du kannst sie dort wiederherstellen." if existing[0] else "Diese Datei befindet sich bereits im Steuerhelfer."
                messagebox.showinfo("Bereits importiert", message)
                return
            DOCS.mkdir(parents=True, exist_ok=True)
            dest = DOCS / source.name
            if dest.exists():
                dest = DOCS / f"{source.stem}_{digest[:8]}{source.suffix}"
            shutil.copy2(source, dest)
            extracted = extract_document_text(dest)
            category, confidence, reason = classify_document(source, extracted)
            with self.conn:
                self.conn.execute("INSERT INTO documents(filename,stored_path,imported_at,extracted_text,relative_path,category,sha256,file_type,classification_confidence,classification_reason) VALUES(?,?,?,?,?,?,?,?,?,?)", (source.name, str(dest), datetime.now().isoformat(timespec="seconds"), extracted, source.name, category, digest, document_category(source), confidence, reason))
            self.refresh_documents()
            note = f"\n\n{document_next_step(category)}" if category == "Twitch-Analyse" else ""
            messagebox.showinfo("Import abgeschlossen", f"Einsortiert als: {category}\n\n{reason}{note}")
        except (OSError, sqlite3.Error) as exc:
            messagebox.showerror("Import fehlgeschlagen", str(exc))

    def refresh_documents(self) -> None:
        if not hasattr(self, "doc_tree"):
            return
        rows = self.conn.execute("""SELECT d.id,d.filename,d.imported_at,d.extracted_text,d.relative_path,
            d.category,d.file_type,d.classification_confidence,d.display_title,COALESCE(r.status, 0)
            FROM documents d LEFT JOIN etsy_fee_reviews r ON d.id=r.document_id
            WHERE d.trashed_at IS NULL ORDER BY d.category,d.relative_path COLLATE NOCASE""").fetchall()
        categories = [row[0] for row in self.conn.execute("SELECT DISTINCT category FROM documents WHERE trashed_at IS NULL ORDER BY category")]
        values = ["Alle", *categories]
        self.doc_category_filter.configure(values=values)
        self.doc_reclassify.configure(values=sorted(set(categories) | BASE_CATEGORIES | DOCUMENT_TITLES.keys()))
        if self.doc_category_var.get() not in values:
            self.doc_category_var.set("Alle")
        term = self.doc_search_var.get().strip().casefold()
        category_filter = self.doc_category_var.get()
        self.doc_tree.delete(*self.doc_tree.get_children())
        visible = 0
        for row in rows:
            doc_id, filename, imported_at, extracted, relative, category, file_type, confidence, custom_title, etsy_status = row
            title = custom_title or document_display_name(filename, category)
            if category_filter != "Alle" and category != category_filter:
                continue
            if term and term not in f"{title} {filename} {relative} {category} {extracted}".casefold():
                continue
            folder = str(Path(relative).parent)
            if folder == ".":
                folder = "-"
            etsy_check_open = category == FEE_INVOICE and file_type != "CSV" and etsy_status in (0, 1)
            if etsy_check_open:
                title += " · § 13b prüfen"
            tags = ("review",) if etsy_check_open or confidence in {"Niedrig", "Mittel"} or category == "Zu prüfen" else ()
            self.doc_tree.insert("", "end", iid=str(doc_id), values=(title, filename, file_type or "-", folder, imported_at[:10], confidence), tags=tags)
            visible += 1
        self.doc_status.configure(text=f"{visible} angezeigt | {len(rows)} Dateien insgesamt")
        trash_count = self.conn.execute("SELECT COUNT(*) FROM documents WHERE trashed_at IS NOT NULL").fetchone()[0]
        self.trash_button.configure(text=f"Papierkorb ({trash_count})")
        self.show_document()
        self.refresh_dashboard()

    def trash_documents(self) -> None:
        selected = self.doc_tree.selection()
        if not selected:
            return
        moved_at = datetime.now().isoformat(timespec="seconds")
        try:
            with self.conn:
                self.conn.executemany("UPDATE documents SET trashed_at=? WHERE id=? AND trashed_at IS NULL",
                                      ((moved_at, int(doc_id)) for doc_id in selected))
        except sqlite3.Error as exc:
            messagebox.showerror("Papierkorb", f"Verschieben fehlgeschlagen: {exc}", parent=self)
            return
        self.refresh_documents()
        self.doc_status.configure(text=f"{len(selected)} {'Dokument' if len(selected) == 1 else 'Dokumente'} in den Papierkorb verschoben.")

    def open_trash(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("Papierkorb · Steuerhelfer")
        dialog.transient(self)
        dialog.grab_set()
        dialog.geometry("725x390")
        dialog.minsize(525, 285)
        panel = ttk.Frame(dialog, padding=16)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Papierkorb", font=("Segoe UI Semibold", 18)).pack(anchor="w")
        ttk.Label(panel, text="Hier kannst du entfernte Dokumente wieder ins Archiv holen.", style="Muted.TLabel").pack(anchor="w", pady=(3, 10))
        table = ttk.Frame(panel)
        table.pack(fill="both", expand=True)
        tree = ttk.Treeview(table, columns=("title", "filename", "date"), show="headings", selectmode="extended")
        for key, title, width in (("title", "Dokumenttitel", 215), ("filename", "Originaldatei", 265), ("date", "Verschoben am", 150)):
            tree.heading(key, text=title)
            tree.column(key, width=width)
        bar = ttk.Scrollbar(table, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        status = ttk.Label(panel, style="Muted.TLabel")
        status.pack(anchor="w", pady=(8, 4))

        def update_list():
            tree.delete(*tree.get_children())
            rows = self.conn.execute("""SELECT id, filename, display_title, category, trashed_at
                FROM documents WHERE trashed_at IS NOT NULL ORDER BY trashed_at DESC, id DESC""").fetchall()
            for doc_id, filename, title, category, trashed_at in rows:
                timestamp = datetime.fromisoformat(trashed_at).strftime("%d.%m.%Y %H:%M")
                tree.insert("", "end", iid=str(doc_id), values=(title or document_display_name(filename, category), filename, timestamp))
            if rows:
                status.configure(text=f"{len(rows)} {'Dokument' if len(rows) == 1 else 'Dokumente'} im Papierkorb")
            else:
                status.configure(text="Der Papierkorb ist leer.")
            restore_button.state(["disabled"])

        def restore():
            selected = tree.selection()
            if not selected:
                return
            try:
                with self.conn:
                    self.conn.executemany("UPDATE documents SET trashed_at=NULL WHERE id=? AND trashed_at IS NOT NULL",
                                          ((int(doc_id),) for doc_id in selected))
            except sqlite3.Error as exc:
                messagebox.showerror("Papierkorb", f"Wiederherstellen fehlgeschlagen: {exc}", parent=dialog)
                return
            self.refresh_documents()
            update_list()
            status.configure(text=f"{len(selected)} {'Dokument' if len(selected) == 1 else 'Dokumente'} wiederhergestellt.")

        controls = ttk.Frame(panel)
        controls.pack(fill="x")
        restore_button = ttk.Button(controls, text="Wiederherstellen", style="Primary.TButton", command=restore)
        restore_button.pack(side="left")
        ttk.Button(controls, text="Schließen", command=dialog.destroy).pack(side="right")
        tree.bind("<<TreeviewSelect>>", lambda _event: restore_button.state(["!disabled"] if tree.selection() else ["disabled"]))
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        update_list()

    def show_document(self, _event=None) -> None:
        selected = self.doc_tree.selection()
        self.trash_selection.state(["!disabled"] if selected else ["disabled"])
        self.archive_csv_button.state(["disabled"])
        self.etsy_fee_button.pack_forget()
        if not selected:
            self.doc_text.delete("1.0", "end")
            return
        row = self.conn.execute("SELECT filename,stored_path,relative_path,category,extracted_text,file_type,classification_confidence,classification_reason,display_title FROM documents WHERE id=?", (int(selected[0]),)).fetchone()
        if not row:
            return
        filename, stored_path, relative, category, extracted, file_type, confidence, reason, custom_title = row
        if len(selected) == 1 and file_type == "CSV" and category != "Twitch-Analyse":
            self.archive_csv_button.state(["!disabled"])
        self.doc_reclassify_var.set(category)
        dates = sorted(set(re.findall(r"\b(?:0?[1-9]|[12]\d|3[01])[./](?:0?[1-9]|1[0-2])[./](?:20\d{2})\b", extracted)))
        title = custom_title or document_display_name(filename, category)
        details = f"Titel: {title}\nOriginaldatei: {filename}\nFormat: {file_type}\nKategorie: {category} ({confidence})\nGrund: {reason}\nOrdner: {relative}\nPfad: {stored_path}"
        details += "\n\nNächster Schritt: " + document_next_step(category)
        if category == FEE_INVOICE and file_type != "CSV":
            if len(selected) == 1:
                self.etsy_fee_button.pack(side="left", padx=6)
            review = self.conn.execute(
                "SELECT status, supplier, amount_cents FROM etsy_fee_reviews WHERE document_id=?", (int(selected[0]),)
            ).fetchone()
            details += "\n\nReverse Charge: " + REVIEW_STATES[review[0] if review else 0]
            if re.search(RC_WORDING, plain(extracted)):
                details += "\nHinweis zur Steuerschuldnerschaft im Text erkannt. Bitte im Original prüfen."
            if review and review[1]:
                details += f"\nRechnungsteller und Sitz: {review[1]}"
            if review and review[2] is not None:
                amount = review[2]
                details += f"\nGeprüfte Nettogebühren: {display_money(amount)}"
                details += f"\nRechnerische Umsatzsteuer (19 %): {display_money((amount * 19 + 50) // 100)}"
        deadline_lines = possible_deadline_lines(extracted)
        if deadline_lines:
            details += "\n\nMögliche Friststellen (im Original prüfen):\n" + "\n".join(deadline_lines)
        if dates:
            details += "\n\nErkannte Datumsangaben (bitte im Original prüfen): " + ", ".join(dates)
        preview = extracted[:16000] if extracted else "Für diesen Dateityp ist keine Textvorschau verfügbar. Die Originaldatei wurde lokal abgelegt."
        self.doc_text.delete("1.0", "end")
        self.doc_text.insert("1.0", details + "\n\n--- Vorschau ---\n" + preview)

    def review_etsy_fee(self) -> None:
        selected = self.doc_tree.selection()
        if len(selected) != 1:
            return
        doc_id = int(selected[0])
        row = self.conn.execute("""SELECT filename FROM documents
            WHERE id=? AND category=? AND file_type!='CSV' AND trashed_at IS NULL""", (doc_id, FEE_INVOICE)).fetchone()
        if row:
            open_review(self, doc_id, row[0], parse_amount, display_money)

    def rename_document(self) -> None:
        selected = self.doc_tree.selection()
        if not selected:
            messagebox.showinfo("Dokumenttitel", "Bitte zuerst ein Dokument auswählen.")
            return
        doc_id = selected[0]
        title = simpledialog.askstring("Dokumenttitel", "Titel im Steuerhelfer (leer für automatischen Titel):", initialvalue=self.doc_tree.set(doc_id, "category"), parent=self)
        if title is None:
            return
        with self.conn:
            self.conn.execute("UPDATE documents SET display_title=? WHERE id=?", (title.strip(), int(doc_id)))
        self.refresh_documents()
        if self.doc_tree.exists(doc_id):
            self.doc_tree.selection_set(doc_id)
            self.show_document()

    def save_document_category(self) -> None:
        selected = self.doc_tree.selection()
        if not selected:
            messagebox.showinfo("Kategorie", "Bitte zuerst eine Datei auswählen.")
            return
        category = self.doc_reclassify_var.get()
        if not category:
            return
        with self.conn:
            self.conn.execute("UPDATE documents SET category=?,classification_confidence='Manuell',classification_reason='Vom Benutzer geprüft oder geändert' WHERE id=?", (category, int(selected[0])))
        self.refresh_documents()
        if self.doc_tree.exists(selected[0]):
            self.doc_tree.selection_set(selected[0])
            self.show_document()

    def open_document(self) -> None:
        selected = self.doc_tree.selection()
        if not selected:
            messagebox.showinfo("Originaldatei", "Bitte zuerst eine Datei auswählen.")
            return
        row = self.conn.execute("SELECT stored_path FROM documents WHERE id=?", (int(selected[0]),)).fetchone()
        if not row or not Path(row[0]).is_file():
            messagebox.showerror("Originaldatei", "Die lokal abgelegte Datei wurde nicht gefunden.")
            return
        try:
            os.startfile(row[0])
        except OSError as exc:
            messagebox.showerror("Originaldatei", str(exc))

    def refresh_deadlines(self) -> None:
        if not hasattr(self, "deadline_tree"):
            return
        self.deadline_tree.delete(*self.deadline_tree.get_children())
        for row in self.conn.execute("SELECT id,due_date,title,status,note FROM deadlines ORDER BY due_date"):
            self.deadline_tree.insert("", "end", iid=str(row[0]), values=(row[1], row[2], row[3], row[4]))
        self.refresh_dashboard()

    def add_deadline(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("Frist eintragen")
        dialog.transient(self)
        dialog.grab_set()
        fields = {}
        for idx, (key, label, default) in enumerate((("title", "Aufgabe", ""), ("due", "Fällig am (TT.MM.JJJJ)", ""), ("note", "Notiz / Herkunft", ""))):
            ttk.Label(dialog, text=label).grid(row=idx, column=0, sticky="w", padx=12, pady=6)
            var = tk.StringVar(value=default)
            ttk.Entry(dialog, textvariable=var, width=48).grid(row=idx, column=1, padx=12, pady=6)
            HelpIcon(dialog, label, (
                "Beschreibe kurz, was zu tun ist, zum Beispiel »Unterlagen ans Finanzamt senden«.",
                "Trag das geprüfte Fälligkeitsdatum ein, zum Beispiel 15.01.2026.",
                "Notiere bei Bedarf, aus welchem Schreiben der Termin kommt.",
            )[idx]).grid(row=idx, column=2, sticky="w", padx=(0, 10))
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
            messagebox.showinfo("Fristen", "Bitte zuerst eine Frist auswählen.")
            return
        with self.conn:
            self.conn.execute("UPDATE deadlines SET status='Erledigt' WHERE id=?", (int(selected[0]),))
        self.refresh_deadlines()


if __name__ == "__main__":
    App().mainloop()



