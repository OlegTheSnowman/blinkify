"""Rows shown in lists, and the views (pages) the lists navigate through."""

from dataclasses import dataclass, field
from typing import Any, Callable, Optional


def fmt_ms(ms):
    if ms is None:
        return ""
    s = int(ms) // 1000
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def names(people):
    return ", ".join(p.get("name", "") for p in (people or []) if p)


def progress(o):
    """How much of an episode or chapter the user has heard, in words; "" for nothing yet."""
    point = o.get("resume_point") or {}
    if point.get("fully_played"):
        return "finished"
    return f"heard {fmt_ms(resume_ms(o))}" if resume_ms(o) else ""


def resume_ms(o):
    """Where to go on in an episode or chapter that was started; 0 for the beginning."""
    point = (o or {}).get("resume_point") or {}
    return 0 if point.get("fully_played") else int(point.get("resume_position_ms") or 0)


def plain(text):
    """Descriptions carry HTML entities and now and then a tag."""
    import html
    import re
    return html.unescape(re.sub(r"<[^<>]+>", " ", text or "")).replace("\r", "").strip()


def details(o):
    """Everything Spotify says about one item, as lines to read."""
    t = o.get("type", "")
    date = o.get("release_date") or (o.get("album") or {}).get("release_date")
    count = item_count(o) if t == "playlist" else None
    rows = [
        ("", o.get("name")),
        ("By", names(o.get("artists")) or names(o.get("authors")) or (o.get("owner") or {}).get("display_name")),
        ("Read by", names(o.get("narrators"))),
        ("Podcast", (o.get("show") or {}).get("name")),
        ("Album", (o.get("album") or {}).get("name")),
        ("Released", date),
        ("Length", fmt_ms(o.get("duration_ms"))),
        ("You", progress(o)),
        ("Tracks", o.get("total_tracks")),
        ("Episodes", o.get("total_episodes")),
        ("Chapters", o.get("total_chapters")),
        ("Items", count),
        ("Genres", ", ".join(o.get("genres") or [])),
        ("Languages", ", ".join(o.get("languages") or [])),
        ("Label", o.get("label")),
        ("", "Explicit" if o.get("explicit") else ""),
    ]
    text = "\n".join(f"{k}: {v}" if k else str(v) for k, v in rows if v)
    about = plain(o.get("description"))
    return f"{text}\n\n{about}" if about else text


def unwrap(obj):
    """Saved-item and playlist-item wrappers keep the real object under a key."""
    if not isinstance(obj, dict):
        return None
    if "uri" in obj and obj.get("type"):
        return obj
    for key in ("item", "track", "album", "show", "episode", "audiobook"):
        inner = obj.get(key)
        if isinstance(inner, dict) and inner.get("uri"):
            return inner
    return None


LINK_TYPES = ("track", "album", "artist", "playlist", "show", "episode", "audiobook", "chapter")


def parse_link(text):
    """Spotify web link or URI -> (type, id), else None.
    Handles open.spotify.com/track/ID?si=..., /intl-de/album/ID and spotify:track:ID."""
    import re
    t = text.strip()
    m = re.match(r"^spotify:(%s):([A-Za-z0-9]{22})$" % "|".join(LINK_TYPES), t)
    if not m:
        m = re.match(r"^(?:https?://)?open\.spotify\.com/(?:intl-[a-z-]+/)?(?:embed/)?(%s)/([A-Za-z0-9]{22})(?:[/?#].*)?$"
                     % "|".join(LINK_TYPES), t)
    return (m.group(1), m.group(2)) if m else None


def item_count(playlist):
    for key in ("items", "tracks"):
        v = playlist.get(key)
        if isinstance(v, dict) and "total" in v:
            return v["total"]
    return None


@dataclass
class Entry:
    kind: str                      # track, episode, album, artist, playlist, show, audiobook, chapter,
                                   # section, device, more, info
    name: str
    cols: list = field(default_factory=list)   # extra columns: by, details, length
    uri: str = ""
    id: str = ""
    obj: Any = None
    open: Optional[Callable] = None   # for sections: returns a View

    @property
    def playable_item(self):
        return self.kind in ("track", "episode", "chapter")

    @property
    def playable_context(self):
        return self.kind in ("album", "artist", "playlist", "show", "audiobook")

    @property
    def saveable(self):
        return bool(self.uri) and self.kind in ("track", "episode", "album", "artist", "playlist", "show", "audiobook")

    def spoken(self):
        return ", ".join([self.name] + [c for c in self.cols if c])


def entry_from(obj, album=None):
    """Builds a row from any Spotify object. Returns None for unavailable items."""
    o = unwrap(obj)
    if o is None:
        return None
    t = o.get("type")
    uri, oid, name = o.get("uri", ""), o.get("id", ""), o.get("name") or "(no name)"
    if t == "track":
        alb = (o.get("album") or album or {}).get("name", "")
        e = Entry("track", name, [names(o.get("artists")), alb, fmt_ms(o.get("duration_ms"))], uri, oid, o)
        if o.get("is_local"):
            e.cols[1] = "local file"
        return e
    if t == "episode":
        show = (o.get("show") or {}).get("name", "")
        return Entry("episode", name, [show, ", ".join(x for x in (o.get("release_date"), progress(o)) if x), fmt_ms(o.get("duration_ms"))],
                     uri, oid, o)
    if t == "chapter":
        return Entry("chapter", name, ["", ", ".join(x for x in (f"chapter {o['chapter_number'] + 1}" if "chapter_number" in o else "", progress(o)) if x),
                                       fmt_ms(o.get("duration_ms"))], uri, oid, o)
    if t == "album":
        year = (o.get("release_date") or "")[:4]
        kind = (o.get("album_group") or o.get("album_type") or "album").replace("_", " ")
        details = ", ".join(x for x in [kind, year, f"{o.get('total_tracks')} tracks" if o.get("total_tracks") else ""] if x)
        return Entry("album", name, [names(o.get("artists")), details, ""], uri, oid, o)
    if t == "artist":
        genres = ", ".join((o.get("genres") or [])[:3])
        return Entry("artist", name, ["artist", genres, ""], uri, oid, o)
    if t == "playlist":
        owner = (o.get("owner") or {}).get("display_name") or (o.get("owner") or {}).get("id", "")
        n = item_count(o)
        return Entry("playlist", name, [f"by {owner}" if owner else "", "playlist" + (f", {n} items" if n is not None else ""), ""],
                     uri, oid, o)
    if t == "show":
        n = o.get("total_episodes")
        return Entry("show", name, [o.get("publisher", ""), "podcast" + (f", {n} episodes" if n else ""), ""], uri, oid, o)
    if t == "audiobook":
        return Entry("audiobook", name, [names(o.get("authors")), "audiobook, read by " + names(o.get("narrators"))
                                         if o.get("narrators") else "audiobook", ""], uri, oid, o)
    return None


def section(name, opener, details=""):
    return Entry("section", name, ["", details, ""], open=opener)


@dataclass
class View:
    """One page of a list. fetch(cursor) returns (entries, next_cursor, total).

    cursor is an offset for most endpoints and an artist id for followed artists.
    context_uri: playing a row plays this context starting at that row.
    play_uris: True when rows should be played as a plain list of URIs.
    """
    title: str
    fetch: Callable
    context_uri: str = ""
    playlist: Optional[dict] = None    # the playlist object when this view is one
    editable: bool = False             # rows can be removed and moved
    entries: list = field(default_factory=list)
    next_cursor: Any = 0
    total: Optional[int] = None
    selection: int = 0
    loaded: bool = False
    loading: bool = False


def paged(fetch_page, album=None, placeholders=False):
    """Turns an API paging call into a View.fetch function.

    placeholders: keep a row for unavailable items, so row numbers match
    playlist positions (needed to move songs). Elsewhere they are dropped."""
    def fetch(offset):
        page = fetch_page(offset or 0) or {}
        items = [entry_from(x, album) or (Entry("info", "Unavailable item") if placeholders else None)
                 for x in page.get("items", [])]
        items = [e for e in items if e]
        got = len(page.get("items", []))
        nxt = (offset or 0) + got if page.get("next") and got else None
        return items, nxt, page.get("total")
    return fetch


def song_key(track):
    """Same song in different versions (remaster, live, radio edit) gives one key."""
    import re
    name = re.sub(r"\s*[-(\[].*$", "", (track.get("name") or "").lower()).strip()
    first = ((track.get("artists") or [{}])[0].get("name") or "").lower()
    return f"{name}|{first}"


def unique_songs(fetch):
    """Wraps a View.fetch so each song appears once across all its pages."""
    seen = set()

    def f(cursor):
        if not cursor:
            seen.clear()
        items, nxt, _total = fetch(cursor)
        out = []
        for e in items:
            key = song_key(e.obj) if e.kind == "track" and e.obj else e.uri
            if key not in seen:
                seen.add(key)
                out.append(e)
        return out, nxt, None
    return f


def static(entries):
    def fetch(_cursor):
        return list(entries), None, len(entries)
    return fetch
