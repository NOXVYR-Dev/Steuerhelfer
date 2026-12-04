"""GitHub Releases update checker for the Windows installer."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse


APP_NAME = "Steuerhelfer"
CURRENT_VERSION = (Path(__file__).with_name("version.txt").read_text(encoding="utf-8").strip())
CONFIG_PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP_NAME / "update_config.json"
DEFAULT_CONFIG = Path(__file__).with_name("update_config.json")


def _read_config() -> dict:
    path = CONFIG_PATH if CONFIG_PATH.exists() else DEFAULT_CONFIG
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _version_tuple(value: str) -> tuple[int, ...]:
    cleaned = value.strip().lstrip("v")
    parts = re.findall(r"\d+", cleaned)
    return tuple(int(part) for part in parts) or (0,)


def get_update() -> dict | None:
    config = _read_config()
    repo = config.get("github_repository", "")
    asset_name = config.get("asset_name", "Steuerhelfer-Setup.exe")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        return None

    url = f"https://api.github.com/repos/{repo}/releases/latest"
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "Steuerhelfer-Updater"})
    with urllib.request.urlopen(request, timeout=8) as response:
        release = json.loads(response.read().decode("utf-8"))

    latest = str(release.get("tag_name", "")).lstrip("v")
    if not latest or _version_tuple(latest) <= _version_tuple(CURRENT_VERSION):
        return None
    for asset in release.get("assets", []):
        if asset.get("name") == asset_name and asset.get("state") == "uploaded":
            return {"version": latest, "download_url": asset["browser_download_url"], "name": asset_name}
    raise RuntimeError(f"Release {latest} exists but has no {asset_name} installer asset.")


def download_and_install(download_url: str, app_window) -> Path:
    """Download the official setup, wait for the app to close, then reopen it."""
    parsed = urlparse(download_url)
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com":
        raise RuntimeError("The installer URL is not a trusted GitHub release URL.")
    request = urllib.request.Request(download_url, headers={"User-Agent": "Steuerhelfer-Updater"})
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = response.read()
    if not payload.startswith(b"MZ"):
        raise RuntimeError("The downloaded file is not a Windows installer.")

    target_dir = Path(tempfile.gettempdir()) / APP_NAME / "updates"
    target_dir.mkdir(parents=True, exist_ok=True)
    installer = target_dir / "Steuerhelfer-Setup.exe"
    installer.write_bytes(payload)
    installed_app = Path(sys.executable) if getattr(sys, "frozen", False) else (
        Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / APP_NAME / "Steuerhelfer.exe")
    handoff = target_dir / "install-and-restart.ps1"
    def ps_quote(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"
    script = f'''$ErrorActionPreference = "Stop"
$processId = {os.getpid()}
$installer = {ps_quote(str(installer))}
$app = {ps_quote(str(installed_app))}
try {{ Wait-Process -Id $processId -ErrorAction SilentlyContinue }} catch {{ }}
$setup = Start-Process -FilePath $installer -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART') -Wait -PassThru
if ($setup.ExitCode -eq 0 -and (Test-Path -LiteralPath $app)) {{ Start-Process -FilePath $app -WindowStyle Normal }}
'''
    handoff.write_text(script, encoding="utf-8-sig")
    powershell = os.environ.get("SystemRoot", r"C:\Windows") + r"\System32\WindowsPowerShell\v1.0\powershell.exe"
    subprocess.Popen([powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(handoff)], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)
    app_window.after(1200, app_window.destroy)
    return installer

