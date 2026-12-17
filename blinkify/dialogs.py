"""Small dialogs. Every field has a visible label the screen reader reads."""

import webbrowser

import wx

from blinkify.auth import REDIRECT_URI

DASHBOARD = "https://developer.spotify.com/dashboard"

SETUP_TEXT = (
    "Blinkify talks to Spotify through your own free developer app. You set it up once.\n\n"
    "1. Open the Spotify developer dashboard (button below) and sign in.\n"
    "2. Create an app. Any name works. Under APIs used, tick Web API and Web Playback SDK.\n"
    f"3. Add this redirect URI exactly: {REDIRECT_URI}\n"
    "4. Save, open the app's settings and copy its Client ID into the field below.\n\n"
    "Spotify only lets Premium accounts control playback through apps like this one."
)


class SetupDialog(wx.Dialog):
    def __init__(self, parent, client_id=""):
        super().__init__(parent, title="Connect Blinkify to Spotify")
        s = wx.BoxSizer(wx.VERTICAL)
        info = wx.TextCtrl(self, value=SETUP_TEXT, size=(560, 200),
                           style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        info.SetName("Setup steps")
        s.Add(wx.StaticText(self, label="Setup steps"), 0, wx.LEFT | wx.TOP, 8)
        s.Add(info, 0, wx.EXPAND | wx.ALL, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        open_btn = wx.Button(self, label="&Open developer dashboard")
        copy_btn = wx.Button(self, label="&Copy redirect URI")
        row.Add(open_btn, 0, wx.RIGHT, 8)
        row.Add(copy_btn, 0)
        s.Add(row, 0, wx.LEFT | wx.RIGHT, 8)
        s.Add(wx.StaticText(self, label="Client &ID:"), 0, wx.LEFT | wx.TOP, 8)
        self.client_id = wx.TextCtrl(self, value=client_id)
        s.Add(self.client_id, 0, wx.EXPAND | wx.ALL, 8)
        s.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizerAndFit(s)
        open_btn.Bind(wx.EVT_BUTTON, lambda e: webbrowser.open(DASHBOARD))
        copy_btn.Bind(wx.EVT_BUTTON, self._copy)
        self.Bind(wx.EVT_BUTTON, self._ok, id=wx.ID_OK)
        info.SetFocus()  # the screen reader starts by reading the steps

    def _copy(self, _event):
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(REDIRECT_URI))
            wx.TheClipboard.Close()
            wx.MessageBox("Redirect URI copied.", "Blinkify", parent=self)

    def _ok(self, event):
        value = self.client_id.GetValue().strip()
        if len(value) != 32 or not value.isalnum():
            wx.MessageBox("A Client ID is 32 letters and digits. Please check it.", "Blinkify",
                          wx.ICON_WARNING, parent=self)
            self.client_id.SetFocus()
            return
        event.Skip()

    @property
    def value(self):
        return self.client_id.GetValue().strip()


class SettingsDialog(wx.Dialog):
    def __init__(self, parent, config):
        super().__init__(parent, title="Settings")
        s = wx.BoxSizer(wx.VERTICAL)
        self.player = wx.CheckBox(self, label="Start the built-in &player when Blinkify opens")
        self.player.SetValue(config["start_local_player"])
        self.media = wx.CheckBox(self, label="Use the &media keys on the keyboard (works in other apps too)")
        self.media.SetValue(config["media_keys"])
        self.speech = wx.CheckBox(self, label="&Speak confirmations through the screen reader")
        self.speech.SetValue(config["speech"])
        self.updates = wx.CheckBox(self, label="Check for &updates when Blinkify starts")
        self.updates.SetValue(config["check_updates"])
        self.smooth = wx.CheckBox(self, label="Fade s&moothly on pause, resume, seek and skip (built-in player)")
        self.smooth.SetValue(config["smooth_controls"])
        self.autoplay = wx.CheckBox(self, label="When an album or playlist ends, keep playing similar music (Blinkify &Radio)")
        self.autoplay.SetValue(config["autoplay"])
        for c in (self.player, self.media, self.speech, self.updates, self.smooth, self.autoplay):
            s.Add(c, 0, wx.ALL, 6)
        grid = wx.FlexGridSizer(3, 2, 6, 6)
        grid.Add(wx.StaticText(self, label="&Fade between tracks in seconds, 0 for off (built-in player):"), 0,
                 wx.ALIGN_CENTER_VERTICAL)
        self.fade = wx.SpinCtrl(self, min=0, max=12, initial=int(config["fade_seconds"]))
        grid.Add(self.fade)
        grid.Add(wx.StaticText(self, label="Seek step in s&econds:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.seek = wx.SpinCtrl(self, min=1, max=120, initial=int(config["seek_seconds"]))
        grid.Add(self.seek)
        grid.Add(wx.StaticText(self, label="&Volume step in percent:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.vol = wx.SpinCtrl(self, min=1, max=50, initial=int(config["volume_step"]))
        grid.Add(self.vol)
        s.Add(grid, 0, wx.ALL, 6)
        s.Add(wx.StaticText(self, label="Spotify Client &ID:"), 0, wx.LEFT | wx.TOP, 6)
        self.client_id = wx.TextCtrl(self, value=config["client_id"])
        s.Add(self.client_id, 0, wx.EXPAND | wx.ALL, 6)
        s.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizerAndFit(s)

    def values(self):
        return {
            "start_local_player": self.player.GetValue(),
            "media_keys": self.media.GetValue(),
            "speech": self.speech.GetValue(),
            "check_updates": self.updates.GetValue(),
            "smooth_controls": self.smooth.GetValue(),
            "autoplay": self.autoplay.GetValue(),
            "fade_seconds": self.fade.GetValue(),
            "seek_seconds": self.seek.GetValue(),
            "volume_step": self.vol.GetValue(),
            "client_id": self.client_id.GetValue().strip(),
        }


class PlaylistDetailsDialog(wx.Dialog):
    def __init__(self, parent, title, name="", description="", public=False, collaborative=False):
        super().__init__(parent, title=title)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label="&Name:"), 0, wx.LEFT | wx.TOP, 6)
        self.name = wx.TextCtrl(self, value=name, size=(400, -1))
        s.Add(self.name, 0, wx.EXPAND | wx.ALL, 6)
        s.Add(wx.StaticText(self, label="&Description:"), 0, wx.LEFT, 6)
        self.description = wx.TextCtrl(self, value=description, style=wx.TE_MULTILINE, size=(400, 80))
        s.Add(self.description, 0, wx.EXPAND | wx.ALL, 6)
        self.public = wx.CheckBox(self, label="&Public (shown on your profile)")
        self.public.SetValue(bool(public))
        self.collab = wx.CheckBox(self, label="&Collaborative (friends can add songs; needs private)")
        self.collab.SetValue(bool(collaborative))
        s.Add(self.public, 0, wx.ALL, 6)
        s.Add(self.collab, 0, wx.ALL, 6)
        s.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizerAndFit(s)
        self.public.Bind(wx.EVT_CHECKBOX, lambda e: self.collab.SetValue(False) if self.public.GetValue() else None)
        self.collab.Bind(wx.EVT_CHECKBOX, lambda e: self.public.SetValue(False) if self.collab.GetValue() else None)
        self.Bind(wx.EVT_BUTTON, self._ok, id=wx.ID_OK)
        self.name.SetFocus()

    def _ok(self, event):
        if not self.name.GetValue().strip():
            wx.MessageBox("The playlist needs a name.", "Blinkify", wx.ICON_WARNING, parent=self)
            self.name.SetFocus()
            return
        event.Skip()

    def values(self):
        return {
            "name": self.name.GetValue().strip(),
            "description": self.description.GetValue().strip(),
            "public": self.public.GetValue(),
            "collaborative": self.collab.GetValue(),
        }


class TextDialog(wx.Dialog):
    """Read-only text the user can arrow through, for help and details."""

    def __init__(self, parent, title, text):
        super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        s = wx.BoxSizer(wx.VERTICAL)
        box = wx.TextCtrl(self, value=text, size=(620, 420), style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        box.SetName(title)
        s.Add(box, 1, wx.EXPAND | wx.ALL, 6)
        s.Add(self.CreateButtonSizer(wx.CLOSE), 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizerAndFit(s)
        self.SetEscapeId(wx.ID_CLOSE)
        self.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CLOSE), id=wx.ID_CLOSE)
        box.SetFocus()


def choose(parent, title, prompt, labels):
    """Returns the chosen index or None."""
    if not labels:
        return None
    dlg = wx.SingleChoiceDialog(parent, prompt, title, labels)
    try:
        return dlg.GetSelection() if dlg.ShowModal() == wx.ID_OK else None
    finally:
        dlg.Destroy()


def ask_text(parent, title, prompt, value=""):
    dlg = wx.TextEntryDialog(parent, prompt, title, value)
    try:
        return dlg.GetValue().strip() if dlg.ShowModal() == wx.ID_OK else None
    finally:
        dlg.Destroy()


def parse_time(text):
    """'1:23', '83', '1:02:03' -> milliseconds, or None."""
    try:
        parts = [float(p) for p in text.strip().split(":")]
    except ValueError:
        return None
    if not parts or len(parts) > 3 or any(p < 0 for p in parts):
        return None
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return int(secs * 1000)
