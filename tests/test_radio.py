"""Offline tests for Blinkify Radio with a fake Spotify.

Prevents: radio batches that ignore the theme (Christmas in, random songs
out), repeat what you just heard, or turn into one artist on loop; and a
crash when Spotify refuses a signal (genres, playlists).
Run with: python tests/test_radio.py   (or pytest)
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blinkify.api import SpotifyError  # noqa: E402
from blinkify.radio import Radio, detect_themes  # noqa: E402


def T(i, name, artist, aid=None):
    return {"type": "track", "uri": f"spotify:track:{i}", "id": i, "name": name,
            "artists": [{"id": aid or artist.lower().replace(" ", ""), "name": artist}], "album": {"name": "A"}}


SEED = T("seed", "All I Want for Christmas Is You", "Mariah Carey", "mariah")
XMAS = [T(f"x{i}", f"Christmas Song {i}", f"Singer {i % 6}") for i in range(12)]
OTHER = [T(f"o{i}", f"Random Song {i}", f"Band {i}") for i in range(10)]


class FakeApi:
    def __init__(self, refuse=()):
        self.refuse = set(refuse)

    def _check(self, name):
        if name in self.refuse:
            raise SpotifyError(403, "refused")

    def artist(self, aid):
        self._check("artist")
        return {"id": aid, "genres": ["holiday", "pop"]}

    def search(self, q, types, offset=0, limit=10):
        self._check("search")
        if types == ["playlist"]:
            return {"playlists": {"items": [
                {"id": "pl1", "name": "Christmas Hits", "owner": {"id": "u1"}},
                {"id": "pl2", "name": "Xmas Party", "owner": {"id": "u2"}},
                {"id": "ed", "name": "Editorial", "owner": {"id": "spotify"}},
                None]}}
        if q.startswith("artist:"):
            return {"tracks": {"items": [T(f"m{i}", f"Mariah Song {i}", "Mariah Carey", "mariah") for i in range(5)]}}
        if "christmas" in q or "holiday" in q:
            return {"tracks": {"items": XMAS[offset % 12: offset % 12 + 4]}}
        return {"tracks": {"items": OTHER[:3]}}

    def playlist_items(self, pid, offset=0):
        self._check("playlist")
        if pid == "ed":
            raise SpotifyError(404, "editorial")
        return {"items": [{"item": SEED}] + [{"item": t} for t in XMAS[:8]] + [{"item": None}]}

    def top(self, kind, rng="medium_term", offset=0):
        return {"items": [OTHER[0], T("xt", "My Favourite Christmas Tune", "Fav Artist")]}

    def recently_played(self, limit=50):
        return {"items": [{"track": XMAS[0]}]}


def test_themes_detected():
    assert "christmas" in detect_themes("All I Want for Christmas Is You")
    assert "lofi" in detect_themes("", "Lo-Fi beats to study to")
    assert detect_themes("Bohemian Rhapsody") == []


def test_christmas_seed_gives_christmas_mix():
    tracks, reason = Radio(FakeApi()).batch(SEED, size=10)
    names = [t["name"] for t in tracks]
    assert tracks, "no tracks"
    xmas_share = sum("christmas" in n.lower() for n in names) / len(names)
    assert xmas_share >= 0.8, names
    assert "christmas" in reason


def test_skips_recent_seed_and_caps_artists():
    tracks, _ = Radio(FakeApi()).batch(SEED, size=20)
    uris = [t["uri"] for t in tracks]
    assert SEED["uri"] not in uris
    assert XMAS[0]["uri"] not in uris        # played recently
    counts = {}
    for t in tracks:
        a = t["artists"][0]["id"]
        counts[a] = counts.get(a, 0) + 1
    assert counts.get("mariah", 0) <= 1, counts
    assert max(counts.values()) <= 2, counts


def test_your_theme_favourites_join():
    tracks, _ = Radio(FakeApi()).batch(SEED, size=20)
    assert "spotify:track:xt" in [t["uri"] for t in tracks]


def test_mixes_differ_by_artist_and_stay_the_same_all_day():
    api = FakeApi()
    api.top = lambda kind, rng="medium_term", offset=0: {"items": [T(f"f{i}", f"Fav {i}", f"Star {i % 7}") for i in range(20)]}
    r = Radio(api)
    seeds = r.mix_seeds("2026-12-30")
    assert len({s["artists"][0]["id"] for s in seeds}) == len(seeds) == 5
    assert [s["uri"] for s in seeds] == [s["uri"] for s in Radio(api).mix_seeds("2026-12-30")]
    mix = r.mix(seeds[0])
    uris = [t["uri"] for t in mix]
    assert uris[0] == seeds[0]["uri"] and len(uris) == len(set(uris)) and len(uris) > 5
    assert any(u.startswith("spotify:track:f") for u in uris[1:]) and any(not u.startswith("spotify:track:f") for u in uris)
    assert r.mix(seeds[0]) is mix


def test_new_albums_only_by_your_artists():
    api = FakeApi()
    al = lambda i, aid, day: {"id": i, "type": "album", "name": i, "artists": [{"id": aid}], "release_date": day}  # noqa: E731
    api.top = lambda *a, **k: {"items": [{"id": "a", "name": "Abba"}]}
    api.followed_artists = lambda after=None: {"items": [{"id": "a", "name": "Abba"}, {"id": "b", "name": 'The "B"'}]}
    asked = []

    def search(q, types, offset=0, limit=10):
        asked.append(q)
        return {"albums": {"items": [al("1", "a", "2026-12-20"), al("cover band", "zz", "2026-12-29"), None] if "Abba" in q else [al("2", "b", "2026-12-29")]}}
    api.search = search
    assert [x["id"] for x in Radio(api).new_albums()] == ["2", "1"]
    assert asked == ['tag:new artist:"Abba"', 'tag:new artist:"The B"']


def test_survives_refused_signals():
    tracks, _ = Radio(FakeApi(refuse={"artist", "playlist"})).batch(SEED, size=10)
    assert tracks, "should still find songs from search"


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                failures += 1
                print("FAIL", name, repr(e))
    print("all passed" if not failures else f"{failures} failed")
    sys.exit(1 if failures else 0)
