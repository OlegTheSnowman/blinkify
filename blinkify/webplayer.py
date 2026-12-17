"""The hidden playback device.

Spotify's official Web Playback SDK runs in a WebView2 control inside a frame
that is never shown. It registers a Spotify Connect device named "Blinkify",
so audio plays inside this app without the Spotify client or a browser tab.
All controls stay native; the page only produces sound and reports events.

The page is served from a loopback server with a random secret path, and it
fetches the current access token from that server whenever the SDK asks.
"""

import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from blinkify.config import DATA_DIR

# Must be set before the first WebView2 is created.
os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--autoplay-policy=no-user-gesture-required")
os.environ.setdefault("WEBVIEW2_USER_DATA_FOLDER", os.path.join(DATA_DIR, "WebView2"))

import wx  # noqa: E402
import wx.html2 as html2  # noqa: E402

DEVICE_NAME = "Blinkify"

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Blinkify player</title></head>
<body>
<script>
const post = m => { try { window.blinkify.postMessage(JSON.stringify(m)); } catch (e) {} };
window.onerror = m => post({type: 'error', kind: 'script', message: String(m)});
window.onSpotifyWebPlaybackSDKReady = () => {
  const player = new Spotify.Player({
    name: %(name)s,
    volume: 1.0,
    getOAuthToken: async cb => {
      try {
        const r = await fetch('/%(secret)s/token', {cache: 'no-store'});
        if (!r.ok) { post({type: 'error', kind: 'token', message: await r.text()}); return; }
        cb(await r.text());
      } catch (e) { post({type: 'error', kind: 'token', message: String(e)}); }
    }
  });
  player.addListener('ready', ({device_id}) => post({type: 'ready', device_id}));
  player.addListener('not_ready', ({device_id}) => post({type: 'not_ready', device_id}));
  for (const k of ['initialization_error', 'authentication_error', 'account_error', 'playback_error'])
    player.addListener(k, ({message}) => post({type: 'error', kind: k, message}));
  player.addListener('autoplay_failed', () => post({type: 'error', kind: 'autoplay_failed', message: 'The browser blocked autoplay.'}));
  player.addListener('player_state_changed', s => post({type: 'state', active: !!s, paused: s ? s.paused : null}));
  player.connect().then(ok => post({type: 'connect', ok}));
  window.blinkifyPlayer = player;
};
</script>
<script src="https://sdk.scdn.co/spotify-player.js"
        onerror="post({type: 'error', kind: 'sdk_load', message: 'Could not load the Spotify player script. Check the internet connection.'})"></script>
</body></html>
"""


class WebPlayer:
    """Owns the hidden frame, the WebView and the loopback server.

    on_event(dict) is called on the UI thread for every message from the page.
    """

    def __init__(self, auth, on_event):
        self.auth = auth
        self.on_event = on_event
        self.device_id = None
        self.frame = None
        self.view = None
        self._secret = secrets.token_urlsafe(24)
        self._server = None

    @staticmethod
    def available():
        try:
            return html2.WebView.IsBackendAvailable(html2.WebViewBackendEdge)
        except Exception:
            return False

    def _start_server(self):
        secret = self._secret
        auth = self.auth
        page = (PAGE % {"name": json.dumps(DEVICE_NAME), "secret": secret}).encode("utf-8")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == f"/{secret}/":
                    self._send(200, "text/html; charset=utf-8", page)
                elif self.path == f"/{secret}/token":
                    try:
                        token = auth.access_token()
                    except Exception as e:  # reported to the page, which reports it back
                        self._send(401, "text/plain; charset=utf-8", str(e).encode("utf-8"))
                        return
                    self._send(200, "text/plain", token.encode("ascii"))
                else:
                    self._send(404, "text/plain", b"not found")

            def _send(self, code, ctype, body):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):  # noqa: A002
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def start(self):
        if self.view is not None:
            return
        if self._server is None:
            self._start_server()
        # A frame that is never shown: the screen reader does not see it.
        self.frame = wx.Frame(None, title="Blinkify player")
        self.view = html2.WebView.New(self.frame, backend=html2.WebViewBackendEdge)
        self.view.AddScriptMessageHandler("blinkify")
        self.view.Bind(html2.EVT_WEBVIEW_SCRIPT_MESSAGE_RECEIVED, self._on_message)
        self.view.Bind(html2.EVT_WEBVIEW_ERROR, self._on_load_error)
        self.view.LoadURL(f"http://127.0.0.1:{self._server.server_address[1]}/{self._secret}/")

    def stop(self):
        self.device_id = None
        if self.frame is not None:
            try:
                self.frame.Destroy()
            except RuntimeError:
                pass
        self.frame = None
        self.view = None

    def restart(self):
        self.stop()
        wx.CallLater(300, self.start)

    def shutdown(self):
        self.stop()
        if self._server is not None:
            self._server.shutdown()
            self._server = None

    @property
    def running(self):
        return self.view is not None

    def _on_load_error(self, event):
        detail = event.GetString() or "the player page failed to load"
        self.on_event({"type": "error", "kind": "load",
                       "message": f"The built-in player could not start ({detail}). Try Restart built-in player."})

    def _on_message(self, event):
        try:
            msg = json.loads(event.GetString())
        except ValueError:
            return
        if msg.get("type") == "ready":
            self.device_id = msg.get("device_id")
        elif msg.get("type") == "not_ready":
            self.device_id = None
        self.on_event(msg)
