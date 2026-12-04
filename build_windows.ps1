$ErrorActionPreference = "Stop"
$Project = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Project

python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

if (-not (Get-Command iscc.exe -ErrorAction SilentlyContinue)) {
    throw "Inno Setup 6 is required. Install Inno Setup 6, then rerun this script."
}

pyinstaller --noconfirm --clean --onedir --windowed --name Steuerhelfer `
  --add-data "version.txt;." `
  --add-data "update_config.json;." `
  --collect-all pypdf `
  --collect-all openpyxl `
  --collect-all docx `
  main.py

iscc.exe /DAppVersion=0.1.0 Steuerhelfer.iss
Write-Host "Installer created at $Project\Output\Steuerhelfer-Setup.exe"

