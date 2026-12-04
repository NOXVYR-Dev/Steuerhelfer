# Steuerhelfer fuer Windows

Lokale Windows-Desktop-App fuer CSV-Buchungen, Finanzamtsschreiben und Fristen. Steuer- und Kontodaten bleiben im Benutzerprofil unter `%LOCALAPPDATA%\Steuerhelfer\data`.

## Gewerbe-Ordner importieren

Im Reiter **Schreiben** auf **Gewerbe-Ordner importieren** klicken und den lokal verfuegbaren Ordner auswaehlen. Die App kopiert Dateien und Unterordner in ihr lokales Archiv, erkennt Dateitypen, entfernt Dubletten anhand des SHA-256-Hashes und bietet Suche, Filter, Textvorschau sowie das Oeffnen des Originals.

PDF, CSV, TXT, XLSX und DOCX erhalten, soweit moeglich, eine Textvorschau. Scans, Bilder und nicht unterstuetzte Dateiformate werden trotzdem archiviert; OCR fuer Scans ist noch nicht enthalten. CSV-Dateien werden im Archiv angezeigt, aber nicht automatisch als Buchungen verbucht: dafuer muss die passende Spaltenzuordnung bestaetigt werden.

Der Ordner muss auf Windows lokal verfuegbar sein, zum Beispiel ueber Google Drive fuer Desktop oder als heruntergeladener und entpackter Ordner. Der Import laedt nichts ins Internet hoch und veraendert die Drive-Originale nicht.

## Windows-Installer und Updates

Der Installer wird auf GitHub Actions fuer Windows x64 gebaut. Benoetigt werden Python 3.12, PyInstaller und Inno Setup 6; der Workflow installiert die Build-Abhaengigkeiten automatisch.

1. Einen Versions-Tag wie `v0.2.0` pushen.
2. GitHub Actions baut `Steuerhelfer-Setup.exe` und haengt den Installer an die GitHub Release.
3. Installierte Apps pruefen beim Start auf neuere Releases und fragen vor der Installation.

Die SQLite-Datenbank, importierten Schreiben und Drive-Zusammenfassung liegen im Benutzerprofil und werden durch App-Updates nicht ueberschrieben. Die persoenliche Datei `data/drive_summary.json` ist in `.gitignore` ausgeschlossen und nicht Teil des oeffentlichen Installers.

Die App erstellt oder uebermittelt keine Steuererklaerungen. Erkannte Datumsangaben sind Hinweise und muessen am Original geprueft werden.

