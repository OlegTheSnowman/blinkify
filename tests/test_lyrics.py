"""Offline tests for the lyrics lookup.

Prevents: lyrics of another song or artist, line times from a recording of a
different length (Enter would jump to the wrong place), and a busy server
being reported as "no lyrics". Run with: python tests/test_lyrics.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blinkify import lyrics  # noqa: E402

TRACK = {"name": "Test Song - Remastered 2011", "artists": [{"name": "Test Band"}],
         "album": {"name": "Alb"}, "duration_ms": 200000}
SYNCED = "[ar:Test Band]\n[00:10.50] first line\n[00:20.00]\n[00:30.00][01:00.00] the chorus\n[00:40.00] third line\n"


def item(**kw):
    return {"trackName": "Test Song", "artistName": "Test Band", "duration": 200, "instrumental": False,
            "plainLyrics": "first line\n\nthe chorus", "syncedLyrics": SYNCED, **kw}


def with_answers(answers):
    """Runs find() with faked servers. answers: get, search, ovh (a value or an error)."""
    def fake(url, params=None):
        key = "get" if url == lyrics.LRCLIB_GET else "search" if url == lyrics.LRCLIB_SEARCH else "ovh"
        value = answers.get(key)
        if isinstance(value, Exception):
            raise value
        return value
    old, lyrics._get = lyrics._get, fake
    try:
        return lyrics.find(TRACK)
    finally:
        lyrics._get = old


def test_synced_lines_and_repeated_chorus():
    lines, times = lyrics.parse_synced(SYNCED)
    assert lines == ["first line", "", "the chorus", "third line", "the chorus"]
    assert times == [10500, 20000, 30000, 40000, 60000]


def test_line_at():
    lines, times = lyrics.parse_synced(SYNCED)
    found = lyrics.Lyrics(lines, times)
    assert [found.line_at(ms) for ms in (0, 10500, 25000, 30000, 999999)] == [0, 0, 0, 2, 4]


def test_exact_match_wins():
    assert with_answers({"get": item(), "search": RuntimeError("not needed")}).times


def test_other_length_loses_its_times():
    found = with_answers({"search": [item(duration=240)]})
    assert found.lines[0] == "first line" and not found.times


def test_search_prefers_timed_then_closest():
    items = [item(syncedLyrics=None, plainLyrics="plain words here"), item(duration=202), item(duration=200)]
    assert with_answers({"search": items}).times


def test_other_songs_are_refused():
    assert with_answers({"search": [item(artistName="Someone"), item(trackName="Test Song Two")]}) is None


def test_ukrainian_titles_match():
    assert lyrics._same_song({"trackName": "\u0407\u0436\u0430\u0447\u043e\u043a", "artistName": "\u0413\u0443\u0440\u0442"},
                             "\u0457\u0436\u0430\u0447\u043e\u043a (Live 2020)", ["\u0433\u0443\u0440\u0442"])


def test_fallback_and_instrumental():
    assert with_answers({"ovh": {"lyrics": "words from ovh"}}).source == "lyrics.ovh"
    assert with_answers({"get": item(instrumental=True)}).instrumental


def test_busy_server_is_not_no_lyrics():
    try:
        with_answers({"search": lyrics.LyricsError("busy")})
        raise AssertionError("expected an error")
    except lyrics.LyricsError:
        pass
    assert with_answers({}) is None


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
