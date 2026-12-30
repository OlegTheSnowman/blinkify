"""Builds the portable app and the release zip.

Usage: python build.py [target folder]   (default D:\\apps\\Blinkify)

PyInstaller builds into build\\dist first. The result is then mirrored into
the target folder with robocopy, skipping its data folder, so rebuilding
never wipes your settings or sign-in. dist\\Blinkify-win64.zip and its
.sha256 file are what a GitHub release needs for the updater.
"""

import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from blinkify import __version__  # noqa: E402

# wx loads this by name at run time, so PyInstaller does not see it. Without it
# wx reports WebView2 as missing, unless another program has the file on PATH.
WEBVIEW2_LOADER = os.path.join(os.path.dirname(importlib.util.find_spec("wx").origin), "WebView2Loader.dll")

TARGET = sys.argv[1] if len(sys.argv) > 1 else r"D:\apps\Blinkify"
BUILD = os.path.join(ROOT, "build")
DIST = os.path.join(ROOT, "dist")


def main():
    subprocess.check_call([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", "Blinkify", "--collect-all", "accessible_output2",
        "--add-binary", WEBVIEW2_LOADER + os.pathsep + ".",
        "--distpath", os.path.join(BUILD, "dist"), "--workpath", os.path.join(BUILD, "work"),
        "--specpath", BUILD, os.path.join(ROOT, "Blinkify.pyw"),
    ], cwd=ROOT)
    app = os.path.join(BUILD, "dist", "Blinkify")
    shutil.copy(os.path.join(ROOT, "README.md"), os.path.join(app, "README.md"))

    os.makedirs(TARGET, exist_ok=True)
    rc = subprocess.call(["robocopy", app, TARGET, "/MIR", "/XD", os.path.join(TARGET, "data"),
                          "/R:3", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP"])
    if rc >= 8:
        raise SystemExit(f"robocopy failed with code {rc} (is Blinkify running?)")

    os.makedirs(DIST, exist_ok=True)
    zip_path = os.path.join(DIST, "Blinkify-win64.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, _dirs, files in os.walk(app):
            for name in files:
                full = os.path.join(folder, name)
                z.write(full, os.path.join("Blinkify", os.path.relpath(full, app)))
    digest = hashlib.sha256(open(zip_path, "rb").read()).hexdigest()
    with open(zip_path + ".sha256", "w") as f:
        f.write(f"{digest}  Blinkify-win64.zip\n")
    print(f"Built Blinkify {__version__} into {TARGET}")
    print(f"Release files: {zip_path} (+ .sha256)")


if __name__ == "__main__":
    main()
