"""Offline UI smoke test: builds the real window with a fake Spotify API.

Catches crashes in the window, menus, views and commands without a network,
a browser or a Spotify account. It cannot check real Spotify responses; run
tests/live_check.py for that once you are signed in.
"""

import ctypes
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wx  # noqa: E402

from blinkify import app as appmod  # noqa: E402
from blinkify.config import Config  # noqa: E402
from blinkify.lyrics import Lyrics  # noqa: E402
from blinkify.models import View, static  # noqa: E402

T = lambda n, a="Art": {"type": "track", "uri": f"spotify:track:{n}", "id": n, "name": f"Song {n}",  # noqa: E731
                         "artists": [{"name": a, "id": "a1", "uri": "spotify:artist:a1"}],
                         "album": {"name": "Alb", "id": "al1", "uri": "spotify:album:al1", "type": "album"},
                         "duration_ms": 200000}


def page(items, total=None, nxt=None):
    return {"items": items, "total": total if total is not None else len(items), "next": nxt}


class FakeApi:
    calls = []
    blocked_until = 0.0

    def __getattr__(self, name):
        def f(*a, **k):
            self.calls.append((name, a))
            return None
        return f

    def playback(self):
        return {"is_playing": True, "progress_ms": 61000, "item": T("1"), "shuffle_state": False,
                "repeat_state": "off", "device": {"id": "d1", "name": "Desk", "volume_percent": 40},
                "context": {"type": "playlist"}}

    def library_contains(self, uris):
        return [True for _ in uris]

    def my_playlists(self, offset=0):
        return page([{"type": "playlist", "id": "p1", "uri": "spotify:playlist:p1", "name": "Mine",
                      "owner": {"id": "u", "display_name": "Me"}, "items": {"total": 3}}])

    def playlist_items(self, pid, offset=0):
        return page([{"item": T("1")}, {"item": None}, {"item": T("2")}], total=150, nxt="x")

    def saved(self, kind, offset=0):
        return page([{"added_at": "x", "track": T(str(offset + i))} for i in range(50)], total=120, nxt="x")

    def artist(self, aid):
        return {"id": aid, "genres": ["pop"]}

    def top(self, kind, rng="medium_term", offset=0):
        return {"items": [T("t1", "Other"), T("t2", "Else")]}

    def recently_played(self, limit=50):
        return {"items": []}

    def item(self, kind, item_id):
        return dict(T(item_id), type=kind) if kind == "track" else None

    def volume(self, percent):
        self.calls.append(("volume", percent))
        return None

    def search(self, q, types, offset=0, limit=10):
        return {t + "s": page([T("s1")] if t == "track" else [], total=40 if t == "track" else 0) for t in types}

    def queue(self):
        return {"currently_playing": T("1"), "queue": [T("2"), T("3")]}

    def devices(self):
        return [{"id": "d1", "name": "Desk", "type": "Computer", "is_active": True, "volume_percent": 40}]

    def followed_artists(self, after=None):
        return {"items": [{"type": "artist", "id": "a1", "uri": "spotify:artist:a1", "name": "Art"}],
                "next": None, "cursors": {"after": None}, "total": 1}


def cover_test():
    img = wx.Image(1200, 900)
    path = os.path.join(tempfile.mkdtemp(), "c.png")
    img.SaveFile(path, wx.BITMAP_TYPE_PNG)
    data = appmod.jpeg_for_cover(path)
    return len(data) if data else None


def main():
    errors = []
    sys.excepthook = lambda *a: errors.append(a)
    app = wx.App(False)
    cfg = Config(os.path.join(tempfile.mkdtemp(), "c.json"))
    # The real hidden player starts too, so the test proves the app still exits
    # with it running. Its token request fails on purpose (no real sign-in).
    cfg.update(client_id="x" * 32, start_local_player=True, media_keys=False, speech=False)
    appmod.MainFrame.startup = lambda self: None
    f = appmod.MainFrame(cfg)
    f.api = FakeApi()

    def no_token(force_refresh=False):
        raise RuntimeError("offline test: no token")
    f.auth.access_token = no_token
    f.Show()
    log = []

    def rows(lst):
        return [lst.list.GetItemText(i) for i in range(lst.list.GetItemCount())]

    def check(what, good, seen):
        log.append((what, seen))
        if not good:
            errors.append(f"{what}: {seen!r}")

    steps = []

    def step(fn):
        steps.append(fn)

    step(lambda: f._got_me({"id": "u", "display_name": "Test"}))
    step(lambda: log.append(("library root", rows(f.library))))
    step(lambda: f.activate(f.library, f.library.view, 0, f.library.view.entries[0]))  # Playlists
    step(lambda: log.append(("playlists", rows(f.library))))
    step(lambda: f.activate(f.library, f.library.view, 0, f.library.view.entries[0]))  # open playlist
    step(lambda: log.append(("playlist", rows(f.library), f.library.view.editable)))
    step(lambda: (f.library.list.Select(2), f.library.list.Focus(2), f.cmd_move(f.library, -1)))
    step(lambda: log.append(("after move", rows(f.library))))
    step(lambda: f.cmd_remove_from_playlist(f.library))
    step(lambda: log.append(("after remove", rows(f.library))))
    step(lambda: f.cmd_undo_remove())
    step(lambda: log.append(("after undo", rows(f.library))))
    step(lambda: f.library.back())
    step(lambda: f.library.back())
    step(lambda: f.activate(f.library, f.library.view, 1, f.library.view.entries[1]))  # liked songs
    step(lambda: log.append(("liked", len(rows(f.library)), rows(f.library)[-1])))
    step(lambda: f.library.load_more())
    step(lambda: log.append(("liked more", len(rows(f.library)), rows(f.library)[-1])))
    step(lambda: f.play_from(f.library.view, 3))
    step(lambda: (f.query.SetValue("hello"), f.do_search()))
    step(lambda: log.append(("search", rows(f.search_list))))
    step(lambda: f.goto_tab(3))
    step(lambda: log.append(("queue", rows(f.queue_list))))
    step(lambda: f.goto_tab(4))
    step(lambda: log.append(("devices", rows(f.devices_list))))
    step(lambda: f.poll())
    step(lambda: log.append(("now", f.now.info.GetValue(), f.now.like_btn.GetLabel())))
    step(lambda: (f.cmd_seek_relative(1), f.cmd_volume_step(1), f.cmd_toggle_shuffle(), f.cmd_cycle_repeat(),
                  f.cmd_next(), f.cmd_play_pause()))
    step(lambda: f.cmd_go_artist(f.now.current_entry()))
    step(lambda: log.append(("artist", rows(f.library))))
    step(lambda: f.cmd_go_album(f.now.current_entry()))
    step(lambda: log.append(("album", f.library.view.title)))
    # Volume: three quick presses while Spotify keeps reporting the old 40.
    step(lambda: (FakeApi.calls.clear(), f.cmd_volume_step(1), f.cmd_volume_step(1), f.cmd_volume_step(1)))
    step(lambda: f.poll())
    step(lambda: f.poll())
    step(lambda: log.append(("volume after stale polls", f.now.state["device"]["volume_percent"], f.now.volume.GetValue(),
                             [c[1] for c in FakeApi.calls if c[0] == "volume"])))
    # Built-in player active: commands go to the page at once, not to the API.
    js = []
    step(lambda: (setattr(f, "local_active", lambda: True), setattr(f.player, "run_js", js.append),
                  FakeApi.calls.clear(), f.cmd_play_pause(), f.cmd_next(), f.cmd_seek_relative(1), f.cmd_volume_step(-1)))
    step(lambda: log.append(("local js", js[:], [c[0] for c in FakeApi.calls])))
    # Spotify reports a faded 40 while the built-in player is at 55: nothing may follow it.
    step(lambda: (js.clear(), f.poll()))
    step(lambda: f.poll())
    step(lambda: log.append(("local after faded reports", f.now.state["device"]["volume_percent"], js[:], f.GetTitle())))
    # The volume of the built-in player is there again after a restart.
    step(lambda: (js.clear(), f.cmd_volume(30)))
    for _ in range(3):
        step(lambda: None)
    step(lambda: check("volume saved", Config(cfg.path)["player_volume"] == 30, Config(cfg.path)["player_volume"]))
    step(lambda: (js.clear(), f.on_player_event({"type": "ready"})))
    step(lambda: check("starts at the saved volume", "setBase(0.30)" in js and f._page_vol == 30, js[:]))
    step(lambda: f.cmd_volume(55))
    # Live filters: change type and year without pressing Enter.
    step(lambda: (f.goto_tab(1), f.query.SetValue("christmas hits"), f.do_search(), f.search_type.SetSelection(1),
                  wx.PostEvent(f.search_type, wx.CommandEvent(wx.wxEVT_CHOICE, f.search_type.GetId()))))
    step(lambda: None)
    step(lambda: log.append(("after type change", f.search_list.view.title)))
    step(lambda: (f.query.SetValue("https://open.spotify.com/track/7iIKVmnzpCtywp7DH8ckxD?si=x"), f.do_search()))
    step(lambda: None)
    step(lambda: log.append(("link", f.search_list.view.title, [e.name for e in f.search_list.view.entries])))
    step(lambda: (f.query.SetValue("christmas hits"), f.search_year.SetValue("2020")))
    step(lambda: None)
    step(lambda: None)
    step(lambda: None)
    step(lambda: log.append(("after year", f.search_list.view.title, f.FindFocus() is f.search_year)))
    # Lyrics: timed ones open on the line being sung, a real Enter in the field seeks, a picked song stays.
    # Emoji and long lines come first, so a wrong line position shows up.
    def fake_find(track):
        words = ["\U0001F3B5 " + "long " * 80, "", "second", "third"]
        return Lyrics(words, [0, 30000, 60000, 90000], "Fake") if track["id"] != "s1" else None

    def press_enter():
        assert f.FindFocus() is f.lyrics.text, "lyrics not focused"
        for msg in (0x100, 0x101):
            ctypes.windll.user32.PostMessageW(f.lyrics.text.GetHandle(), msg, 13, 0)

    def line():
        return f.lyrics.text.GetRange(f.lyrics.text.GetInsertionPoint(), f.lyrics.text.GetLastPosition()).split("\n")[0]

    step(lambda: (js.clear(), setattr(f.lyrics, "find", fake_find), f.poll()))
    step(lambda: f.goto_tab(5))
    step(lambda: check("opens on the line being sung", line() == "second", line()))
    step(lambda: (f.lyrics._to_line(3), press_enter()))
    step(lambda: check("Enter seeks to the line", "seek(90000)" in js, js[:]))
    step(lambda: f.cmd_lyrics(appmod.entry_from(T("s1"))))
    step(lambda: check("picked song without lyrics", f.lyrics.text.GetValue().startswith("No lyrics"), f.lyrics.text.GetValue()))
    step(lambda: (setattr(f, "last_uri", None), f.poll()))
    step(lambda: check("picked song stays", f.lyrics.current_entry().id == "s1", f.lyrics.heading.GetLabel()))
    step(lambda: f.goto_tab(5))
    step(lambda: check("back to the playing song", line() == "second", f.lyrics.heading.GetLabel()))
    # Podcasts go on where they were left, details open as text, genre alone searches, mixes and new releases load.
    EP = {"type": "episode", "id": "e1", "uri": "spotify:episode:e1", "name": "Ep one", "duration_ms": 600000, "description": "About it",
          "resume_point": {"fully_played": False, "resume_position_ms": 90000}}
    played, shown = [], []
    step(lambda: (setattr(FakeApi, "play", lambda self, **k: played.append(k)), f.library.push(View("Pod", static([appmod.entry_from(EP)]), context_uri="spotify:show:s"))))
    step(lambda: f.play_from(f.library.view, 0))
    step(lambda: check("episode goes on", played and played[-1].get("position_ms") == 90000 and played[-1].get("offset") == "spotify:episode:e1", played))
    # The row is old: Spotify knows a later position by now, and that one counts.
    fresh = {**EP, "resume_point": {"fully_played": False, "resume_position_ms": 200000}}
    real_item = FakeApi.item
    step(lambda: (setattr(FakeApi, "item", lambda self, kind, i: fresh), f.play_from(f.library.view, 0)))
    step(lambda: check("old row, fresh position", played[-1].get("position_ms") == 200000, played[-1]))
    # Ctrl+Enter on the podcast: the paused episode goes on; with another thing loaded, the begun one.
    SHOW = appmod.entry_from({"type": "show", "id": "s", "uri": "spotify:show:s", "name": "Pod"})
    real_playback = FakeApi.playback
    paused = {"is_playing": False, "progress_ms": 123000, "item": {**EP, "id": "e2", "uri": "spotify:episode:e2"},
              "device": {"id": "d1", "name": "Desk"}, "context": {"type": "show", "uri": "spotify:show:s"}}
    step(lambda: (setattr(FakeApi, "playback", lambda self: paused), f.cmd_play_item(SHOW)))
    step(lambda: check("paused podcast goes on", (played[-1].get("offset"), played[-1].get("position_ms")) == ("spotify:episode:e2", 123000), played[-1]))
    step(lambda: (setattr(FakeApi, "playback", real_playback),
                  setattr(FakeApi, "show_episodes", lambda self, i, offset=0: page([{**EP, "id": "old", "uri": "spotify:episode:old", "release_date": "2009-05-04"},
                                                                                   {**EP, "release_date": "2010-10-18"}])),
                  cfg.update(last_parts={}), f.cmd_play_item(SHOW)))
    step(lambda: check("begun episode goes on", (played[-1].get("offset"), played[-1].get("position_ms")) == ("spotify:episode:e1", 90000), played[-1]))
    # An episode that played before is remembered, also when others were begun.
    step(lambda: (setattr(f, "last_uri", None), f.on_state(paused), f.cmd_play_item(SHOW)))
    step(lambda: check("last heard episode goes on", (played[-1].get("offset"), played[-1].get("position_ms")) == ("spotify:episode:e2", 200000)
                       and Config(cfg.path)["last_parts"] == {"spotify:show:s": "spotify:episode:e2"}, (played[-1], cfg["last_parts"])))
    step(lambda: (setattr(FakeApi, "item", real_item), f.library.view.entries[0].obj.update(EP)))
    step(lambda: (delattr(FakeApi, "play"), setattr(f, "show_text", lambda title, text: shown.append((title, text))), f.cmd_details(f.library.view.entries[0])))
    step(lambda: check("details", shown and "About it" in shown[0][1] and "heard 1:30" in shown[0][1], shown))
    step(lambda: (f.query.SetValue(""), f.search_year.SetValue(""), f.search_type.SetSelection(1), f.search_genre.SetValue("synthwave")))
    for _ in range(4):
        step(lambda: None)
    step(lambda: check("genre alone", f.search_list.view.title == 'Tracks for genre:"synthwave"', f.search_list.view.title))
    step(lambda: (f.search_genre.SetValue(""), f.library.set_root(f.library_root())))
    step(lambda: None)
    step(lambda: f.library.push(next(e for e in f.library.view.entries if e.name == "Your mixes").open()))
    step(lambda: None)
    step(lambda: check("mixes", len(f.library.view.entries) >= 1 and "and more" in f.library.view.entries[0].name, rows(f.library)))
    step(lambda: f.library.push(f.library.view.entries[0].open()))
    step(lambda: None)
    step(lambda: check("a mix has songs", f.library.view.entries and f.library.view.entries[0].kind == "track", rows(f.library)))
    step(lambda: f.library.push(next(e for e in f.library_root().fetch(0)[0] if e.name == "New releases").open()))
    step(lambda: f.library.push(f.library.view.entries[1].open()))
    step(lambda: None)
    step(lambda: check("new releases load", f.library.view.title == "New from everybody" and f.library.view.loaded, rows(f.library)))
    # Radio: started by hand, and taking over when what Blinkify played runs out.
    step(lambda: (FakeApi.calls.clear(), f.cmd_start_radio(f.now.current_entry())))
    step(lambda: None)
    step(lambda: log.append(("radio start", [c[0] for c in FakeApi.calls if c[0] in ("play", "add_to_queue")],
                             f.session and f.session["total"])))
    step(lambda: (FakeApi.calls.clear(), f.session.update(total=50, played=set(), last="spotify:track:1"),
                  f.maybe_extend_radio({"is_playing": True, "progress_ms": 190000, "repeat_state": "off"}, T("1"))))
    step(lambda: None)
    step(lambda: log.append(("radio extend", sum(1 for c in FakeApi.calls if c[0] == "add_to_queue"))))
    step(lambda: log.append(("player info", f.player_info.GetValue(), f.player.running)))
    step(lambda: log.append(("cover jpeg bytes", cover_test())))

    accels = []
    bar = f.GetMenuBar()
    for mi in range(bar.GetMenuCount()):
        for item in bar.GetMenu(mi).GetMenuItems():
            if "\t" in item.GetItemLabel():
                acc = item.GetAccel()
                accels.append((item.GetItemLabel().split("\t")[1], acc.ToString() if acc else "NONE"))

    def run_steps(i=0):
        if i < len(steps):
            try:
                steps[i]()
            except Exception:  # noqa: BLE001
                import traceback
                errors.append(traceback.format_exc())
            wx.CallLater(250, run_steps, i + 1)
        else:
            f.Close()
    wx.CallLater(300, run_steps)
    app.MainLoop()
    for entry in log:
        print(entry)
    print("accels", [a for a in accels if a[1] == "NONE" or not a[1]], len(accels))
    print("calls", [c[0] for c in FakeApi.calls])
    print("ERRORS", len(errors))
    for e in errors:
        print(e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
