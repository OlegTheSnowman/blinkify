"""Finds the lyrics of a song: LRCLIB first, lyrics.ovh as a fallback.

Taken over from Lyrico. Spotify's API gives apps no lyrics, but it tells us
the exact song, album and length, so one song can be matched instead of
showing a list of search results. Neither service needs an account. Lyrics
are only kept in memory while Blinkify runs, never saved.
"""

import bisect
import re
import time
import unicodedata
import urllib.parse
from dataclasses import dataclass, field

import requests

from blinkify import __version__

LRCLIB_GET = "https://lrclib.net/api/get"
LRCLIB_SEARCH = "https://lrclib.net/api/search"
LYRICS_OVH = "https://api.lyrics.ovh/v1/{}/{}"
TIMEOUT = 8
# LRCLIB often answers 503 to a song it has not cached yet, then works a moment later.
RETRY_DELAYS = (0.5, 1.0, 2.0)
# Line times belong to one recording. Further apart than this, it is another one.
SAME_LENGTH_SECONDS = 3
MIN_CHARS = 10   # LRCLIB has a few entries that hold only a dot

_STAMP = re.compile(r"\[(\d{1,3}):(\d{2}(?:[.:]\d{1,3})?)\]")
_VERSION = re.compile(r"\s+[-\u2013\u2014]\s.*$|\s*[(\[](?:feat|ft|with|from|remaster|live|\d{4})\b[^)\]]*[)\]]", re.I)


class LyricsError(Exception):
    """The lyrics servers could not be asked, as opposed to having nothing."""


@dataclass
class Lyrics:
    lines: list = field(default_factory=list)
    times: list = field(default_factory=list)   # milliseconds per line; empty when not timed
    source: str = ""
    instrumental: bool = False

    def line_at(self, ms):
        """Number of the line being sung at ms (0 before the first one)."""
        i = max(0, bisect.bisect_right(self.times, ms) - 1)
        while i > 0 and not self.lines[i]:
            i -= 1
        return i


def parse_synced(text):
    """LRC text -> (lines, times). A line may carry several times (a chorus)."""
    rows = []
    for raw in (text or "").splitlines():
        stamps = _STAMP.findall(raw)
        if stamps:
            words = _STAMP.sub("", raw).strip()
            rows += [(int((int(m) * 60 + float(s.replace(":", "."))) * 1000), words) for m, s in stamps]
    rows.sort(key=lambda r: r[0])
    while rows and not rows[-1][1]:
        rows.pop()
    return [r[1] for r in rows], [r[0] for r in rows]


def plain_title(title):
    """'Song - Remastered 2011' and 'Song (feat. X)' -> 'Song'."""
    return _VERSION.sub("", title).strip() or title


def _fold(text):
    text = unicodedata.normalize("NFKD", text or "").casefold()
    return "".join(c for c in text if c.isalnum())


def _same_song(item, title, artists):
    theirs, ours = _fold(plain_title(item.get("trackName") or "")), _fold(plain_title(title))
    who = _fold(item.get("artistName"))
    return bool(theirs) and theirs == ours and any(a and who and (a in who or who in a) for a in map(_fold, artists))


def _from_lrclib(item, seconds):
    if item.get("instrumental"):
        return Lyrics(source="LRCLIB", instrumental=True)
    lines, times = parse_synced(item.get("syncedLyrics"))
    same_length = seconds and abs((item.get("duration") or 0) - seconds) <= SAME_LENGTH_SECONDS
    if len("".join(lines)) >= MIN_CHARS and same_length:
        return Lyrics(lines, times, "LRCLIB")
    plain = (item.get("plainLyrics") or "").strip()
    text = [x.strip() for x in plain.splitlines()] if len(plain) >= MIN_CHARS else lines
    return Lyrics(text, [], "LRCLIB") if len("".join(text)) >= MIN_CHARS else None


def pick(items, title, artists, seconds):
    """Best LRCLIB search result: the right song, timed if possible, closest in length."""
    best, best_rank = None, None
    for item in items or []:
        if not _same_song(item, title, artists):
            continue
        found = _from_lrclib(item, seconds)
        if found is None:
            continue
        rank = (found.instrumental, not found.times, abs((item.get("duration") or 0) - seconds))
        if best_rank is None or rank < best_rank:
            best, best_rank = found, rank
    return best


def _get(url, params=None):
    for delay in RETRY_DELAYS + (None,):
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT, headers={"User-Agent": f"Blinkify/{__version__}"})
            if r.status_code == 404:
                return None
            if r.status_code == 200:
                return r.json()
            problem = f"The lyrics server is busy (error {r.status_code}). Press F5 to try again."
        except ValueError:
            problem = "The lyrics server sent a bad answer. Press F5 to try again."
        except requests.RequestException as e:
            raise LyricsError("Could not reach the lyrics server.") from e
        if delay is None:
            raise LyricsError(problem)
        time.sleep(delay)


def find(track):
    """Lyrics for a Spotify track object, or None when nobody has them.
    Raises LyricsError when nothing was found and a server failed."""
    title = track.get("name") or ""
    artists = [a.get("name") or "" for a in track.get("artists") or [] if a]
    if not title or not artists:
        return None
    seconds = int(track.get("duration_ms") or 0) / 1000
    short = plain_title(title)
    error = found = None
    try:
        exact = _get(LRCLIB_GET, {"track_name": title, "artist_name": artists[0], "duration": round(seconds),
                                  "album_name": (track.get("album") or {}).get("name", "")})
        found = _from_lrclib(exact, seconds) if exact else None
        if found and (found.times or found.instrumental):
            return found
    except LyricsError as e:
        error = e
    try:
        other = pick(_get(LRCLIB_SEARCH, {"track_name": short, "artist_name": artists[0]}), title, artists, seconds)
        if other and (other.times or not found):
            found = other
    except LyricsError as e:
        error = e
    if found:
        return found
    try:
        data = _get(LYRICS_OVH.format(urllib.parse.quote(artists[0], safe=""), urllib.parse.quote(short, safe="")))
        text = ((data or {}).get("lyrics") or "").strip()
        if len(text) >= MIN_CHARS:
            return Lyrics([x.strip() for x in text.splitlines()], [], "lyrics.ovh")
    except LyricsError as e:
        error = error or e
    if error:
        raise error
    return None
