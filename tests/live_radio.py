"""Read-only check of Blinkify Radio against the real Spotify account.

Shows whether Spotify still returns artist genres and lets apps read public
playlists (the two signals the radio leans on), then prints a radio batch
for a seed song. Plays nothing and changes nothing. Close Blinkify first:
it shares the saved sign-in, which can change when used.
Usage: python tests/live_radio.py ["song name"]   (built app data folder by default)
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blinkify.api import Spotify, SpotifyError  # noqa: E402
from blinkify.auth import Auth  # noqa: E402
from blinkify.config import Config  # noqa: E402
from blinkify.radio import Radio  # noqa: E402

cfg_path = os.environ.get("BLINKIFY_CONFIG", r"D:\apps\Blinkify\data\config.json")
api = Spotify(Auth(Config(cfg_path)))
song = sys.argv[1] if len(sys.argv) > 1 else "All I Want for Christmas Is You Mariah Carey"
seed = (api.search(song, ["track"], 0, 1).get("tracks") or {}).get("items", [None])[0]
print("seed:", seed["name"], "-", seed["artists"][0]["name"])
art = api.artist(seed["artists"][0]["id"])
print("genres returned:", art.get("genres"))
pls = (api.search("christmas hits", ["playlist"], 0, 10).get("playlists") or {}).get("items") or []
for p in [p for p in pls if p][:3]:
    try:
        n = len(api.playlist_items(p["id"]).get("items", []))
        print(f"read playlist '{p['name']}' by {p['owner'].get('id')}: {n} items")
    except SpotifyError as e:
        print(f"could not read '{p['name']}' by {p['owner'].get('id')}: {e.status} {e.args[0]}")
tracks, reason = Radio(api).batch(seed, size=20)
print("based on:", reason)
for t in tracks:
    print(" ", t["name"], "-", ", ".join(a["name"] for a in t["artists"]))
