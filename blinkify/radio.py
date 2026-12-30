"""Blinkify Radio: "more like this" built from what the Web API still allows.

Spotify's own engine mostly learns from which songs people put together in
playlists, plus the words around music (playlist titles like "Christmas
Hits") and audio analysis. Apps lost the recommendations and audio-analysis
endpoints in 2026, so this rebuilds the first two signals by hand:

1. Co-occurrence: search public playlists that match the song and its theme,
   read them, and score each track by how often it shows up alongside.
2. Theme words: detect a theme (christmas, lo-fi, workout...) from the song,
   album, current playlist and artist genres, and search for it directly.
3. Genre: if Spotify still returns artist genres, search those genres.
4. Your taste: your top tracks get a boost, and the ones that fit the theme
   join in.
Then recently played songs are dropped and each artist is capped, so a batch
is not one artist on repeat. Every signal is optional: if Spotify refuses a
call, that signal is skipped and the rest still work.
"""

import random
import re

from blinkify.api import SpotifyError
from blinkify.models import song_key as _song_key

# Words that name a mood, season, scene or style strongly enough to steer the mix.
THEMES = {
    "christmas": ["christmas", "xmas", "navidad", "noel", "weihnacht", "santa", "jingle", "sleigh",
                  "snow", "mistletoe", "rudolph", "holiday", "holidays", "winter wonderland"],
    "halloween": ["halloween", "spooky", "haunted", "witch"],
    "summer": ["summer", "beach", "sunshine", "tropical"],
    "winter": ["winter", "cozy", "fireplace"],
    "lofi": ["lofi", "lo-fi", "lo fi", "chillhop"],
    "chill": ["chill", "relax", "calm", "mellow"],
    "sleep": ["sleep", "lullaby", "dream"],
    "study": ["study", "focus", "concentration"],
    "workout": ["workout", "gym", "running", "cardio", "training", "pump"],
    "party": ["party", "dance", "club"],
    "love": ["love", "romantic", "valentine"],
    "sad": ["sad", "heartbreak", "crying", "melancholy"],
    "acoustic": ["acoustic", "unplugged"],
    "piano": ["piano"],
    "jazz": ["jazz", "swing", "bebop"],
    "classical": ["classical", "symphony", "concerto", "sonata", "orchestra"],
    "ambient": ["ambient", "atmospheric", "drone"],
    "rock": ["rock"],
    "metal": ["metal"],
    "hip hop": ["hip hop", "hip-hop", "rap", "trap"],
    "country": ["country"],
    "reggae": ["reggae", "dancehall"],
    "latin": ["latin", "reggaeton", "salsa", "bachata"],
    "kpop": ["k-pop", "kpop"],
    "gaming": ["game", "gaming", "soundtrack", "ost", "video game"],
}

MAX_PER_ARTIST = 2
# Only for these do song titles really carry the theme ("Last Christmas"), so a
# title search helps. For "study" or "chill" it finds songs literally named Study.
TITLE_THEMES = {"christmas", "halloween"}


def _norm(text):
    return re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())


def detect_themes(*texts):
    blob = " " + " ".join(_norm(t) for t in texts if t) + " "
    found = []
    for theme, words in THEMES.items():
        if any(f" {_norm(w).strip()} " in blob for w in words):
            found.append(theme)
    return found


MIXES = 5
MIX_ARTISTS = 20   # one search each, so not every artist somebody follows


class Radio:
    def __init__(self, api):
        self.api = api
        self._top = None
        self._mixes = {}   # song uri -> tracks, so a mix stays the same while Blinkify runs
        self.last_reason = ""

    def _safe(self, fn, *args, default=None, **kw):
        try:
            return fn(*args, **kw)
        except SpotifyError:
            return default

    def _top_tracks(self):
        if self._top is None:
            page = self._safe(self.api.top, "tracks", "medium_term", default={}) or {}
            self._top = [t for t in page.get("items", []) if t and t.get("uri")]
        return self._top

    # -- mixes of the day ------------------------------------------------
    def mix_seeds(self, day):
        """The songs today's mixes start from: favourites by different artists, others every day."""
        by_artist = {}
        for t in self._top_tracks():
            artist = ((t.get("artists") or [{}])[0]).get("id")
            if artist:
                by_artist.setdefault(artist, []).append(t)
        rng = random.Random(str(day))
        return [rng.choice(by_artist[a]) for a in rng.sample(list(by_artist), min(MIXES, len(by_artist)))]

    def mix(self, seed, size=30):
        """The song, similar music, and about one of your own favourites after every two new ones."""
        if seed["uri"] not in self._mixes:
            new, _reason = self.batch(seed, size=size * 2 // 3)
            used = {seed["uri"]} | {t["uri"] for t in new}
            near = {a.get("id") for t in [seed] + new for a in t.get("artists") or []}
            known = [t for t in self._top_tracks() if t["uri"] not in used]
            random.shuffle(known)
            # Favourites by artists already in the mix come first: they fit it best.
            known.sort(key=lambda t: not ({a.get("id") for a in t.get("artists") or []} & near))
            out = [seed]
            for i, t in enumerate(new):
                out.append(t)
                if i % 2 and known:
                    out.append(known.pop(0))
            if len(out) < 2:
                out += known[:size - 1]
            self._mixes[seed["uri"]] = out[:size]
        return self._mixes[seed["uri"]]

    # -- new releases ----------------------------------------------------
    def new_albums(self):
        """Albums of the last two weeks by the artists you play most and follow, newest first."""
        artists = {}
        top = self._safe(self.api.top, "artists", "medium_term", default={}) or {}
        followed = self._safe(self.api.followed_artists, default={}) or {}
        for a in (top.get("items") or []) + (followed.get("items") or []):
            if a and a.get("id") and a.get("name"):
                artists.setdefault(a["id"], a["name"])
        found, error, worked = {}, None, False
        for aid, name in list(artists.items())[:MIX_ARTISTS]:
            try:
                res = self.api.search('tag:new artist:"%s"' % name.replace('"', ""), ["album"], 0, 10) or {}
                worked = True
            except SpotifyError as e:
                error = e
                if e.status == 429:   # Spotify wants a pause: show what is there
                    break
                continue
            for al in (res.get("albums") or {}).get("items") or []:
                if al and aid in {a.get("id") for a in al.get("artists") or []}:   # not somebody with a similar name
                    found[al["id"]] = al
        if error and not worked:
            raise error
        return sorted(found.values(), key=lambda al: al.get("release_date") or "", reverse=True)

    def batch(self, seed, context_name="", size=20, exclude=()):
        """seed: a track object. Returns (tracks, reason)."""
        scores, tracks = {}, {}
        seed_artists = [a for a in seed.get("artists") or [] if a.get("id")]
        seed_artist_ids = {a["id"] for a in seed_artists}
        lead = seed_artists[0]["name"] if seed_artists else ""

        def add(track, points):
            if not track or track.get("type") != "track" or not track.get("uri") or track.get("is_local"):
                return
            uri = track["uri"]
            tracks.setdefault(uri, track)
            scores[uri] = scores.get(uri, 0.0) + points

        # Artist genres, when Spotify still returns them.
        genres = []
        for a in seed_artists[:2]:
            full = self._safe(self.api.artist, a["id"], default={}) or {}
            genres += [g for g in full.get("genres") or [] if g not in genres]
        themes = detect_themes(seed.get("name"), (seed.get("album") or {}).get("name"), context_name, *genres)

        # 1. Playlist co-occurrence.
        queries = [f"{seed.get('name', '')} {lead}".strip()] + themes[:2]
        if genres and not themes:
            queries.append(genres[0])
        seen_playlists = set()
        read = 0
        for q in queries:
            res = self._safe(self.api.search, q, ["playlist"], 0, 10, default={}) or {}
            for pl in (res.get("playlists") or {}).get("items") or []:
                if not pl or pl["id"] in seen_playlists or (pl.get("owner") or {}).get("id") == "spotify":
                    continue
                if read >= 8:
                    break
                seen_playlists.add(pl["id"])
                page = self._safe(self.api.playlist_items, pl["id"], 0, default=None)
                if not page:
                    continue
                read += 1
                items = [x.get("item") or x.get("track") for x in page.get("items", []) if x]
                items = [t for t in items if t and t.get("type") == "track"]
                has_seed = any(t.get("uri") == seed.get("uri") or
                               {a.get("id") for a in t.get("artists") or []} & seed_artist_ids for t in items)
                theme_pl = bool(detect_themes(pl.get("name"), pl.get("description")) and
                                set(detect_themes(pl.get("name"), pl.get("description"))) & set(themes))
                # A playlist that shares neither the artist nor the theme says little.
                weight = (1.0 if has_seed or theme_pl else 0.3) + (1.0 if has_seed else 0) + (0.8 if theme_pl else 0)
                for t in items:
                    add(t, weight)

        # 2. Theme words straight into track search.
        for theme in [t for t in themes[:2] if t in TITLE_THEMES]:
            for offset in (0, 10, 20):
                res = self._safe(self.api.search, theme, ["track"], offset, 10, default={}) or {}
                for t in (res.get("tracks") or {}).get("items") or []:
                    add(t, 1.2)

        # 3. Genre search.
        for g in genres[:2]:
            res = self._safe(self.api.search, f'genre:"{g}"', ["track"], random.choice((0, 10, 20)), 10, default={}) or {}
            for t in (res.get("tracks") or {}).get("items") or []:
                add(t, 1.0)

        # A little more from the same artist, kept small on purpose.
        if lead:
            res = self._safe(self.api.search, f'artist:"{lead}"', ["track"], 0, 10, default={}) or {}
            for t in (res.get("tracks") or {}).get("items") or []:
                add(t, 0.4)

        # 4. Your taste.
        top = self._top_tracks()
        top_uris = {t["uri"] for t in top}
        top_artists = {a.get("id") for t in top for a in t.get("artists") or []}
        for t in top:
            if themes and set(detect_themes(t.get("name"), (t.get("album") or {}).get("name"))) & set(themes):
                add(t, 1.5)
        for uri, t in tracks.items():
            if uri in top_uris:
                scores[uri] += 0.6
            elif {a.get("id") for a in t.get("artists") or []} & top_artists:
                scores[uri] += 0.3

        # Drop what you just heard, then pick with variety.
        recent = self._safe(self.api.recently_played, default={}) or {}
        skip = set(exclude) | {seed.get("uri")}
        skip |= {(x.get("track") or {}).get("uri") for x in recent.get("items", [])}
        seen_songs = {_song_key(seed)}
        seed_title = _song_key(seed).split("|")[0]   # same title by someone else: a cover or a namesake
        per_artist = {}
        ranked = sorted(scores, key=lambda u: scores[u] + random.random() * 0.5, reverse=True)
        out = []
        for uri in ranked:
            t = tracks[uri]
            if uri in skip or _song_key(t) in seen_songs or _song_key(t).split("|")[0] == seed_title:
                continue
            artist = ((t.get("artists") or [{}])[0]).get("id")
            limit = 1 if artist in seed_artist_ids else MAX_PER_ARTIST
            if per_artist.get(artist, 0) >= limit:
                continue
            per_artist[artist] = per_artist.get(artist, 0) + 1
            seen_songs.add(_song_key(t))
            out.append(t)
            if len(out) >= size:
                break
        bits = []
        if themes:
            bits.append("theme " + ", ".join(themes[:2]))
        if genres:
            bits.append("genre " + ", ".join(genres[:2]))
        if read:
            bits.append(f"{read} playlists")
        self.last_reason = "; ".join(bits) or "similar artists"
        return out, self.last_reason
