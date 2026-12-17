"""Updates the portable app from GitHub releases.

A release is a tag like v0.2.0 with an asset named Blinkify-win64.zip (and,
if present, Blinkify-win64.zip.sha256 to verify the download). Applying it:
unpack into data\\update, start a hidden PowerShell script that waits for
Blinkify to exit, mirrors the new files over the app folder (keeping the
data folder with your settings), then starts Blinkify again.
"""

import hashlib
import os
import shutil
import subprocess
import time
import zipfile

import requests

from blinkify import UPDATE_REPO, __version__
from blinkify.config import APP_DIR, DATA_DIR, FROZEN

ASSET = "Blinkify-win64.zip"
API = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"
HEADERS = {"User-Agent": "Blinkify-updater", "Accept": "application/vnd.github+json"}
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000

APPLY_SCRIPT = r"""param([int]$WaitPid, [string]$Source, [string]$Target, [string]$Exe)
try { Wait-Process -Id $WaitPid -Timeout 60 -ErrorAction SilentlyContinue } catch {}
Start-Sleep -Milliseconds 500
$data = Join-Path $Target 'data'
robocopy $Source $Target /MIR /XD $data /R:10 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -lt 8) { Remove-Item -Recurse -Force $Source -ErrorAction SilentlyContinue }
Start-Process -FilePath $Exe
"""


class UpdateError(Exception):
    pass


def parse_version(text):
    parts = []
    for p in text.strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def check():
    """Returns None when up to date, else a dict with version, notes, url, sha_url."""
    # GitHub caches this answer for up to 60 seconds; asking for a fresh copy
    # means a release shows up the moment it is published.
    r = requests.get(API, headers=dict(HEADERS, **{"Cache-Control": "no-cache"}),
                     params={"fresh": str(int(time.time()))}, timeout=15)
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise UpdateError(f"GitHub answered {r.status_code}.")
    rel = r.json()
    tag = rel.get("tag_name", "")
    if parse_version(tag) <= parse_version(__version__):
        return None
    assets = {a.get("name"): a.get("browser_download_url") for a in rel.get("assets", [])}
    if ASSET not in assets:
        raise UpdateError(f"Release {tag} has no {ASSET} file.")
    return {"version": tag.lstrip("vV"), "notes": (rel.get("body") or "").strip(),
            "url": assets[ASSET], "sha_url": assets.get(ASSET + ".sha256")}


def download_and_stage(info, progress=None):
    """Downloads and unpacks the release. Returns the folder holding the new app files."""
    if not FROZEN:
        raise UpdateError("Updates only work in the built app. From source, use git pull.")
    work = os.path.join(DATA_DIR, "update")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    zip_path = os.path.join(work, ASSET)
    digest = hashlib.sha256()
    with requests.get(info["url"], headers=HEADERS, stream=True, timeout=30) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        with open(zip_path, "wb") as f:
            for chunk in r.iter_content(256 * 1024):
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress and total:
                    progress(int(done * 100 / total))
    if info.get("sha_url"):
        expected = requests.get(info["sha_url"], headers=HEADERS, timeout=15).text.split()[0].lower()
        if expected != digest.hexdigest():
            raise UpdateError("The download is damaged (checksum does not match). Try again later.")
    new_dir = os.path.join(work, "new")
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(new_dir)
    os.remove(zip_path)
    inner = os.path.join(new_dir, "Blinkify")
    src = inner if os.path.isdir(inner) else new_dir
    if not os.path.exists(os.path.join(src, "Blinkify.exe")):
        raise UpdateError("The release does not contain Blinkify.exe.")
    return src


def apply_and_restart(src, app_dir=APP_DIR, exe=None, script_dir=None):
    """Starts the hidden script that swaps the files once this process exits.

    PowerShell gets a hidden console (CREATE_NO_WINDOW). Do not add
    DETACHED_PROCESS: with no console at all PowerShell exits at once and
    the update silently never applies (the 0.1.0 bug)."""
    script = os.path.join(script_dir or os.path.join(DATA_DIR, "update"), "apply.ps1")
    with open(script, "w", encoding="utf-8") as f:
        f.write(APPLY_SCRIPT)
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", script,
            "-WaitPid", str(os.getpid()), "-Source", src, "-Target", app_dir,
            "-Exe", exe or os.path.join(app_dir, "Blinkify.exe")]
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:
        # Leave any job object, so the script survives Blinkify closing.
        return subprocess.Popen(args, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, close_fds=True)
    except OSError:
        return subprocess.Popen(args, creationflags=flags, close_fds=True)
