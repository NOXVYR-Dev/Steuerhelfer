# Steuerhelfer fuer Windows

Lokale Windows-Desktop-App fuer CSV-Buchungen, Finanzamtsschreiben und Fristen. Steuer- und Kontodaten bleiben im Benutzerprofil unter `%LOCALAPPDATA%\Steuerhelfer\data`.

## Windows-Installer bauen

Der Installer wird auf GitHub Actions fuer Windows x64 gebaut. Benoetigt werden Python 3.12, PyInstaller und Inno Setup 6; der Workflow installiert die Build-Abhaengigkeiten automatisch.

1. Das Projekt in ein GitHub-Repository `NOXVYR-Dev/Steuerhelfer` legen.
2. Einen Versions-Tag wie `v0.1.0` pushen.
3. GitHub Actions baut `Steuerhelfer-Setup.exe` und haengt den Installer an die GitHub Release an.
4. Installierte Apps pruefen beim Start auf neuere Releases. Das Update wird nur nach bestaetigter Rueckfrage installiert.

Fuer ein Update die Versionsnummer in `version.txt` erhoehen und einen neuen Tag pushen. Die Releases muessen oeffentlich lesbar sein, damit die App sie ohne Zugangsdaten abrufen kann.

## Nutzerdaten und Drive-Auswertung

Die SQLite-Datenbank, importierten Schreiben und Drive-Zusammenfassung liegen im Benutzerprofil und werden durch App-Updates nicht ueberschrieben. Die persoenliche Datei `data/drive_summary.json` ist in `.gitignore` ausgeschlossen und wird nicht in den oeffentlichen Installer gepackt. Nach der Installation kann sie ueber **Drive-Auswertung laden** importiert werden.

Der Updater fragt nur die GitHub-Releases-API ab und laedt den Installer ueber HTTPS. Buchungen, Dokumente und Steuerdaten werden nicht hochgeladen.

## Grenzen des Prototyps

- CSV-Spalten werden beim Import manuell zugeordnet.
- Datumsangaben aus Schreiben sind Hinweise, keine automatisch bestaetigten Fristen.
- Scans und Bilder werden lokal gesichert; OCR ist noch nicht enthalten.
- Die App erstellt oder uebermittelt keine Steuererklaerungen.

