$ErrorActionPreference = "Stop"
$Project = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Project

python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

$Tesseract = Get-Command tesseract.exe -ErrorAction SilentlyContinue
if (-not $Tesseract) {
    throw "Tesseract OCR with German language data is required. Install Tesseract and deu.traineddata first."
}
$TesseractDir = Split-Path -Parent $Tesseract.Source
if (-not (Test-Path (Join-Path $TesseractDir "tessdata\deu.traineddata"))) {
    throw "German OCR data missing: $TesseractDir\tessdata\deu.traineddata"
}

if (-not (Get-Command iscc.exe -ErrorAction SilentlyContinue)) {
    throw "Inno Setup 6 is required. Install Inno Setup 6, then rerun this script."
}

pyinstaller --noconfirm --clean --onedir --windowed --name Steuerhelfer `
  --add-data "version.txt;." `
  --add-data "update_config.json;." `
  --add-data "$TesseractDir;tesseract" `
  --collect-all tkinterdnd2 `
  --collect-all pypdf `
  --collect-all pypdfium2 `
  --collect-all pytesseract `
  --collect-all openpyxl `
  --collect-all docx `
  --collect-all xlrd `
  --collect-all odf `
  --collect-all extract_msg `
  --collect-all truststore `
  main.py

$SteuerhelferVersion = (Get-Content -Raw version.txt).Trim()
iscc.exe "/DAppVersion=$SteuerhelferVersion" Steuerhelfer.iss
Write-Host "Installer created at $Project\Output\Steuerhelfer-Setup.exe"
