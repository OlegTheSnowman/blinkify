"""The Lyrics tab: the words of the playing song, or of one picked from a list."""

import bisect

import wx

from blinkify import lyrics, speech
from blinkify.models import entry_from, names

MIN_FONT, MAX_FONT = 8, 48
CACHE_SIZE = 50


def same_track(a, b):
    """Spotify may play a stand-in for a track that is not available in the
    user's country; the original is then under linked_from."""
    def uris(t):
        return {t.get("uri"), (t.get("linked_from") or {}).get("uri")} - {None}
    return bool(a and b and uris(a) & uris(b))


class LyricsView(wx.Panel):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.find = lyrics.find
        self.track = None      # the song shown
        self.follow = True     # show whatever plays; False while a picked song is shown
        self.found = None      # its Lyrics
        self.starts = []       # position of each line in the text field
        self.cache = {}
        self._request = 0
        s = wx.BoxSizer(wx.VERTICAL)
        # The heading must stay right before the field, so NVDA names the field by it.
        self.heading = wx.StaticText(self, label="Lyrics", style=wx.ST_NO_AUTORESIZE | wx.ST_ELLIPSIZE_END)
        self.text = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2 | wx.TE_NOHIDESEL
                                | wx.TE_PROCESS_ENTER)
        s.Add(self.heading, 0, wx.EXPAND | wx.LEFT | wx.TOP | wx.RIGHT, 6)
        s.Add(self.text, 1, wx.EXPAND | wx.ALL, 6)
        self.SetSizer(s)
        self.set_font(int(app.config["lyrics_font_size"]))
        self.text.Bind(wx.EVT_KEY_DOWN, self._on_key)
        self._show_message("Nothing is playing.")

    # -- which song -------------------------------------------------------
    def current_entry(self):
        return entry_from(self.track) if self.track else None

    def shown(self):
        """The tab came to the front."""
        if self.follow:
            self._load(self.app.now.item(), read=True)

    def show_playing(self):
        self.follow = True
        item = self.app.now.item()
        if self.found and self.found.lines and same_track(item, self.track):
            self._to_line(self.found.line_at(self.app.position_ms()) if self.found.times else 0)
        else:
            self._load(item, read=True)

    def show_track(self, track):
        self.follow = same_track(track, self.app.now.item())
        if self.follow:
            self.show_playing()
        else:
            self._load(track, read=True)

    def song_changed(self, item, announced):
        """Another song started. Only a visible tab asks the lyrics servers."""
        if not (self.follow and self.app.book.GetCurrentPage() is self):
            return
        if item and not announced and self.text.HasFocus():
            speech.speak(self.app.describe_item(item))
        self._load(item)

    def reload(self):
        if self.track:
            self.cache.pop(self.track.get("uri"), None)
        track, self.track = self.track, None
        self._load(self.app.now.item() if self.follow else track, read=True)

    # -- loading ----------------------------------------------------------
    def _load(self, track, read=False):
        if track and self.track and track.get("uri") == self.track.get("uri"):
            return
        self._request += 1
        self.track, self.found = track, None
        if not track:
            self.heading.SetLabel("Lyrics")
            self._show_message("Nothing is playing.")
            return
        by = names(track.get("artists"))
        self.heading.SetLabel(f"Lyrics, {track.get('name', '')}{' by ' + by if by else ''}".replace("&", "&&"))
        if track.get("type") != "track":
            self._show_message("Only songs have lyrics.")
            return
        uri, request = track.get("uri"), self._request
        if uri in self.cache:
            self._got(self.cache[uri], read)
            return
        self._show_message("Looking for the lyrics...")

        def ok(found):
            while len(self.cache) >= CACHE_SIZE:
                self.cache.pop(next(iter(self.cache)))
            self.cache[uri] = found
            if request == self._request:
                self._got(found, read)

        def fail(err):
            if request == self._request:
                known = isinstance(err, lyrics.LyricsError)
                self._show_message(str(err) if known else "Could not load the lyrics. Press F5 to try again.",
                                   say=True)
            return True
        self.app.run(self.find, track, ok=ok, fail=fail)

    def _got(self, found, read):
        if found is None:
            self._show_message("No lyrics found for this song.", say=True)
            return
        if found.instrumental:
            self._show_message("Instrumental, no lyrics.", say=True)
            return
        self.found = found
        self.starts, at = [], 0
        for line in found.lines:
            self.starts.append(at)
            at += len(line.encode("utf-16-le")) // 2 + 1   # the field counts UTF-16 units
        self.text.SetValue("\n".join(found.lines))
        playing = found.times and same_track(self.track, self.app.now.item())
        line = found.line_at(self.app.position_ms()) if playing else 0
        self._to_line(line)
        self.app.SetStatusText(f"Lyrics from {found.source}" + (", Enter plays from a line." if found.times else "."))
        if read and self.text.HasFocus():
            speech.speak(found.lines[line])

    def _show_message(self, text, say=False):
        self.found, self.starts = None, []
        self.text.SetValue(text)
        if say and self.text.HasFocus():
            speech.speak(text, interrupt=False)

    # -- lines ------------------------------------------------------------
    def _to_line(self, i):
        self.text.SetInsertionPoint(self.starts[i])
        self.text.ShowPosition(self.starts[i])

    def _on_key(self, event):
        key, mods = event.GetKeyCode(), event.GetModifiers()
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and mods == wx.MOD_NONE:
            self.play_line()
        elif mods == wx.MOD_CONTROL and key in (ord("="), wx.WXK_NUMPAD_ADD):
            self.change_font(2)
        elif mods == wx.MOD_CONTROL and key in (ord("-"), wx.WXK_NUMPAD_SUBTRACT):
            self.change_font(-2)
        else:
            event.Skip()

    def play_line(self):
        """Jumps the song to the line the cursor is on."""
        if not self.found:
            return
        if not same_track(self.track, self.app.now.item()):
            self.app.status("This song is not playing. Ctrl+Enter plays it.", speak=True)
        elif not self.found.times:
            self.app.status("These lyrics have no times, so Blinkify cannot jump to a line.", speak=True)
        else:
            i = max(0, bisect.bisect_right(self.starts, self.text.GetInsertionPoint()) - 1)
            self.app.cmd_seek(self.found.times[i], say=self.found.lines[i] or None)

    # -- text size --------------------------------------------------------
    def set_font(self, size):
        font = self.text.GetFont()
        font.SetPointSize(max(MIN_FONT, min(MAX_FONT, size)))
        self.text.SetFont(font)

    def change_font(self, step):
        self.set_font(self.text.GetFont().GetPointSize() + step)
        size = self.text.GetFont().GetPointSize()
        self.app.config["lyrics_font_size"] = size
        self.app.status(f"Text size {size}", speak=True)
