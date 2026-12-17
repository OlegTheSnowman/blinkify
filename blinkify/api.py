"""A thin Spotify Web API client: one request function plus named helpers.

Written against the Personal tier (former Development Mode) as of Dec 2026:
library changes go through /me/library, playlist tracks live under /items,
search returns at most 10 results per type.
"""

import base64
import time

import requests

API = "https://api.spotify.com/v1"


class SpotifyError(Exception):
    def __init__(self, status, message, reason=""):
        super().__init__(message)
        self.status = status
        self.reason = reason or ""

    def __str__(self):
        return friendly_error(self)


def friendly_error(e):
    msg = e.args[0] if e.args else ""
    reason = e.reason
    if e.status == 404 and ("NO_ACTIVE_DEVICE" in reason or "device" in msg.lower()):
        return "No active device. Pick one in the Devices tab (Ctrl+5) or start the local player."
    if e.status == 403 and "PREMIUM" in reason.upper():
        return "Spotify says this needs a Premium account."
    if e.status == 403 and msg:
        return f"Spotify refused: {msg}"
    if e.status == 429:
        return "Spotify asked to slow down. Try again in a few seconds."
    return f"Spotify error {e.status}: {msg or 'no details'}"


def chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


class Spotify:
    def __init__(self, auth):
        self.auth = auth
        self.session = requests.Session()
        self._limit_cap = {}
        self.blocked_until = 0.0   # set when Spotify asks us to wait (HTTP 429)

    # -- core -------------------------------------------------------------
    def request(self, method, path, params=None, json=None, data=None, headers=None):
        url = path if path.startswith("http") else API + path
        if time.time() < self.blocked_until:
            raise SpotifyError(429, "rate limited", "")
        last = None
        for attempt in range(4):
            h = {"Authorization": "Bearer " + self.auth.access_token(force_refresh=last == 401)}
            if headers:
                h.update(headers)
            r = self.session.request(method, url, params=params, json=json, data=data, headers=h, timeout=20)
            last = r.status_code
            if r.status_code == 401 and attempt == 0:
                continue
            if r.status_code == 429:
                try:
                    wait = int(r.headers.get("Retry-After", "2") or 2)
                except ValueError:
                    wait = 2
                if wait > 15 or attempt == 3:
                    self.blocked_until = time.time() + wait
                    break
                time.sleep(wait)
                continue
            if r.status_code in (502, 503) and attempt < 2:
                time.sleep(1)
                continue
            break
        if r.status_code >= 400:
            message, reason = r.reason or "", ""
            try:
                err = r.json().get("error")
                if isinstance(err, dict):
                    message = err.get("message", message)
                    reason = err.get("reason", "")
                elif isinstance(err, str):
                    message = r.json().get("error_description", err)
            except ValueError:
                pass
            raise SpotifyError(r.status_code, message, reason)
        if r.status_code == 204 or not r.content:
            return None
        try:
            return r.json()
        except ValueError:
            return None

    def get(self, path, **params):
        return self.request("GET", path, params={k: v for k, v in params.items() if v is not None})

    def page(self, path, offset=0, limit=50, **params):
        """GET a paging object. If Spotify rejects the page size, retry with 10."""
        limit = min(limit, self._limit_cap.get(path.split("?")[0], limit))
        try:
            return self.get(path, offset=offset, limit=limit, **params)
        except SpotifyError as e:
            if e.status == 400 and limit > 10 and "limit" in str(e.args[0]).lower():
                self._limit_cap[path] = 10
                return self.get(path, offset=offset, limit=10, **params)
            raise

    # -- profile ----------------------------------------------------------
    def me(self):
        return self.get("/me")

    # -- player -----------------------------------------------------------
    def playback(self):
        return self.get("/me/player", additional_types="track,episode")

    def devices(self):
        return (self.get("/me/player/devices") or {}).get("devices", [])

    def transfer(self, device_id, play=True):
        self.request("PUT", "/me/player", json={"device_ids": [device_id], "play": play})

    def play(self, device_id=None, context_uri=None, uris=None, offset=None, position_ms=None):
        body = {}
        if context_uri:
            body["context_uri"] = context_uri
        if uris:
            body["uris"] = list(uris)
        if offset is not None:
            body["offset"] = {"uri": offset} if isinstance(offset, str) else {"position": offset}
        if position_ms is not None:
            body["position_ms"] = int(position_ms)
        params = {"device_id": device_id} if device_id else None
        self.request("PUT", "/me/player/play", params=params, json=body or None)

    def pause(self):
        self.request("PUT", "/me/player/pause")

    def next(self):
        self.request("POST", "/me/player/next")

    def previous(self):
        self.request("POST", "/me/player/previous")

    def seek(self, position_ms):
        self.request("PUT", "/me/player/seek", params={"position_ms": max(0, int(position_ms))})

    def volume(self, percent):
        self.request("PUT", "/me/player/volume", params={"volume_percent": max(0, min(100, int(percent)))})

    def shuffle(self, state):
        self.request("PUT", "/me/player/shuffle", params={"state": "true" if state else "false"})

    def repeat(self, state):
        self.request("PUT", "/me/player/repeat", params={"state": state})

    def queue(self):
        return self.get("/me/player/queue") or {}

    def add_to_queue(self, uri):
        self.request("POST", "/me/player/queue", params={"uri": uri})

    def recently_played(self, limit=50):
        return self.get("/me/player/recently-played", limit=limit) or {}

    # -- search -----------------------------------------------------------
    def search(self, q, types, offset=0, limit=10):
        return self.get("/search", q=q, type=",".join(types), offset=offset, limit=limit) or {}

    # -- library ----------------------------------------------------------
    def saved(self, kind, offset=0):
        """kind: tracks, albums, shows, episodes, audiobooks."""
        return self.page(f"/me/{kind}", offset=offset, limit=50)

    def followed_artists(self, after=None):
        return (self.get("/me/following", type="artist", limit=50, after=after) or {}).get("artists", {})

    def library_save(self, uris):
        for part in chunks(list(uris), 40):
            self.request("PUT", "/me/library", params={"uris": ",".join(part)})

    def library_remove(self, uris):
        for part in chunks(list(uris), 40):
            self.request("DELETE", "/me/library", params={"uris": ",".join(part)})

    def library_contains(self, uris):
        out = []
        for part in chunks(list(uris), 40):
            out.extend(self.get("/me/library/contains", uris=",".join(part)) or [False] * len(part))
        return out

    def top(self, kind, time_range="medium_term", offset=0):
        return self.page(f"/me/top/{kind}", offset=offset, limit=50, time_range=time_range)

    # -- playlists --------------------------------------------------------
    def my_playlists(self, offset=0):
        return self.page("/me/playlists", offset=offset, limit=50)

    def playlist(self, playlist_id):
        return self.get(f"/playlists/{playlist_id}")

    def playlist_items(self, playlist_id, offset=0):
        return self.page(f"/playlists/{playlist_id}/items", offset=offset, limit=100,
                         additional_types="track,episode")

    def create_playlist(self, name, description="", public=False, collaborative=False):
        body = {"name": name, "public": bool(public), "collaborative": bool(collaborative)}
        if description:
            body["description"] = description
        return self.request("POST", "/me/playlists", json=body)

    def change_playlist(self, playlist_id, **fields):
        self.request("PUT", f"/playlists/{playlist_id}", json=fields)

    def add_to_playlist(self, playlist_id, uris, position=None):
        snapshot = None
        for i, part in enumerate(chunks(list(uris), 100)):
            body = {"uris": part}
            if position is not None:
                body["position"] = position + i * 100
            snapshot = self.request("POST", f"/playlists/{playlist_id}/items", json=body)
        return snapshot

    def remove_from_playlist(self, playlist_id, uris, snapshot_id=None):
        res = None
        for part in chunks(list(uris), 100):
            body = {"items": [{"uri": u} for u in part]}
            if snapshot_id:
                body["snapshot_id"] = snapshot_id
            res = self.request("DELETE", f"/playlists/{playlist_id}/items", json=body)
        return res

    def reorder_playlist(self, playlist_id, range_start, insert_before, range_length=1, snapshot_id=None):
        body = {"range_start": range_start, "insert_before": insert_before, "range_length": range_length}
        if snapshot_id:
            body["snapshot_id"] = snapshot_id
        return self.request("PUT", f"/playlists/{playlist_id}/items", json=body)

    def upload_playlist_cover(self, playlist_id, jpeg_bytes):
        self.request("PUT", f"/playlists/{playlist_id}/images", data=base64.b64encode(jpeg_bytes),
                     headers={"Content-Type": "image/jpeg"})

    # -- catalog ----------------------------------------------------------
    def album(self, album_id):
        return self.get(f"/albums/{album_id}")

    def album_tracks(self, album_id, offset=0):
        return self.page(f"/albums/{album_id}/tracks", offset=offset, limit=50)

    def artist(self, artist_id):
        return self.get(f"/artists/{artist_id}")

    def artist_albums(self, artist_id, groups, offset=0):
        return self.page(f"/artists/{artist_id}/albums", offset=offset, limit=50, include_groups=groups)

    def show_episodes(self, show_id, offset=0):
        return self.page(f"/shows/{show_id}/episodes", offset=offset, limit=50)

    def audiobook_chapters(self, audiobook_id, offset=0):
        return self.page(f"/audiobooks/{audiobook_id}/chapters", offset=offset, limit=50)

    def track(self, track_id):
        return self.get(f"/tracks/{track_id}")

    def item(self, kind, item_id):
        """Any catalog object by type and id, e.g. item("album", "4aawy...")."""
        return self.get(f"/{kind}s/{item_id}")

    def resolve_short_link(self, url):
        """spotify.link short links redirect to open.spotify.com; follow them."""
        r = requests.get(url if url.startswith("http") else "https://" + url, timeout=15,
                         headers={"User-Agent": "Mozilla/5.0"}, allow_redirects=True)
        return r.url
