"""Settings file location and contents.

The built app is portable: everything it saves goes in a "data" folder next
to Blinkify.exe, so the whole folder can move to another drive or computer.
Run from source, it uses %APPDATA%\\Blinkify instead, outside the repo.
"""

import json
import os
import sys
import threading

FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = (os.path.join(APP_DIR, "data") if FROZEN
            else os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Blinkify"))
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")

DEFAULTS = {
    "client_id": "",
    "refresh_token": "",
    "start_local_player": True,
    "media_keys": True,
    "speech": True,
    "seek_seconds": 10,
    "volume_step": 5,
    "check_updates": True,
    "smooth_controls": True,
    "fade_seconds": 4,
    "autoplay": True,
    "player_volume": 100,
    "last_parts": {},   # podcast or audiobook uri -> the episode or chapter heard last
    "lyrics_font_size": 14,
}


class Config:
    def __init__(self, path=CONFIG_PATH):
        self.path = path
        self._lock = threading.Lock()
        self.data = dict(DEFAULTS)
        try:
            with open(path, encoding="utf-8") as f:
                self.data.update(json.load(f))
        except (OSError, ValueError):
            pass

    def __getitem__(self, key):
        return self.data.get(key, DEFAULTS.get(key))

    def __setitem__(self, key, value):
        self.data[key] = value
        self.save()

    def update(self, **values):
        self.data.update(values)
        self.save()

    def save(self):
        with self._lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, self.path)
