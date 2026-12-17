"""Updates the portable app from GitHub releases.

A release is a tag like v0.2.0 with an asset named Blinkify-win64.zip (and,
if present, Blinkify-win64.zip.sha256 to verify the download). Applying it:
unpack into data\\update, start the new Blinkify.exe with --finish-update; it
waits for the old one to exit, copies itself over the app folder (keeping
the data folder with your settings), then starts the updated Blinkify.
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


def apply_and_restart(src, app_dir=APP_DIR, launcher=None):
    """Starts the new Blinkify.exe in "finish update" mode and returns at once.
    It waits for this process to exit, copies itself over app_dir (keeping the
    data folder) and starts the updated app. No PowerShell or scripts involved.
    launcher replaces the new exe's command line in tests."""
    cmd = (launcher or [os.path.join(src, "Blinkify.exe")]) + ["--finish-update", str(os.getpid()), src, app_dir]
    return subprocess.Popen(cmd, close_fds=True, creationflags=CREATE_NO_WINDOW)


def _wait_for_exit(pid, timeout_s=60):
    import ctypes
    k32 = ctypes.WinDLL("kernel32")
    handle = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if handle:
        k32.WaitForSingleObject(handle, int(timeout_s * 1000))
        k32.CloseHandle(handle)


def _copy_with_retry(a, b, tries=20):
    for i in range(tries):
        try:
            shutil.copy2(a, b)
            return
        except OSError:
            if i == tries - 1:
                raise
            time.sleep(0.5)


def finish_update(pid, src, target, exe=None):
    """Runs inside the new exe. Mirrors src into target, except target\\data."""
    log_path = os.path.join(target, "data", "update.log")

    def note(text):
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%dT%H:%M:%S ") + text + "\n")
        except OSError:
            pass

    note(f"waiting for process {pid}")
    _wait_for_exit(int(pid))
    time.sleep(0.5)
    data = os.path.normcase(os.path.join(target, "data"))
    try:
        wanted = set()
        for folder, _dirs, files in os.walk(src):
            rel = os.path.relpath(folder, src)
            dest = os.path.normpath(os.path.join(target, rel))
            os.makedirs(dest, exist_ok=True)
            for name in files:
                _copy_with_retry(os.path.join(folder, name), os.path.join(dest, name))
                wanted.add(os.path.normcase(os.path.join(dest, name)))
            wanted.add(os.path.normcase(dest))
        for folder, dirs, files in os.walk(target, topdown=False):
            if os.path.normcase(folder).startswith(data):
                continue
            for name in files:
                p = os.path.join(folder, name)
                if os.path.normcase(p) not in wanted:
                    os.remove(p)
            for name in dirs:
                p = os.path.join(folder, name)
                if os.path.normcase(p) not in wanted and not os.path.normcase(p).startswith(data):
                    shutil.rmtree(p, ignore_errors=True)
        note("files copied")
    except OSError as e:
        note(f"copy failed: {e}")
    try:
        subprocess.Popen([exe or os.path.join(target, "Blinkify.exe")], close_fds=True)
        note("started the updated app")
    except OSError as e:
        note(f"could not start the app: {e}")


def cleanup():
    """Removes a finished update's leftovers. Called when the app starts normally."""
    if FROZEN:
        shutil.rmtree(os.path.join(DATA_DIR, "update"), ignore_errors=True)
