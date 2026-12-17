"""Read-only check against the real Spotify API, using your saved sign-in.

Prevents: a Spotify-side endpoint change silently breaking a tab. It only
reads (GET); it never plays, saves or edits anything. Sign in with the app
first. It cannot test the built-in player; that needs the app running.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blinkify.api import Spotify, SpotifyError  # noqa: E402
from blinkify.auth import Auth  # noqa: E402
from blinkify.config import Config  # noqa: E402


def main():
    cfg = Config()
    auth = Auth(cfg)
    if not auth.signed_in:
        print("Not signed in. Start Blinkify and sign in first.")
        return 2
    api = Spotify(auth)
    checks = [
        ("profile", api.me),
        ("playback", api.playback),
        ("devices", api.devices),
        ("queue", api.queue),
        ("recently played", api.recently_played),
        ("search", lambda: api.search("radiohead", ["track", "artist", "album", "playlist", "show", "episode", "audiobook"])),
        ("liked songs", lambda: api.saved("tracks")),
        ("saved albums", lambda: api.saved("albums")),
        ("saved shows", lambda: api.saved("shows")),
        ("saved episodes", lambda: api.saved("episodes")),
        ("saved audiobooks", lambda: api.saved("audiobooks")),
        ("followed artists", api.followed_artists),
        ("top tracks", lambda: api.top("tracks")),
        ("top artists", lambda: api.top("artists")),
        ("my playlists", api.my_playlists),
    ]
    failed = 0
    found = {}
    for name, fn in checks:
        try:
            found[name] = fn()
            print(f"ok    {name}")
        except SpotifyError as e:
            failed += 1
            print(f"FAIL  {name}: {e.status} {e.args[0]} {e.reason}")
    s = found.get("search") or {}
    first = lambda key: ((s.get(key) or {}).get("items") or [None])[0]  # noqa: E731
    more = []
    if first("albums"):
        more.append(("album tracks", lambda: api.album_tracks(first("albums")["id"])))
    if first("artists"):
        a = first("artists")["id"]
        more.append(("artist albums", lambda: api.artist_albums(a, "album")))
    if first("shows"):
        more.append(("show episodes", lambda: api.show_episodes(first("shows")["id"])))
    pls = (found.get("my playlists") or {}).get("items") or []
    if pls:
        more.append(("playlist items", lambda: api.playlist_items(pls[0]["id"])))
    if first("tracks"):
        more.append(("library contains", lambda: api.library_contains([first("tracks")["uri"]])))
    for name, fn in more:
        try:
            fn()
            print(f"ok    {name}")
        except SpotifyError as e:
            failed += 1
            print(f"FAIL  {name}: {e.status} {e.args[0]} {e.reason}")
    print("all passed" if not failed else f"{failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
