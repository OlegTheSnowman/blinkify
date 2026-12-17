"""The Now Playing tab: what is playing and the controls for it."""

import wx

from blinkify.models import entry_from, fmt_ms, names

REPEAT_STATES = ["off", "context", "track"]
REPEAT_LABELS = ["Off", "Repeat all", "Repeat one"]


class NowPlaying(wx.Panel):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.state = None
        self._info_key = None
        s = wx.BoxSizer(wx.VERTICAL)

        s.Add(wx.StaticText(self, label="Now playing"), 0, wx.LEFT | wx.TOP, 6)
        self.info = wx.TextCtrl(self, size=(-1, 130), style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        self.info.SetName("Now playing")
        s.Add(self.info, 0, wx.EXPAND | wx.ALL, 6)

        row = wx.BoxSizer(wx.HORIZONTAL)
        # These buttons have no Alt letters: the window-wide shortcuts in the
        # Playback menu (Ctrl+P and so on) already reach them from anywhere.
        self.prev_btn = wx.Button(self, label="Previous")
        self.back_btn = wx.Button(self, label="Seek back")
        self.play_btn = wx.Button(self, label="Play")
        self.fwd_btn = wx.Button(self, label="Seek forward")
        self.next_btn = wx.Button(self, label="Next")
        for b in (self.prev_btn, self.back_btn, self.play_btn, self.fwd_btn, self.next_btn):
            row.Add(b, 0, wx.RIGHT, 4)
        s.Add(row, 0, wx.ALL, 6)

        grid = wx.FlexGridSizer(4, 2, 6, 8)
        grid.AddGrowableCol(1)
        grid.Add(wx.StaticText(self, label="Posi&tion"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.position = wx.Slider(self, minValue=0, maxValue=1, style=wx.SL_HORIZONTAL)
        self.position.SetName("Position in seconds")
        self.position.SetLineSize(5)
        self.position.SetPageSize(30)
        grid.Add(self.position, 1, wx.EXPAND)
        grid.Add(wx.StaticText(self, label="Vol&ume"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.volume = wx.Slider(self, minValue=0, maxValue=100, style=wx.SL_HORIZONTAL)
        self.volume.SetName("Volume")
        self.volume.SetLineSize(5)
        self.volume.SetPageSize(10)
        grid.Add(self.volume, 1, wx.EXPAND)
        grid.Add(wx.StaticText(self, label="&Repeat"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.repeat = wx.Choice(self, choices=REPEAT_LABELS)
        self.repeat.SetName("Repeat")
        self.repeat.SetSelection(0)
        grid.Add(self.repeat)
        grid.AddSpacer(0)
        self.shuffle = wx.CheckBox(self, label="&Shuffle")
        grid.Add(self.shuffle)
        s.Add(grid, 0, wx.EXPAND | wx.ALL, 6)

        row2 = wx.BoxSizer(wx.HORIZONTAL)
        self.like_btn = wx.Button(self, label="Save to library")
        self.add_btn = wx.Button(self, label="Add to playlist...")
        self.album_btn = wx.Button(self, label="Go to album")
        self.artist_btn = wx.Button(self, label="Go to artist")
        for b in (self.like_btn, self.add_btn, self.album_btn, self.artist_btn):
            row2.Add(b, 0, wx.RIGHT, 4)
        s.Add(row2, 0, wx.ALL, 6)
        self.SetSizer(s)

        self.prev_btn.Bind(wx.EVT_BUTTON, lambda e: app.cmd_previous())
        self.back_btn.Bind(wx.EVT_BUTTON, lambda e: app.cmd_seek_relative(-1))
        self.play_btn.Bind(wx.EVT_BUTTON, lambda e: app.cmd_play_pause())
        self.fwd_btn.Bind(wx.EVT_BUTTON, lambda e: app.cmd_seek_relative(1))
        self.next_btn.Bind(wx.EVT_BUTTON, lambda e: app.cmd_next())
        self.like_btn.Bind(wx.EVT_BUTTON, lambda e: app.cmd_toggle_save(self.current_entry()))
        self.add_btn.Bind(wx.EVT_BUTTON, lambda e: app.cmd_add_to_playlist(self.current_entry()))
        self.album_btn.Bind(wx.EVT_BUTTON, lambda e: app.cmd_go_album(self.current_entry()))
        self.artist_btn.Bind(wx.EVT_BUTTON, lambda e: app.cmd_go_artist(self.current_entry()))
        self.shuffle.Bind(wx.EVT_CHECKBOX, lambda e: app.cmd_shuffle(self.shuffle.GetValue()))
        self.repeat.Bind(wx.EVT_CHOICE, lambda e: app.cmd_repeat(REPEAT_STATES[self.repeat.GetSelection()]))
        # Sliders send an event per key press; wait until the user stops moving them.
        self._vol_timer = wx.CallLater(150, self._send_volume)
        self._vol_timer.Stop()
        self._pos_timer = wx.CallLater(450, self._send_position)
        self._pos_timer.Stop()
        self.volume.Bind(wx.EVT_SLIDER, lambda e: self._vol_timer.Start(150))
        self.position.Bind(wx.EVT_SLIDER, lambda e: self._pos_timer.Start(450))
        self.update(None)

    # -- helpers ----------------------------------------------------------
    def item(self):
        return (self.state or {}).get("item")

    def current_entry(self):
        return entry_from(self.item()) if self.item() else None

    def _send_volume(self):
        self.app.cmd_volume(self.volume.GetValue())

    def _send_position(self):
        self.app.cmd_seek(self.position.GetValue() * 1000)

    def busy(self):
        """True while the user is moving a slider, so polling must not move it back."""
        return self._vol_timer.IsRunning() or self._pos_timer.IsRunning()

    # -- refresh from /me/player ------------------------------------------
    def update(self, state):
        self.state = state
        item = self.item()
        device = (state or {}).get("device") or {}
        playing = bool(state and state.get("is_playing"))
        self.play_btn.SetLabel("Pause" if playing else "Play")
        has_item = item is not None
        for b in (self.like_btn, self.add_btn, self.album_btn, self.artist_btn):
            b.Enable(has_item)
        if not self.busy():
            if has_item:
                dur = int(item.get("duration_ms") or 0) // 1000
                if self.position.GetMax() != max(dur, 1):
                    self.position.SetRange(0, max(dur, 1))
                if not self.position.HasFocus():
                    self.position.SetValue(min(int(state.get("progress_ms") or 0) // 1000, max(dur, 1)))
            vol = device.get("volume_percent")
            if vol is not None and not self.volume.HasFocus():
                self.volume.SetValue(int(vol))
            self.volume.Enable(bool(device) and device.get("supports_volume", True))
        if state:
            self.shuffle.SetValue(bool(state.get("shuffle_state")))
            rep = state.get("repeat_state", "off")
            if rep in REPEAT_STATES:
                self.repeat.SetSelection(REPEAT_STATES.index(rep))
        self._update_info(state, item, device, playing)

    def _update_info(self, state, item, device, playing):
        if not state:
            lines = ["Nothing is playing.", "Pick something in Search or Library, or a device in Devices."]
            key = ("none",)
        elif not item:
            lines = [f"{'Playing' if playing else 'Paused'} on {device.get('name', 'unknown device')}.",
                     "Spotify did not say what is playing (it may be an ad or a private session)."]
            key = ("noitem", playing, device.get("id"))
        else:
            if item.get("type") == "episode":
                by = (item.get("show") or {}).get("name", "")
                where = "Podcast episode"
            else:
                by = names(item.get("artists"))
                where = "Album: " + (item.get("album") or {}).get("name", "")
            ctx = (state.get("context") or {}).get("type", "")
            lines = [
                item.get("name", ""),
                f"By {by}" if by else "",
                where,
                f"{'Playing' if playing else 'Paused'}, {fmt_ms(state.get('progress_ms'))} of {fmt_ms(item.get('duration_ms'))}",
                f"Device: {device.get('name', 'none')}, volume {device.get('volume_percent', '?')} percent",
                f"Shuffle {'on' if state.get('shuffle_state') else 'off'}, repeat {state.get('repeat_state', 'off')}"
                + (f", playing from {ctx}" if ctx else ""),
            ]
            key = (item.get("uri"), playing, device.get("id"), device.get("volume_percent"),
                   state.get("shuffle_state"), state.get("repeat_state"))
        # Rewrite the text only when something besides the clock changed, or when
        # the user is not reading it, so NVDA is not interrupted every second.
        if key != self._info_key or not self.info.HasFocus():
            self._info_key = key
            text = "\n".join(x for x in lines if x)
            if text != self.info.GetValue():
                self.info.SetValue(text)

    def set_saved(self, saved):
        self.like_btn.SetLabel("Remove from library" if saved else "Save to library")
