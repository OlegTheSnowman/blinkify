"""Main window: tabs, menus, keyboard commands and the glue to Spotify."""

import concurrent.futures
import datetime
import io
import time

import requests
import wx

from blinkify import APP_NAME, __version__, dialogs, speech, updater
from blinkify.api import Spotify, SpotifyError
from blinkify.auth import Auth, AuthError
from blinkify.config import Config
from blinkify.itemlist import ItemList
from blinkify.lyricsview import LyricsView
from blinkify.models import (Entry, View, details, entry_from, fmt_ms, item_count, names, paged, parse_link, resume_ms, section, static,
                             unique_songs)
from blinkify.nowplaying import REPEAT_STATES, NowPlaying
from blinkify.radio import Radio
from blinkify.webplayer import DEVICE_NAME, WebPlayer

SEARCH_TYPES = [("Everything", None), ("Tracks", "track"), ("Artists", "artist"), ("Albums", "album"),
                ("Playlists", "playlist"), ("Podcasts", "show"), ("Episodes", "episode"), ("Audiobooks", "audiobook")]

MEDIA_KEYS = [(0xB3, "cmd_play_pause"), (0xB0, "cmd_next"), (0xB1, "cmd_previous")]

HELP_TEXT = """Blinkify keyboard shortcuts

Tabs
Ctrl+1 Now playing, Ctrl+2 Search, Ctrl+3 Library, Ctrl+4 Queue, Ctrl+5 Devices, Ctrl+6 Lyrics.
Ctrl+L puts you in the search box. Ctrl+Tab also moves between tabs.
In Search, changing the type, the year or the genre runs the search again right away.
Genre works for tracks and artists, also without any words.
Paste a Spotify link in the search box and press Enter to open what it points to.

Playback (work from anywhere in the window)
Escape plays or pauses.
Alt+Right next track, Alt+Left previous track.
Alt+Shift+Right seek forward, Alt+Shift+Left seek back (step set in Settings).
Alt+Up and Alt+Down change the volume.
Ctrl+H turns shuffle on or off. Ctrl+R cycles repeat: off, all, one.
Ctrl+G jumps to a time you type, like 1:30.
Ctrl+I says what is playing and where it is.
Ctrl+Shift+S saves or removes the current track from your library.
Ctrl+Shift+L adds the current track to a playlist.
Ctrl+Shift+D moves playback to this computer (the built-in player).
The play, next and previous media keys work even when Blinkify is in the background.

In any list
Enter opens an album, artist, playlist, podcast or section, and plays a track or episode.
Ctrl+Enter plays the selected album, artist, playlist or podcast without opening it.
Backspace goes back. F5 refreshes.
Ctrl+Q adds to the queue. Ctrl+S saves or removes from your library (follows or unfollows artists and playlists).
Ctrl+Shift+Enter starts Blinkify Radio from the selected song (or the playing one on the Now playing tab).
Ctrl+Shift+A adds to a playlist. Ctrl+Shift+R goes to the artist, Ctrl+Shift+M to the album or podcast.
Ctrl+Shift+C copies the Spotify link.
Alt+Enter shows everything about the selected row, such as what a podcast episode is about.
Episodes and audiobook chapters say how much of them you heard, and Enter goes on from there. Ctrl+G and 0 starts from the beginning.
The Applications key or Shift+F10 opens a menu with every action for the selected row.

Lyrics
Ctrl+6 shows the lyrics of the playing song and follows it from song to song.
When the lyrics are timed, Ctrl+6 puts you on the line being sung, and Enter on a line plays the song from there.
Ctrl+Y in a list shows the lyrics of the selected song without playing it. Ctrl+6 goes back to the playing one.
Ctrl+Plus and Ctrl+Minus change the text size. F5 looks for the lyrics again.
Lyrics come from LRCLIB and lyrics.ovh, not from Spotify, so some songs have none.

In your own playlists
Delete removes the selected song. Ctrl+Z puts the last removed song back.
Ctrl+Shift+Up and Ctrl+Shift+Down move the selected song.
Ctrl+N makes a new playlist. The Playlist menu edits the name, description and cover.

What Spotify does not allow apps to do (so Blinkify cannot)
Artist top tracks, browse categories, other people's profiles,
recommendations, and downloading for offline listening.
Popular tracks come from a search instead, and Blinkify Radio and Your mixes stand in for recommendations.
"""


class MainFrame(wx.Frame):
    def __init__(self, config):
        super().__init__(None, title=APP_NAME, size=(980, 680))
        self.config = config
        speech.enabled = config["speech"]
        speech.allowed = lambda: not self.closing and not self.IsIconized() and wx.GetApp().IsActive()
        self.auth = Auth(config)
        self.api = Spotify(self.auth)
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        self.player = WebPlayer(self.auth, self.on_player_event, lambda: self.config["player_volume"])
        self.me = None
        self.closing = False
        self.polling = False
        self.last_uri = None
        self._state_at = 0.0   # when progress_ms was true
        self.announce_next = False
        self.undo = None
        self.editable_playlists = None
        self.hotkeys = []
        self._poll_soon = None
        self._vol_sync = None
        self._page_vol = None
        self._radio = None
        self._radio_busy = False
        self.session = None   # what Blinkify started: {"total", "played", "name"}; used to know when it runs out
        self._vol_target = None
        self._vol_hold_until = 0.0
        self._vol_inflight = False
        self._vol_again = False
        self._search_timer = None
        self._build_ui()
        self._build_menus()
        self.CreateStatusBar()
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda e: self.poll(), self.timer)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Bind(wx.EVT_ACTIVATE, self.on_activate)
        self.register_media_keys()
        wx.CallAfter(self.startup)
        if updater.FROZEN and config["check_updates"]:
            wx.CallLater(8000, self.check_updates, True)

    # ================================================================ UI
    def _build_ui(self):
        panel = wx.Panel(self)
        self.book = wx.Notebook(panel)
        self.now = NowPlaying(self.book, self)

        sp = wx.Panel(self.book)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(sp, label="Search &words:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.query = wx.TextCtrl(sp, style=wx.TE_PROCESS_ENTER)
        self.query.SetName("Search words")
        row.Add(self.query, 1, wx.RIGHT, 8)
        row.Add(wx.StaticText(sp, label="&Type:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.search_type = wx.Choice(sp, choices=[t[0] for t in SEARCH_TYPES])
        self.search_type.SetName("Type")
        self.search_type.SetSelection(0)
        row.Add(self.search_type, 0, wx.RIGHT, 8)
        go = wx.Button(sp, label="&Search")
        row.Add(go, 0, wx.RIGHT, 8)
        row.Add(wx.StaticText(sp, label="&Year:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.search_year = wx.TextCtrl(sp, size=(90, -1))
        self.search_year.SetName("Year, like 2020 or 1990-1999")
        self.search_year.SetHint("2020 or 1990-1999")
        row.Add(self.search_year)
        row.Add(wx.StaticText(sp, label="&Genre:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 4)
        self.search_genre = wx.TextCtrl(sp, size=(120, -1))
        self.search_genre.SetName("Genre, like synthwave, for tracks and artists")
        self.search_genre.SetHint("synthwave")
        row.Add(self.search_genre)
        self.search_list = ItemList(sp, self, "Search results")
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        s.Add(self.search_list, 1, wx.EXPAND)
        sp.SetSizer(s)
        self.query.Bind(wx.EVT_TEXT_ENTER, lambda e: self.do_search())
        go.Bind(wx.EVT_BUTTON, lambda e: self.do_search())
        # Filters apply as soon as they change, keeping focus where it is.
        self.search_type.Bind(wx.EVT_CHOICE, lambda e: self.search_soon(300))
        self.search_year.Bind(wx.EVT_TEXT, lambda e: self.search_soon(700))
        self.search_genre.Bind(wx.EVT_TEXT, lambda e: self.search_soon(900))

        self.library = ItemList(self.book, self, "Library")
        self.queue_list = ItemList(self.book, self, "Queue")

        dp = wx.Panel(self.book)
        self.devices_list = ItemList(dp, self, "Devices")
        ds = wx.BoxSizer(wx.VERTICAL)
        ds.Add(self.devices_list, 1, wx.EXPAND)
        ds.Add(wx.StaticText(dp, label="Built-in player"), 0, wx.LEFT | wx.TOP, 6)
        self.player_info = wx.TextCtrl(dp, value="Not started.", size=(-1, 50),
                                       style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.player_info.SetName("Built-in player")
        ds.Add(self.player_info, 0, wx.EXPAND | wx.ALL, 6)
        brow = wx.BoxSizer(wx.HORIZONTAL)
        here = wx.Button(dp, label="Play on this &computer")
        restart = wx.Button(dp, label="Restart built-in pla&yer")
        refresh = wx.Button(dp, label="&Refresh devices")
        for b in (here, restart, refresh):
            brow.Add(b, 0, wx.RIGHT, 6)
        ds.Add(brow, 0, wx.ALL, 6)
        dp.SetSizer(ds)
        here.Bind(wx.EVT_BUTTON, lambda e: self.cmd_play_here())
        restart.Bind(wx.EVT_BUTTON, lambda e: self.restart_player())
        refresh.Bind(wx.EVT_BUTTON, lambda e: self.devices_list.refresh())

        self.lyrics = LyricsView(self.book, self)

        for page, label in ((self.now, "Now playing"), (sp, "Search"), (self.library, "Library"),
                            (self.queue_list, "Queue"), (dp, "Devices"), (self.lyrics, "Lyrics")):
            self.book.AddPage(page, label)
        self.lists = {1: self.search_list, 2: self.library, 3: self.queue_list, 4: self.devices_list}
        self.book.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.on_tab)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(self.book, 1, wx.EXPAND)
        panel.SetSizer(s)

    def _build_menus(self):
        bar = wx.MenuBar()

        def menu(title, items):
            m = wx.Menu()
            for it in items:
                if it is None:
                    m.AppendSeparator()
                    continue
                label, handler = it
                mi = m.Append(wx.ID_ANY, label)
                self.Bind(wx.EVT_MENU, lambda e, h=handler: h(), mi)
            bar.Append(m, title)

        menu("&File", [
            ("&Sign in again", self.sign_in_again),
            ("Sign &out", self.sign_out),
            ("Se&ttings...", self.show_settings),
            None,
            ("E&xit", self.Close),
        ])
        menu("&Playback", [
            ("&Play or pause\tEsc", self.cmd_play_pause),
            ("&Next track\tAlt+Right", self.cmd_next),
            ("Pre&vious track\tAlt+Left", self.cmd_previous),
            ("Seek &forward\tAlt+Shift+Right", lambda: self.cmd_seek_relative(1)),
            ("Seek &back\tAlt+Shift+Left", lambda: self.cmd_seek_relative(-1)),
            ("Volume &up\tAlt+Up", lambda: self.cmd_volume_step(1)),
            ("Volume &down\tAlt+Down", lambda: self.cmd_volume_step(-1)),
            ("&Shuffle on or off\tCtrl+H", self.cmd_toggle_shuffle),
            ("&Repeat mode\tCtrl+R", self.cmd_cycle_repeat),
            ("&Go to time...\tCtrl+G", self.cmd_go_to_time),
            None,
            ("&What is playing\tCtrl+I", self.cmd_announce),
            ("Save current track to &library\tCtrl+Shift+S", lambda: self.cmd_toggle_save(self.now.current_entry())),
            ("Add current track to pla&ylist...\tCtrl+Shift+L", lambda: self.cmd_add_to_playlist(self.now.current_entry())),
            ("Play on this &computer\tCtrl+Shift+D", self.cmd_play_here),
        ])
        menu("&Item", [
            ("&Play\tCtrl+Enter", lambda: self.cmd_play_item(self.current_entry())),
            ("Add to &queue\tCtrl+Q", lambda: self.cmd_queue(self.current_entry())),
            ("&Save or remove from library\tCtrl+S", lambda: self.cmd_toggle_save(self.current_entry())),
            ("Add to p&laylist...\tCtrl+Shift+A", lambda: self.cmd_add_to_playlist(self.current_entry())),
            ("Start &radio from this song\tCtrl+Shift+Enter", lambda: self.cmd_start_radio(self.current_entry())),
            ("L&yrics\tCtrl+Y", lambda: self.cmd_lyrics(self.current_entry())),
            ("Go to &artist\tCtrl+Shift+R", lambda: self.cmd_go_artist(self.current_entry())),
            ("Go to al&bum or podcast\tCtrl+Shift+M", lambda: self.cmd_go_album(self.current_entry())),
            ("&Copy Spotify link\tCtrl+Shift+C", lambda: self.cmd_copy_link(self.current_entry())),
            ("&Details\tAlt+Enter", lambda: self.cmd_details(self.current_entry())),
        ])
        menu("Play&list", [
            ("&New playlist...\tCtrl+N", self.cmd_new_playlist),
            ("&Edit name and description...", self.cmd_edit_playlist),
            ("Change &cover image...", self.cmd_playlist_cover),
            ("&Remove selected song (Delete)", lambda: self.cmd_remove_from_playlist(self.current_list())),
            ("&Undo last removal (Ctrl+Z in the list)", self.cmd_undo_remove),
        ])
        menu("&View", [
            ("&Now playing\tCtrl+1", lambda: self.goto_tab(0)),
            ("&Search\tCtrl+2", lambda: self.goto_tab(1)),
            ("&Library\tCtrl+3", lambda: self.goto_tab(2)),
            ("&Queue\tCtrl+4", lambda: self.goto_tab(3)),
            ("&Devices\tCtrl+5", lambda: self.goto_tab(4)),
            ("&Lyrics\tCtrl+6", lambda: self.goto_tab(5)),
            ("Search bo&x\tCtrl+L", self.focus_search),
            None,
            ("Go &back (Backspace)", self.cmd_back),
            ("&Refresh\tF5", self.cmd_refresh),
        ])
        menu("&Help", [
            ("&Keyboard shortcuts\tF1", lambda: self.show_text("Keyboard shortcuts", HELP_TEXT)),
            ("Check for &updates", lambda: self.check_updates(quiet=False)),
            ("&About Blinkify", self.show_about),
        ])
        self.SetMenuBar(bar)

    # ============================================================ plumbing
    def run(self, fn, *args, ok=None, fail=None):
        """Runs fn off the UI thread. ok(result) or fail(error) run on the UI thread.
        fail returning True means it handled the error; otherwise it is reported."""
        def job():
            try:
                result = fn(*args)
            except Exception as e:  # noqa: BLE001 - every error is reported to the user
                wx.CallAfter(self._done, fail, e, True)
                return
            wx.CallAfter(self._done, ok, result, False)
        if not self.closing:
            self.pool.submit(job)

    def _done(self, callback, value, is_error):
        if self.closing:
            return
        if is_error:
            handled = callback(value) if callback else None
            if handled is not True:
                self.report(value)
        elif callback:
            callback(value)

    def report(self, err):
        if isinstance(err, requests.RequestException):
            text = "Network problem: could not reach Spotify."
        elif isinstance(err, AuthError):
            text = f"{err} Use File, Sign in again."
        else:
            text = str(err) or type(err).__name__
        self.status(text, speak=True)

    def status(self, text, speak=False):
        self.SetStatusText(text)
        if speak:
            speech.speak(text)

    def current_list(self):
        return self.lists.get(self.book.GetSelection())

    def current_entry(self):
        if self.book.GetSelection() == 0:
            return self.now.current_entry()
        if self.book.GetSelection() == 5:
            return self.lyrics.current_entry()
        lst = self.current_list()
        return lst.selected() if lst else None

    def goto_tab(self, i):
        self.book.SetSelection(i)
        if i == 0:
            self.now.info.SetFocus()
        elif i == 5:
            self.lyrics.text.SetFocus()
            self.lyrics.show_playing()
        elif i == 1 and (self.search_list.view is None or self.FindFocus() is not self.search_list.list):
            self.query.SetFocus()
            self.query.SelectAll()
        else:
            self.lists[i].list.SetFocus()

    def focus_search(self):
        self.book.SetSelection(1)
        self.query.SetFocus()
        self.query.SelectAll()

    def on_tab(self, event):
        if event.GetEventObject() is self.book and self.me:
            if event.GetSelection() == 3:
                self.queue_list.refresh()
            elif event.GetSelection() == 4:
                self.devices_list.refresh()
            elif event.GetSelection() == 5:
                self.lyrics.shown()
        event.Skip()

    def show_text(self, title, text):
        dlg = dialogs.TextDialog(self, title, text)
        dlg.ShowModal()
        dlg.Destroy()

    def show_about(self):
        self.show_text("About Blinkify", f"{APP_NAME} {__version__}\n\n"
                       "A keyboard and screen reader friendly Spotify player and remote.\n"
                       "Playback uses Spotify's official Web Playback SDK inside a hidden window, "
                       "and everything else uses the official Spotify Web API.")

    # ======================================================= sign in, start
    def startup(self):
        if not self.config["client_id"]:
            dlg = dialogs.SetupDialog(self)
            ok = dlg.ShowModal() == wx.ID_OK
            if ok:
                self.config["client_id"] = dlg.value
            dlg.Destroy()
            if not ok:
                self.status("Not connected. Open File, Settings to add your Spotify Client ID.", speak=True)
                return
        if self.auth.signed_in:
            self.after_sign_in()
        else:
            self.sign_in()

    def sign_in(self):
        self.status("Spotify sign-in opened in your web browser. Blinkify waits for it.", speak=True)
        self.run(self.auth.login, ok=lambda _: self.after_sign_in())

    def sign_in_again(self):
        self.auth.sign_out()
        self.player.stop()
        self.sign_in()

    def sign_out(self):
        self.auth.sign_out()
        self.player.stop()
        self.timer.Stop()
        self.me = None
        self.now.update(None)
        self.status("Signed out. Use File, Sign in again to connect.", speak=True)

    def after_sign_in(self):
        def fail(err):
            if isinstance(err, AuthError) or (isinstance(err, SpotifyError) and err.status in (400, 401)):
                self.status("Spotify needs you to sign in again. Opening the browser.", speak=True)
                self.auth.sign_out()
                self.sign_in()
                return True
            return False
        self.run(self.api.me, ok=self._got_me, fail=fail)

    def _got_me(self, me):
        self.me = me
        self.editable_playlists = None
        self.status(f"Signed in as {me.get('display_name') or me.get('id')}.", speak=True)
        self.library.set_root(self.library_root())
        self.queue_list.set_root(View("Queue", self.fetch_queue))
        self.devices_list.set_root(View("Devices", self.fetch_devices))
        self.timer.Start(1500)
        if self.config["start_local_player"]:
            self.start_player()
        self.poll()

    # ======================================================= hidden player
    def start_player(self):
        if not WebPlayer.available():
            self.set_player_info("Microsoft Edge WebView2 is missing, so the built-in player cannot run. "
                                 "Install the WebView2 Runtime from Microsoft, or play on another device.")
            return
        self.set_player_info("Starting...")
        self.player.start()

    def restart_player(self):
        self.set_player_info("Restarting...")
        self.player.restart()

    def set_player_info(self, text):
        self.player_info.SetValue(text)

    def on_player_event(self, msg):
        kind = msg.get("type")
        if kind == "ready":
            self._page_vol = self.config["player_volume"]   # what the page started with: the last volume used here
            self.configure_player()
            self.player.run_js(f"setBase({self._page_vol / 100:.2f})")
            self.set_player_info(f"Ready. It shows up as {DEVICE_NAME} in the device list.")
            self.status("Built-in player is ready.")
            if self.book.GetSelection() == 4:
                self.devices_list.refresh()
        elif kind == "not_ready":
            self.set_player_info("Lost the connection to Spotify. It reconnects by itself.")
        elif kind == "connect" and not msg.get("ok"):
            self.set_player_info("Could not connect to Spotify. Try Restart built-in player.")
        elif kind == "state":
            if self._poll_soon:
                self._poll_soon.Stop()
            self._poll_soon = wx.CallLater(250, self.poll)
        elif kind == "error":
            k, text = msg.get("kind"), msg.get("message", "")
            if k == "authentication_error":
                info = ("Spotify did not accept the sign-in for playback. Use File, Sign in again "
                        "so Blinkify can ask for the playback permission.")
            elif k == "account_error":
                info = "Spotify says the built-in player needs a Premium account."
            elif k == "initialization_error":
                info = f"This computer cannot run Spotify's player: {text}"
            elif k == "token" and not self.auth.signed_in:
                return
            else:
                info = text or "Unknown problem."
            self.set_player_info(info)
            self.status("Built-in player: " + info, speak=k != "playback_error")

    def configure_player(self):
        smooth = "true" if self.config["smooth_controls"] else "false"
        self.player.run_js(f"configure({{smooth: {smooth}, fade: {int(self.config['fade_seconds']) * 1000}}})")

    def cmd_play_here(self):
        if not self.player.device_id:
            if not self.player.running:
                self.start_player()
            self.status("The built-in player is not ready yet. Try again in a few seconds.", speak=True)
            return
        playing = bool(self.now.state and self.now.state.get("is_playing"))
        self.run(self.api.transfer, self.player.device_id, True if playing or not self.now.state else False,
                 ok=lambda _: (self.status("Playing on this computer.", speak=True), self.poll_later()))

    # ============================================================= polling
    def poll(self):
        if self.polling or not self.me or self.closing or time.time() < self.api.blocked_until:
            return
        self.polling = True

        def ok(state):
            self.polling = False
            self.on_state(state)

        def fail(err):
            self.polling = False
            self.SetStatusText(f"Could not read playback: {err}")
            return True
        self.run(self.api.playback, ok=ok, fail=fail)

    def poll_later(self, ms=500):
        wx.CallLater(ms, self.poll)

    def on_activate(self, event):
        if self.me and not self.closing:
            self.timer.Start(1500 if event.GetActive() else 5000)
        event.Skip()

    def position_ms(self):
        """Where the song is now, counting on from what was last reported."""
        st = self.now.state or {}
        gone = (time.time() - self._state_at) * 1000 if st.get("is_playing") else 0
        return int(st.get("progress_ms") or 0) + int(gone)

    def on_state(self, state):
        self._state_at = time.time()
        dev = (state or {}).get("device") or {}
        if self.local_active() and dev:
            # The built-in player's fades change the volume Spotify reports, so
            # never copy that back: Blinkify's own value is the real one. Only
            # the first report after the player starts is taken as the start value.
            if self._page_vol is None and dev.get("volume_percent") is not None:
                self._page_vol = int(dev["volume_percent"])
                self.player.run_js(f"setBase({self._page_vol / 100:.2f})")
            if self._page_vol is not None:
                dev["volume_percent"] = self._page_vol
        elif self.volume_held() and dev:
            if dev.get("volume_percent") == self._vol_target and not self._vol_inflight:
                self._vol_hold_until = 0.0   # Spotify has caught up
            else:
                dev["volume_percent"] = self._vol_target   # stale report: keep what the user chose
        self.now.update(state)
        item = (state or {}).get("item")
        title = f"{self.describe_title(item)} - {APP_NAME}" if item else APP_NAME
        if title != self.GetTitle():
            self.SetTitle(title)
        uri = item.get("uri") if item else None
        if uri and self.session is not None:
            self.session["played"].add(uri)
        self.maybe_extend_radio(state, item)
        if uri != self.last_uri:
            self.last_uri = uri
            self._remember_part(state, item)
            self.lyrics.song_changed(item, self.announce_next)
            if uri and not uri.startswith("spotify:local"):
                self.run(self.api.library_contains, [uri],
                         ok=lambda res, u=uri: self.now.set_saved(bool(res and res[0])) if u == self.last_uri else None,
                         fail=lambda e: True)
            if uri and self.announce_next:
                self.announce_next = False
                speech.speak(self.describe_item(item))

    @staticmethod
    def _homes(state):
        """The podcast or audiobook the playing item belongs to, as uris."""
        item = (state or {}).get("item") or {}
        found = [((state or {}).get("context") or {}).get("uri"), (item.get("show") or {}).get("uri"),
                 (item.get("audiobook") or {}).get("uri")]
        return [u for u in found if u and u.split(":")[1] in ("show", "audiobook")]

    def _remember_part(self, state, item):
        """Which episode of a podcast came last. Spotify only keeps how far each one got."""
        for home in self._homes(state)[:1]:
            parts = {k: v for k, v in self.config["last_parts"].items() if k != home}
            parts[home] = item["uri"]
            self.config["last_parts"] = dict(list(parts.items())[-200:])

    @staticmethod
    def describe_title(item):
        by = names(item.get("artists")) or (item.get("show") or {}).get("name", "")
        return f"{by} - {item.get('name', '')}" if by else item.get("name", "")

    @staticmethod
    def describe_item(item):
        by = names(item.get("artists")) or (item.get("show") or {}).get("name", "")
        return f"{item.get('name', '')}, {by}" if by else item.get("name", "")

    # ===================================================== player commands
    def _play(self, **kw):
        """Worker thread. Plays, falling back to the built-in player if nothing is active."""
        try:
            self.api.play(**kw)
        except SpotifyError as e:
            if e.status == 404 and self.player.device_id:
                self.api.play(device_id=self.player.device_id, **kw)
            else:
                raise

    def _resume(self):
        try:
            self.api.play()
        except SpotifyError as e:
            if e.status == 404 and self.player.device_id:
                self.api.transfer(self.player.device_id, play=True)
            else:
                raise

    def _cmd(self, fn, *args, say=None):
        self.run(fn, *args, ok=lambda _: (say and self.status(say, speak=True), self.poll_later(350)))

    def local_active(self):
        """True when the built-in player is the device playing now. Commands then
        go straight to it, which is instant, instead of through Spotify's servers."""
        dev = ((self.now.state or {}).get("device") or {}).get("id")
        return bool(dev and dev == self.player.device_id and self.player.running)

    def _local(self, js, say=None):
        self.player.run_js(js)
        if say:
            self.status(say, speak=True)
        self.poll_later(400)

    def cmd_play_pause(self):
        st = self.now.state
        playing = bool(st and st.get("is_playing"))
        if self.local_active():
            if st:
                st["is_playing"] = not playing
            self._local("pause()" if playing else "resume()", say="Paused" if playing else "Playing")
        elif playing:
            self._cmd(self.api.pause, say="Paused")
        else:
            self._cmd(self._resume, say="Playing")

    def cmd_next(self):
        self.announce_next = True
        if self.local_active():
            self._local("nextTrack()")
        else:
            self._cmd(self.api.next)

    def cmd_previous(self):
        self.announce_next = True
        if self.local_active():
            self._local("previousTrack()")
        else:
            self._cmd(self.api.previous)

    def cmd_seek(self, ms, say=None):
        if self.now.state:
            self.now.state["progress_ms"] = int(ms)
            self._state_at = time.time()
        if self.local_active():
            self._local(f"seek({int(ms)})", say=say)
        else:
            self._cmd(self.api.seek, ms, say=say)

    def cmd_seek_relative(self, direction):
        st = self.now.state
        if not st or not st.get("item"):
            self.status("Nothing is playing.", speak=True)
            return
        target = max(0, int(st.get("progress_ms") or 0) + direction * int(self.config["seek_seconds"]) * 1000)
        self.cmd_seek(target, say=fmt_ms(target))

    def cmd_go_to_time(self):
        text = dialogs.ask_text(self, "Go to time", "Time to jump to, like 1:30 or 90:")
        if text is None:
            return
        ms = dialogs.parse_time(text)
        if ms is None:
            self.status("That is not a time. Use minutes and seconds, like 1:30.", speak=True)
            return
        self.cmd_seek(ms, say=f"Jumped to {fmt_ms(ms)}")

    def volume_held(self):
        """True for a few seconds after a volume change, until Spotify reports it back."""
        return self._vol_target is not None and time.time() < self._vol_hold_until

    def cmd_volume(self, percent, say=False):
        percent = max(0, min(100, int(percent)))
        self._vol_target = percent
        self._vol_hold_until = time.time() + 4
        dev = (self.now.state or {}).get("device")
        if dev is not None:
            dev["volume_percent"] = percent
        if say:
            self.status(f"Volume {percent}", speak=True)
        local = self.local_active()
        if local:
            # Instant in the built-in player; Spotify is told once the keys stop.
            self.player.run_js(f"setBase({percent / 100:.2f})")
            self._page_vol = percent
        if self._vol_sync:
            self._vol_sync.Stop()
        self._vol_sync = wx.CallLater(500 if local else 100, self._send_volume)

    def _send_volume(self):
        """One volume request at a time, always with the newest value, so quick
        key presses can never land out of order and undo each other."""
        if self._vol_inflight:
            self._vol_again = True
            return
        self._vol_inflight = True
        value = self._vol_target
        # Kept for the next start, once the keys have stopped. Other devices keep their own.
        if self.local_active() and value != self.config["player_volume"]:
            self.config["player_volume"] = value

        def done(_=None):
            self._vol_inflight = False
            self._vol_hold_until = max(self._vol_hold_until, time.time() + 2)
            if self._vol_again or value != self._vol_target:
                self._vol_again = False
                self._send_volume()

        def fail(_err):
            done()
            return False
        self.run(self.api.volume, value, ok=done, fail=fail)

    def cmd_volume_step(self, direction):
        dev = (self.now.state or {}).get("device") or {}
        current = self._vol_target if self.volume_held() else dev.get("volume_percent")
        if current is None:
            self.status("This device does not report its volume.", speak=True)
            return
        self.cmd_volume(int(current) + direction * int(self.config["volume_step"]), say=True)

    def cmd_shuffle(self, state):
        self._cmd(self.api.shuffle, state, say=f"Shuffle {'on' if state else 'off'}")

    def cmd_toggle_shuffle(self):
        self.cmd_shuffle(not bool((self.now.state or {}).get("shuffle_state")))

    def cmd_repeat(self, state):
        label = {"off": "Repeat off", "context": "Repeat all", "track": "Repeat one"}[state]
        self._cmd(self.api.repeat, state, say=label)

    def cmd_cycle_repeat(self):
        cur = (self.now.state or {}).get("repeat_state", "off")
        nxt = REPEAT_STATES[(REPEAT_STATES.index(cur) + 1) % 3 if cur in REPEAT_STATES else 0]
        self.cmd_repeat(nxt)

    def cmd_announce(self):
        st = self.now.state
        if not st or not st.get("item"):
            self.status("Nothing is playing.", speak=True)
            return
        item = st["item"]
        dev = (st.get("device") or {}).get("name", "")
        self.status(f"{'Playing' if st.get('is_playing') else 'Paused'}: {self.describe_item(item)}. "
                    f"{fmt_ms(st.get('progress_ms'))} of {fmt_ms(item.get('duration_ms'))}, on {dev}.", speak=True)

    # ======================================================= item commands
    def activate(self, panel, view, index, entry):
        k = entry.kind
        if k == "section" and entry.open:
            panel.push(entry.open())
        elif k == "device":
            self.transfer_to(entry)
        elif entry.playable_context:
            panel.push(self.open_view(entry))
        elif entry.playable_item:
            self.play_from(view, index)

    def _resume_in(self, entry):
        """Worker thread. (uri, position) to go on with in a podcast or audiobook. Left to
        itself, Spotify starts these at a place of its own. (None, None) if nothing was begun."""
        if entry.kind not in ("show", "audiobook"):
            return None, None
        try:
            now = self.api.playback() or {}
            item = now.get("item") or {}
            if entry.uri in self._homes(now) and item.get("uri"):
                return item["uri"], now.get("progress_ms") or None
            last = self.config["last_parts"].get(entry.uri)
            if last:
                kind = "episode" if entry.kind == "show" else "chapter"
                return last, resume_ms(self.api.item(kind, last.split(":")[-1])) or None
            fetch = self.api.show_episodes if entry.kind == "show" else self.api.audiobook_chapters
            begun = [x for x in (fetch(entry.id) or {}).get("items") or [] if x and resume_ms(x)]
        except SpotifyError:
            return None, None
        if not begun:
            return None, None
        # Podcasts are listed newest first or oldest first, so go by the date.
        part = max(begun, key=lambda x: x.get("release_date") or "") if entry.kind == "show" else begun[-1]
        return part["uri"], resume_ms(part)

    def _resume_at(self, entry):
        """Worker thread. Where an episode or chapter was left, asked fresh: the row only
        knows how far it was when the list was loaded. None starts from the beginning."""
        if entry.kind not in ("episode", "chapter"):
            return None
        try:
            now = self.api.playback() or {}
            if (now.get("item") or {}).get("uri") == entry.uri and now.get("progress_ms"):
                return now["progress_ms"]   # still loaded in the player, which knows best
            entry.obj = {**entry.obj, **(self.api.item(entry.kind, entry.id) or {})}
        except SpotifyError:
            pass   # what the row knows is better than nothing
        return resume_ms(entry.obj) or None

    def play_from(self, view, index):
        e = view.entries[index]
        uris = [x.uri for x in view.entries[index:] if x.playable_item and x.uri and not x.uri.startswith("spotify:local")][:200]
        ctx = view.context_uri if view.context_uri and not view.context_uri.startswith("spotify:artist") else ""

        def job():
            start = self._resume_at(e)
            if ctx:
                try:
                    self._play(context_uri=ctx, offset=e.uri, position_ms=start)
                    return start
                except SpotifyError as err:
                    # Liked Songs has no official context; fall back to a list of URIs.
                    if ":collection" not in ctx or err.status not in (400, 403, 404) or "device" in str(err).lower():
                        raise
            self._play(uris=uris, position_ms=start)
            return start

        self.announce_next = True
        self.last_uri = None
        total = (view.total or len(view.entries)) - index if ctx else len(uris)
        # The last song is known when everything is loaded (or for a plain list).
        last = uris[-1] if uris and (not ctx or view.next_cursor is None) else None
        self.session = {"total": max(1, total), "played": set(), "name": view.title, "last": last}
        self.run(job, ok=lambda start: (
            self.status(f"Going on at {fmt_ms(start)}", speak=True) if start else self.status(f"Playing {e.name}"),
            self.poll_later(400)))

    def cmd_play_item(self, entry):
        if entry is None:
            return
        if entry.playable_context:
            self.announce_next = True
            o = entry.obj or {}
            if entry.kind in ("album", "playlist"):
                total = o.get("total_tracks") or item_count(o)
            else:
                total = 10 if entry.kind == "artist" else None   # an artist plays their top 10
            self.session = {"total": total, "played": set(), "name": entry.name, "last": None} if total else None

            def job():
                part, start = self._resume_in(entry)
                self._play(context_uri=entry.uri, offset=part, position_ms=start)
                return start
            self.run(job, ok=lambda start: (
                self.status(f"Going on at {fmt_ms(start)}", speak=True) if start else self.status(f"Playing {entry.name}"),
                self.poll_later(400)))
        elif entry.playable_item:
            lst = self.current_list()
            if lst and lst.selected() is entry:
                self.play_from(lst.view, lst.selected_index())
            else:
                self.announce_next = True
                self.run(lambda: self._play(uris=[entry.uri], position_ms=self._resume_at(entry)), ok=lambda _: self.poll_later(400))
        elif entry.kind == "device":
            self.transfer_to(entry)

    def transfer_to(self, entry):
        if (entry.obj or {}).get("is_restricted"):
            self.status(f"{entry.name} does not allow remote control.", speak=True)
            return
        playing = bool(self.now.state and self.now.state.get("is_playing"))
        self.run(self.api.transfer, entry.id, playing or not self.now.state,
                 ok=lambda _: (self.status(f"Playback moved to {entry.name}.", speak=True),
                               self.devices_list.refresh(), self.poll_later(600)))

    def cmd_queue(self, entry):
        if entry is None:
            return
        if entry.playable_item:
            self.run(self.api.add_to_queue, entry.uri,
                     ok=lambda _: self.status(f"Added to queue: {entry.name}", speak=True))
        elif entry.kind == "album":
            def job():
                tracks = (self.api.album_tracks(entry.id) or {}).get("items", [])
                for t in tracks:
                    self.api.add_to_queue(t["uri"])
                return len(tracks)
            self.run(job, ok=lambda n: self.status(f"Added {n} tracks from {entry.name} to the queue.", speak=True))
        else:
            self.status("Only tracks, episodes and albums can go in the queue.", speak=True)

    def cmd_details(self, entry):
        """Everything Spotify says about a row, read fresh, since lists hold only part of it."""
        if entry is None or not entry.obj or entry.kind == "device":
            self.status("There are no details for this.", speak=True)
            return

        def show(o):
            self.show_text(f"Details: {entry.name}", details({**entry.obj, **(o or {})}))

        def fail(_e):
            show(None)   # what the list knows is better than nothing
            return True
        if entry.id:
            self.run(self.api.item, entry.kind, entry.id, ok=show, fail=fail)
        else:
            show(None)

    def cmd_lyrics(self, entry):
        """Lyrics of the given song, without playing it."""
        if entry is None or entry.kind != "track" or not entry.obj:
            self.status("Pick a song to see its lyrics.", speak=True)
            return
        self.lyrics.follow = False   # switching tabs must not load the playing song first
        self.book.SetSelection(5)
        self.lyrics.text.SetFocus()
        self.lyrics.show_track(entry.obj)

    def cmd_toggle_save(self, entry):
        if entry is None or not entry.saveable:
            self.status("This cannot be saved to your library.", speak=True)
            return
        follow = entry.kind in ("artist", "playlist")

        def check():
            return bool(self.api.library_contains([entry.uri])[0])

        def got(saved):
            if saved and entry.kind == "playlist" and self.me and \
                    (entry.obj.get("owner") or {}).get("id") == self.me.get("id"):
                if wx.MessageBox(f"Remove your playlist {entry.name} from your library? "
                                 "Spotify treats this as deleting it.", "Remove playlist",
                                 wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) != wx.YES:
                    return
            fn = self.api.library_remove if saved else self.api.library_save
            if saved:
                say = f"Unfollowed {entry.name}" if follow else f"Removed {entry.name} from your library"
            else:
                say = f"Following {entry.name}" if follow else f"Saved {entry.name} to your library"

            def done(_):
                self.status(say, speak=True)
                self.editable_playlists = None
                if entry.uri == self.last_uri:
                    self.now.set_saved(not saved)
            self.run(fn, [entry.uri], ok=done)
        self.run(check, ok=got)

    def cmd_add_to_playlist(self, entry):
        if entry is None or entry.kind not in ("track", "episode", "album"):
            self.status("Pick a track, episode or album to add.", speak=True)
            return
        self.with_editable_playlists(lambda pls: self._pick_playlist_and_add(entry, pls))

    def with_editable_playlists(self, then):
        if self.editable_playlists is not None:
            then(self.editable_playlists)
            return

        def job():
            out, offset = [], 0
            while True:
                page = self.api.my_playlists(offset) or {}
                items = [p for p in page.get("items", []) if p]
                out.extend(p for p in items if (p.get("owner") or {}).get("id") == self.me.get("id") or p.get("collaborative"))
                offset += len(items)
                if not page.get("next") or not items:
                    return out

        def ok(pls):
            self.editable_playlists = pls
            then(pls)
        self.status("Loading your playlists...")
        self.run(job, ok=ok)

    def _pick_playlist_and_add(self, entry, playlists):
        labels = ["New playlist..."] + [p.get("name", "") for p in playlists]
        i = dialogs.choose(self, "Add to playlist", f"Add {entry.name} to:", labels)
        if i is None:
            return
        if i == 0:
            self.cmd_new_playlist(then=lambda pl: self._add_to(entry, pl))
        else:
            self._add_to(entry, playlists[i - 1])

    def _add_to(self, entry, playlist):
        def job():
            if entry.kind == "album":
                uris = [t["uri"] for t in (self.api.album_tracks(entry.id) or {}).get("items", [])]
            else:
                uris = [entry.uri]
            self.api.add_to_playlist(playlist["id"], uris)
            return len(uris)
        self.run(job, ok=lambda n: self.status(
            f"Added {entry.name} to {playlist.get('name')}" + (f" ({n} tracks)" if n > 1 else ""), speak=True))

    def _artists_of(self, entry):
        if entry is None or entry.obj is None:
            return []
        if entry.kind == "artist":
            return [entry.obj]
        return [a for a in entry.obj.get("artists") or [] if a.get("id")]

    def _target_list(self):
        lst = self.current_list()
        if lst is None or lst is self.devices_list or lst is self.queue_list:
            self.book.SetSelection(2)
            lst = self.library
        return lst

    def cmd_go_artist(self, entry):
        artists = self._artists_of(entry)
        if not artists:
            self.status("No artist to go to.", speak=True)
            return
        i = 0 if len(artists) == 1 else dialogs.choose(self, "Go to artist", "Which artist?", [a["name"] for a in artists])
        if i is None:
            return
        a = artists[i]
        self._target_list().push(self.open_view(Entry("artist", a["name"], uri=a.get("uri", ""), id=a["id"], obj=a)))

    def cmd_go_album(self, entry):
        if entry is None or entry.obj is None:
            return
        o = entry.obj
        if entry.kind == "track" and (o.get("album") or {}).get("id"):
            target = entry_from(dict(o["album"], type="album"))
        elif entry.kind == "episode" and (o.get("show") or {}).get("id"):
            target = entry_from(dict(o["show"], type="show"))
        elif entry.playable_context:
            target = entry
        else:
            self.status("No album or podcast to go to.", speak=True)
            return
        self._target_list().push(self.open_view(target))

    def cmd_copy_link(self, entry):
        if entry is None or not entry.uri or entry.uri.startswith("spotify:local"):
            return
        parts = entry.uri.split(":")
        link = f"https://open.spotify.com/{parts[-2]}/{parts[-1]}"
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(link))
            wx.TheClipboard.Close()
            self.status("Link copied.", speak=True)

    def item_menu(self, panel):
        entry = panel.selected()
        if entry is None or entry.kind in ("info",):
            return
        m = wx.Menu()

        def add(label, fn):
            mi = m.Append(wx.ID_ANY, label)
            self.Bind(wx.EVT_MENU, lambda e: fn(), mi)

        if entry.kind == "section":
            add("Open", lambda: panel.push(entry.open()))
        elif entry.kind == "device":
            add("Play on this device", lambda: self.transfer_to(entry))
        else:
            if entry.playable_context:
                add("Open\tEnter", lambda: panel.push(self.open_view(entry)))
            add("Play\tCtrl+Enter", lambda: self.cmd_play_item(entry))
            if entry.playable_item or entry.kind == "album":
                add("Add to queue\tCtrl+Q", lambda: self.cmd_queue(entry))
            if entry.saveable:
                follow = entry.kind in ("artist", "playlist")
                add("Follow or unfollow\tCtrl+S" if follow else "Save or remove from library\tCtrl+S",
                    lambda: self.cmd_toggle_save(entry))
            if entry.kind in ("track", "episode", "album"):
                add("Add to playlist...\tCtrl+Shift+A", lambda: self.cmd_add_to_playlist(entry))
            if entry.kind == "track":
                add("Start radio from this song\tCtrl+Shift+Enter", lambda: self.cmd_start_radio(entry))
            if entry.kind == "track":
                add("Lyrics\tCtrl+Y", lambda: self.cmd_lyrics(entry))
            if entry.kind in ("track", "album"):
                add("Go to artist\tCtrl+Shift+R", lambda: self.cmd_go_artist(entry))
            if entry.kind in ("track", "episode"):
                add("Go to album or podcast\tCtrl+Shift+M", lambda: self.cmd_go_album(entry))
            v = panel.view
            if v and v.editable and entry.playable_item:
                m.AppendSeparator()
                add("Remove from this playlist\tDelete", lambda: self.cmd_remove_from_playlist(panel))
                add("Move up\tCtrl+Shift+Up", lambda: self.cmd_move(panel, -1))
                add("Move down\tCtrl+Shift+Down", lambda: self.cmd_move(panel, 1))
            if entry.kind == "playlist" and self.owns(entry.obj):
                add("Edit name and description...", lambda: self.cmd_edit_playlist(entry.obj))
                add("Change cover image...", lambda: self.cmd_playlist_cover(entry.obj))
            add("Copy Spotify link\tCtrl+Shift+C", lambda: self.cmd_copy_link(entry))
            if entry.obj:
                add("Details\tAlt+Enter", lambda: self.cmd_details(entry))
        panel.list.PopupMenu(m)
        m.Destroy()

    def list_key(self, panel, event):
        key, mods = event.GetKeyCode(), event.GetModifiers()
        if key == wx.WXK_DELETE and mods == wx.MOD_NONE:
            self.cmd_remove_from_playlist(panel)
            return True
        if key in (wx.WXK_UP, wx.WXK_DOWN) and mods == (wx.MOD_CONTROL | wx.MOD_SHIFT):
            self.cmd_move(panel, -1 if key == wx.WXK_UP else 1)
            return True
        if key == ord("Z") and mods == wx.MOD_CONTROL:
            self.cmd_undo_remove()
            return True
        return False

    def cmd_back(self):
        lst = self.current_list()
        if lst:
            lst.back()

    def cmd_refresh(self):
        if self.book.GetSelection() == 0:
            self.poll()
        elif self.book.GetSelection() == 5:
            self.lyrics.reload()
        elif self.current_list():
            self.current_list().refresh()

    # ============================================================ views
    def open_view(self, entry):
        o, k = entry.obj or {}, entry.kind
        if k == "album":
            return View(f"Album {entry.name}", paged(lambda off: self.api.album_tracks(entry.id, off), album=o),
                        context_uri=entry.uri)
        if k == "artist":
            return self.artist_view(entry)
        if k == "playlist":
            return View(f"Playlist {entry.name}", paged(lambda off: self.api.playlist_items(entry.id, off), placeholders=True),
                        context_uri=entry.uri, playlist=o, editable=self.owns(o))
        if k == "show":
            return View(f"Podcast {entry.name}", paged(lambda off: self.api.show_episodes(entry.id, off)),
                        context_uri=entry.uri)
        if k == "audiobook":
            return View(f"Audiobook {entry.name}", paged(lambda off: self.api.audiobook_chapters(entry.id, off)),
                        context_uri=entry.uri)
        return View(entry.name, static([]))

    def owns(self, playlist):
        if not playlist or not self.me:
            return False
        return (playlist.get("owner") or {}).get("id") == self.me.get("id") or bool(playlist.get("collaborative"))

    def artist_view(self, entry):
        name, aid = entry.name, entry.id

        def albums(label, group):
            return section(label, lambda: View(f"{name}: {label}",
                                               paged(lambda off: self.api.artist_albums(aid, group, off))))
        rows = [
            section("Popular tracks", lambda: View(f"{name}: popular tracks", unique_songs(paged(
                lambda off: self.api.search(f'artist:"{name}"', ["track"], off).get("tracks"))))),
            albums("Albums", "album"),
            albums("Singles and EPs", "single"),
            albums("Appears on", "appears_on"),
            albums("Compilations", "compilation"),
        ]
        return View(f"Artist {name}", static(rows), context_uri=entry.uri)

    def library_root(self):
        uid = self.me["id"]

        def saved(label, kind, context=""):
            return section(label, lambda: View(label, paged(lambda off: self.api.saved(kind, off)), context_uri=context))

        def top(label, kind):
            def ranges():
                return View(label, static([
                    section(r_label, lambda r=r: View(f"{label}, {r_label.lower()}",
                                                      paged(lambda off: self.api.top(kind, r, off))))
                    for r_label, r in (("Last 4 weeks", "short_term"), ("Last 6 months", "medium_term"),
                                       ("Last year", "long_term"))]))
            return section(label, ranges)

        def followed(cursor):
            page = self.api.followed_artists(after=cursor or None) or {}
            items = [e for e in (entry_from(a) for a in page.get("items", [])) if e]
            nxt = (page.get("cursors") or {}).get("after") if page.get("next") else None
            return items, nxt, page.get("total")

        def new_releases():
            return View("New releases", static([
                section("From your artists", lambda: View("New from your artists", new_from_artists), "last two weeks"),
                section("From everybody", lambda: View("New from everybody", paged(
                    lambda off: self.api.search("tag:new", ["album"], off).get("albums"))), "last two weeks")]))

        def new_from_artists(_cursor):
            items = [e for e in (entry_from(a) for a in self.radio().new_albums()) if e]
            return items or [Entry("info", "No new albums by your artists in the last two weeks.")], None, None

        def mixes(_cursor):
            rows = []
            for seed in self.radio().mix_seeds(datetime.date.today()):
                by = names(seed.get("artists"))
                rows.append(section(f"{by} and more", lambda s=seed, by=by: View(f"Mix: {by} and more", lambda _c: (
                    [e for e in (entry_from(t) for t in self.radio().mix(s)) if e], None, None)), f"starts with {seed.get('name', '')}"))
            return rows, None, len(rows)

        def recent(_cursor):
            data = self.api.recently_played() or {}
            items = [e for e in (entry_from(x.get("track")) for x in data.get("items", [])) if e]
            return items, None, len(items)

        rows = [
            section("Playlists", lambda: View("Playlists", paged(lambda off: self.api.my_playlists(off)))),
            saved("Liked songs", "tracks", f"spotify:user:{uid}:collection"),
            saved("Albums", "albums"),
            section("Artists you follow", lambda: View("Artists you follow", followed)),
            saved("Podcasts", "shows"),
            saved("Saved episodes", "episodes"),
            saved("Audiobooks", "audiobooks"),
            top("Your top tracks", "tracks"),
            top("Your top artists", "artists"),
            section("Recently played", lambda: View("Recently played", recent)),
            section("Your mixes", lambda: View("Your mixes, new every day", mixes)),
            section("New releases", new_releases),
        ]
        return View("Library", static(rows))

    def fetch_queue(self, _cursor):
        q = self.api.queue() or {}
        rows = []
        cur = entry_from(q.get("currently_playing"))
        if cur:
            cur.name = "Now playing: " + cur.name
            rows.append(cur)
        rows.extend(e for e in (entry_from(x) for x in q.get("queue", [])) if e)
        return rows, None, len(rows)

    def fetch_devices(self, _cursor):
        rows = []
        for d in self.api.devices():
            name = d.get("name", "")
            if d.get("id") and d.get("id") == self.player.device_id:
                name += " (built into this app)"
            state = "active" if d.get("is_active") else ""
            if d.get("is_restricted"):
                state = (state + ", " if state else "") + "no remote control"
            vol = d.get("volume_percent")
            rows.append(Entry("device", name, [d.get("type", ""), state, f"volume {vol}" if vol is not None else ""],
                              id=d.get("id", ""), obj=d))
        return rows, None, len(rows)

    # ============================================================ search
    def search_soon(self, ms):
        if self._search_timer:
            self._search_timer.Stop()
        self._search_timer = wx.CallLater(ms, self.do_search, False)

    def search_query(self):
        """The words plus filters, in Spotify's search syntax."""
        q = self.query.GetValue().strip()
        year = self.search_year.GetValue().strip().replace(" ", "")
        if q and year and all(part.isdigit() and len(part) == 4 for part in year.split("-")) and year.count("-") <= 1:
            q = f"{q} year:{year}"
        genre = self.search_genre.GetValue().strip().replace('"', "")
        # Spotify knows genres for these only; anywhere else the filter finds nothing.
        if genre and SEARCH_TYPES[self.search_type.GetSelection()][1] in (None, "track", "artist"):
            q = f'{q} genre:"{genre}"'.strip()
        return q

    def open_link(self, text):
        """Opens what a pasted Spotify link points to. Returns False if it is not a link."""
        short = text.strip().lower().startswith(("https://spotify.link/", "spotify.link/"))
        if not short and not parse_link(text):
            return False

        def job():
            link = parse_link(self.api.resolve_short_link(text.strip()) if short else text)
            if not link:
                raise ValueError("That link does not point to anything Spotify can open here.")
            return entry_from(self.api.item(*link))

        def ok(entry):
            if entry is None:
                self.status("Spotify has nothing at that link.", speak=True)
                return
            if entry.playable_context:
                self.search_list.set_root(self.open_view(entry))
            else:
                self.search_list.set_root(View(f"Link: {entry.name}", static([entry])))
            self.search_list.list.SetFocus()
        self.status("Opening the link...")
        self.run(job, ok=ok)
        return True

    def do_search(self, focus_results=True):
        if not self.me or not self.search_query():
            if self.me and self.search_genre.GetValue().strip():
                self.status("Genre works for tracks and artists.", speak=True)
            return
        if self.open_link(self.query.GetValue()):
            return
        q = self.search_query()
        label, t = SEARCH_TYPES[self.search_type.GetSelection()]
        if t:
            view = View(f"{label} for {q}", paged(lambda off: self.api.search(q, [t], off).get(t + "s")))
        else:
            view = View(f"Results for {q}", lambda _c: self._search_everything(q))
        self.search_list.set_root(view)
        if focus_results:
            self.search_list.list.SetFocus()
        else:
            self.status(f"Searching {label.lower()} for {q}")

    def _search_everything(self, q):
        types = [t for _, t in SEARCH_TYPES if t]
        res = self.api.search(q, types, 0, limit=10)
        rows = []
        for label, t in SEARCH_TYPES[1:]:
            page = res.get(t + "s") or {}
            items = [e for e in (entry_from(x) for x in page.get("items", [])) if e][:3]
            rows.extend(items)
            total = page.get("total") or 0
            if total > len(items):
                rows.append(section(f"More {label.lower()} ({total})",
                                    lambda t=t, label=label: View(f"{label} for {q}", paged(
                                        lambda off: self.api.search(q, [t], off).get(t + "s"))),
                                    ))
        return rows, None, None

    # ========================================================= playlists
    def cmd_new_playlist(self, then=None):
        if not self.me:
            return
        dlg = dialogs.PlaylistDetailsDialog(self, "New playlist")
        ok = dlg.ShowModal() == wx.ID_OK
        values = dlg.values()
        dlg.Destroy()
        if not ok:
            return

        def done(pl):
            self.editable_playlists = None
            self.status(f"Created playlist {values['name']}.", speak=True)
            if then and pl:
                then(pl)
        self.run(self.api.create_playlist, values["name"], values["description"], values["public"],
                 values["collaborative"], ok=done)

    def _playlist_target(self, given=None):
        if given:
            return given
        e = self.current_entry()
        if e and e.kind == "playlist":
            return e.obj
        lst = self.current_list()
        if lst and lst.view and lst.view.playlist:
            return lst.view.playlist
        return None

    def cmd_edit_playlist(self, playlist=None):
        pl = self._playlist_target(playlist)
        if not pl or not self.owns(pl):
            self.status("Select one of your own playlists first.", speak=True)
            return
        dlg = dialogs.PlaylistDetailsDialog(self, "Edit playlist", pl.get("name", ""), pl.get("description") or "",
                                            pl.get("public"), pl.get("collaborative"))
        ok = dlg.ShowModal() == wx.ID_OK
        values = dlg.values()
        dlg.Destroy()
        if not ok:
            return

        def done(_):
            pl.update(values)
            self.editable_playlists = None
            self.status("Playlist updated.", speak=True)
        self.run(lambda: self.api.change_playlist(pl["id"], **values), ok=done)

    def cmd_playlist_cover(self, playlist=None):
        pl = self._playlist_target(playlist)
        if not pl or not self.owns(pl):
            self.status("Select one of your own playlists first.", speak=True)
            return
        dlg = wx.FileDialog(self, "Choose a cover picture", wildcard="Pictures (*.jpg;*.jpeg;*.png)|*.jpg;*.jpeg;*.png",
                            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST)
        ok = dlg.ShowModal() == wx.ID_OK
        path = dlg.GetPath()
        dlg.Destroy()
        if not ok:
            return
        data = jpeg_for_cover(path)
        if data is None:
            self.status("Could not read that picture.", speak=True)
            return
        self.run(self.api.upload_playlist_cover, pl["id"], data,
                 ok=lambda _: self.status("Cover uploaded. Spotify may take a minute to show it.", speak=True))

    def cmd_remove_from_playlist(self, panel):
        v = panel.view if panel else None
        e = panel.selected() if panel else None
        i = panel.selected_index() if panel else -1
        if not (v and v.editable and e and e.playable_item):
            self.status("Only songs in your own playlists can be removed.", speak=True)
            return
        pid = v.playlist["id"]
        copies = sum(1 for x in v.entries if x.uri == e.uri)

        def done(res):
            if res and res.get("snapshot_id"):
                v.playlist["snapshot_id"] = res["snapshot_id"]
            if panel.view is v:
                for j in range(len(v.entries) - 1, -1, -1):
                    if v.entries[j].uri == e.uri:
                        panel.remove_row(j)
            self.undo = (panel, v, pid, e, i, copies)
            extra = f" ({copies} copies)" if copies > 1 else ""
            self.status(f"Removed {e.name}{extra}. Ctrl+Z puts it back.", speak=True)
        self.run(self.api.remove_from_playlist, pid, [e.uri], v.playlist.get("snapshot_id"), ok=done)

    def cmd_undo_remove(self):
        if not self.undo:
            self.status("Nothing to undo.", speak=True)
            return
        panel, v, pid, e, i, _copies = self.undo
        self.undo = None

        def done(res):
            if res and res.get("snapshot_id"):
                v.playlist["snapshot_id"] = res["snapshot_id"]
            if panel.view is v:
                for _ in range(_copies):
                    panel.insert_row(min(i, len(v.entries)), e)
            note = f" ({_copies} copies, together at its old place)" if _copies > 1 else ""
            self.status(f"Put {e.name} back{note}.", speak=True)
        self.run(self.api.add_to_playlist, pid, [e.uri] * _copies, i, ok=done)

    def cmd_move(self, panel, direction):
        v = panel.view if panel else None
        i = panel.selected_index() if panel else -1
        if not (v and v.editable) or not (0 <= i < len(v.entries)):
            return
        j = i + direction
        if j < 0 or j >= len(v.entries):
            return
        insert_before = j if direction < 0 else j + 1

        def done(res):
            if res and res.get("snapshot_id"):
                v.playlist["snapshot_id"] = res["snapshot_id"]
            if panel.view is v:
                panel.move_row(i, j)
            speech.speak(f"Moved to position {j + 1}")
        self.run(self.api.reorder_playlist, v.playlist["id"], i, insert_before, 1, v.playlist.get("snapshot_id"), ok=done)

    # ============================================================== radio
    def radio(self):
        if self._radio is None or self._radio.api is not self.api:
            self._radio = Radio(self.api)
        return self._radio

    def cmd_start_radio(self, entry):
        if entry is None or entry.kind != "track" or not entry.obj:
            self.status("Pick a song to start radio from.", speak=True)
            return
        seed = entry.obj
        name = self.session["name"] if self.session else ""
        self.status(f"Finding music like {entry.name}...", speak=True)

        def job():
            tracks, reason = self.radio().batch(seed, context_name=name, size=25)
            if not tracks:
                raise ValueError("Could not find similar songs this time.")
            self._play(uris=[seed["uri"]] + [t["uri"] for t in tracks])
            return tracks, reason

        def ok(res):
            tracks, reason = res
            self.session = {"total": len(tracks) + 1, "played": set(), "name": name or entry.name,
                            "last": tracks[-1]["uri"]}
            self.status(f"Radio from {entry.name}: {len(tracks)} songs, based on {reason}.", speak=True)
            self.poll_later(500)
        self.announce_next = False
        self.run(job, ok=ok)

    def maybe_extend_radio(self, state, item):
        """When what Blinkify started is on its last song, queue similar music."""
        s = self.session
        if not (self.config["autoplay"] and s and s.get("total") and state and item) or self._radio_busy:
            return
        if not state.get("is_playing") or state.get("repeat_state", "off") != "off" or item.get("type") != "track":
            return
        # As soon as the last song starts (skipping fast never reaches its end).
        at_last = (not state.get("shuffle_state") and s.get("last") == item.get("uri")) or len(s["played"]) >= s["total"]
        if not at_last or s.get("extended_for") == item.get("uri"):
            return
        s["extended_for"] = item.get("uri")
        self._radio_busy = True
        name = s.get("name", "")
        played = set(s["played"])

        def job():
            tracks, reason = self.radio().batch(item, context_name=name, size=15, exclude=played)
            for t in tracks:
                self.api.add_to_queue(t["uri"])
            return tracks, reason

        def ok(res):
            self._radio_busy = False
            tracks, reason = res
            if tracks:
                self.session = {"total": len(tracks), "played": set(), "name": name, "last": tracks[-1]["uri"]}
                self.status(f"Radio: queued {len(tracks)} similar songs, based on {reason}.")

        def fail(_e):
            self._radio_busy = False
            return False
        self.run(job, ok=ok, fail=fail)

    # ============================================================ updates
    def check_updates(self, quiet=True):
        if not quiet:
            self.status("Checking for updates...", speak=True)

        def ok(info):
            if info is None:
                if not quiet:
                    self.status(f"Blinkify {__version__} is the newest version.", speak=True)
                return
            notes = info["notes"] or "No release notes."
            dlg = wx.MessageDialog(self, f"Blinkify {info['version']} is available. You have {__version__}.\n\n"
                                   f"{notes}\n\nDownload and install it now? Blinkify restarts by itself.",
                                   "Update available", wx.YES_NO | wx.YES_DEFAULT | wx.ICON_INFORMATION)
            yes = dlg.ShowModal() == wx.ID_YES
            dlg.Destroy()
            if yes:
                self.install_update(info)

        def fail(err):
            if quiet:
                return True
            self.status(f"Could not check for updates: {err}", speak=True)
            return True
        self.run(updater.check, ok=ok, fail=fail)

    def install_update(self, info):
        self.status("Downloading the update...", speak=True)
        last = [-10]

        def progress(pct):
            if pct >= last[0] + 10:
                last[0] = pct
                wx.CallAfter(self.SetStatusText, f"Downloading the update, {pct} percent")

        def ok(src):
            self.status("Update downloaded. Blinkify restarts now.", speak=True)
            updater.apply_and_restart(src)
            wx.CallLater(800, self.Close)

        def fail(err):
            self.status(f"Update failed: {err}", speak=True)
            return True
        self.run(updater.download_and_stage, info, progress, ok=ok, fail=fail)

    # ======================================================= settings etc
    def show_settings(self):
        dlg = dialogs.SettingsDialog(self, self.config)
        ok = dlg.ShowModal() == wx.ID_OK
        values = dlg.values()
        dlg.Destroy()
        if not ok:
            return
        changed_id = values["client_id"] != self.config["client_id"]
        self.config.update(**values)
        speech.enabled = values["speech"]
        self.register_media_keys()
        self.configure_player()
        if values["start_local_player"] and self.me and not self.player.running:
            self.start_player()
        if changed_id and values["client_id"]:
            self.sign_in_again()

    def register_media_keys(self):
        for hid in self.hotkeys:
            self.UnregisterHotKey(hid)
        self.hotkeys = []
        if not self.config["media_keys"]:
            return
        failed = []
        for n, (vk, method) in enumerate(MEDIA_KEYS):
            hid = 0xB100 + n
            if self.RegisterHotKey(hid, 0, vk):
                self.hotkeys.append(hid)
                self.Bind(wx.EVT_HOTKEY, lambda e, m=method: getattr(self, m)(), id=hid)
            else:
                failed.append(method)
        if failed:
            self.SetStatusText("Another app is using some media keys; Blinkify's own shortcuts still work.")

    def on_close(self, event):
        self.closing = True
        self.auth.cancel()
        self.timer.Stop()
        for hid in self.hotkeys:
            self.UnregisterHotKey(hid)
        self.player.shutdown()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.Destroy()


def jpeg_for_cover(path):
    """Spotify wants a JPEG under 256 KB. Scale and recompress until it fits."""
    img = wx.Image(path)
    if not img.IsOk():
        return None
    side = 640
    if max(img.GetWidth(), img.GetHeight()) > side:
        scale = side / max(img.GetWidth(), img.GetHeight())
        img = img.Scale(max(1, int(img.GetWidth() * scale)), max(1, int(img.GetHeight() * scale)), wx.IMAGE_QUALITY_HIGH)
    for quality in (90, 80, 70, 60, 50, 40):
        img.SetOption(wx.IMAGE_OPTION_QUALITY, str(quality))
        buf = io.BytesIO()
        img.SaveFile(buf, wx.BITMAP_TYPE_JPEG)
        data = buf.getvalue()
        if len(data) * 4 / 3 < 256 * 1024:
            return data
    return None


def main():
    import sys
    args = sys.argv[1:]
    if len(args) >= 4 and args[0] == "--finish-update":
        updater.finish_update(args[1], args[2], args[3], exe=args[4] if len(args) > 4 else None)
        return
    updater.cleanup()
    app = wx.App(False)
    app.SetAppName(APP_NAME)
    frame = MainFrame(Config())
    frame.Show()
    app.MainLoop()
