# Steuerhelfer fuer Windows

Lokale Windows-Desktop-App zum Sammeln und Vorsortieren von Unterlagen fuer ein kleines Gewerbe. Steuer- und Kontodaten bleiben im Benutzerprofil unter `%LOCALAPPDATA%\Steuerhelfer\data`.

## Funktionen

- Dateien und ganze Ordner per Drag-and-drop oder Dateiauswahl importieren; Unterordner werden mit uebernommen.
- PDF, CSV, TXT, XLSX, XLS, ODS, DOCX, EML, MSG und gaengige Bildformate werden erkannt. Andere Dateitypen werden ebenfalls lokal archiviert und als "Zu pruefen" einsortiert.
- Textvorschau fuer haeufige Formate. Eingescannte PDFs und Bilder werden mit gebuendelter deutscher/englischer OCR ausgelesen.
- Vorschlaege fuer Finanzamt, Kontoauszuege, Plattformabrechnungen, Buchhaltung, Belege und Vertraege. Treffer mit niedriger Sicherheit werden sichtbar markiert; Kategorien koennen manuell geaendert werden.
- Volltextsuche, Vorschau, erkannte Datumsangaben und Zugriff auf die lokal archivierte Originaldatei.
- CSV-Kontoauszuege mit frei zuordenbaren Spalten importieren und Buchungen als CSV exportieren.
- Uebersicht mit Belegbestand, Pruefbedarf, Fristen sowie Einnahmen und Ausgaben.
- Updates aus GitHub Releases installieren; nach dem Update startet die App automatisch wieder.

Die Ordnerauswahl funktioniert mit lokal verfuegbaren Ordnern, zum Beispiel mit Google Drive fuer Desktop oder einem heruntergeladenen Ordner. Der Import laedt nichts ins Internet hoch und veraendert die Drive-Originale nicht.

## Build und Release

GitHub Actions baut den Windows-Installer aus Versions-Tags wie `v0.3.0`. Der Workflow installiert die Abhaengigkeiten, OCR-Engine und deutsche Sprachdaten, baut die App mit PyInstaller und veroeffentlicht `Steuerhelfer-Setup.exe` als Release-Asset.

Fuer einen lokalen Build werden Python 3.12, Inno Setup 6, Tesseract OCR sowie `deu.traineddata` benoetigt. `build_windows.ps1` prueft die OCR-Voraussetzungen.

Die SQLite-Datenbank und importierten Schreiben liegen im Benutzerprofil und werden durch App-Updates nicht ueberschrieben. Die persoenliche Datei `data/drive_summary.json` ist von Git ausgeschlossen und nicht Teil des oeffentlichen Installers.

Die App erstellt oder uebermittelt keine Steuererklaerungen. Automatische Kategorien und Datumsangaben sind Vorschlaege und muessen am Original geprueft werden. Die CSV-Buchungsspalten muessen beim Import bestaetigt werden.

