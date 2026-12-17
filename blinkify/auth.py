"""Spotify sign-in with Authorization Code + PKCE (no client secret needed).

The redirect URI registered in the Spotify dashboard must be exactly
http://127.0.0.1:8754/callback . Spotify lets a PKCE loopback request use a
different port, so if 8754 is busy another free port is used.
"""

import base64
import hashlib
import secrets
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests

REDIRECT_PORT = 8754
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"
AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
SCOPES = " ".join([
    "user-read-playback-state",
    "user-modify-playback-state",
    "user-read-currently-playing",
    "user-read-recently-played",
    "user-read-playback-position",
    "user-top-read",
    "user-library-read",
    "user-library-modify",
    "user-follow-read",
    "user-follow-modify",
    "playlist-read-private",
    "playlist-read-collaborative",
    "playlist-modify-public",
    "playlist-modify-private",
    "ugc-image-upload",
    "user-read-private",
    "user-read-email",
    "streaming",
])

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>{title}</title></head><body><h1>{title}</h1><p>{body}</p></body></html>"""


class AuthError(Exception):
    pass


class Auth:
    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()
        self._token = None
        self._expires = 0.0
        self._cancel = threading.Event()

    @property
    def signed_in(self):
        return bool(self.config["client_id"] and self.config["refresh_token"])

    def sign_out(self):
        with self._lock:
            self._token = None
            self._expires = 0
        self.config["refresh_token"] = ""

    def cancel(self):
        """Stops a login that is waiting for the browser (used when the app closes)."""
        self._cancel.set()

    def login(self, timeout=300):
        """Opens the browser, waits for the redirect, stores the tokens. Blocking."""
        self._cancel.clear()
        client_id = self.config["client_id"].strip()
        if not client_id:
            raise AuthError("No Client ID set. Open File, Settings and paste it.")
        verifier = secrets.token_urlsafe(72)[:96]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        result = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                q = urllib.parse.parse_qs(parsed.query)
                if q.get("state", [""])[0] != state:
                    result["error"] = "state mismatch"
                elif "error" in q:
                    result["error"] = q["error"][0]
                else:
                    result["code"] = q.get("code", [""])[0]
                ok = "code" in result
                page = PAGE.format(
                    title="Blinkify is signed in" if ok else "Sign-in failed",
                    body="You can close this tab and go back to Blinkify." if ok
                    else "Spotify said: " + result.get("error", "unknown error"),
                )
                data = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format, *args):  # noqa: A002 - keep the server quiet
                pass

        try:
            server = HTTPServer(("127.0.0.1", REDIRECT_PORT), Handler)
        except OSError:
            server = HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        redirect = f"http://127.0.0.1:{port}/callback"
        url = AUTHORIZE_URL + "?" + urllib.parse.urlencode({
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": redirect,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "state": state,
            "scope": SCOPES,
        })
        webbrowser.open(url)
        server.timeout = 1
        deadline = time.time() + timeout
        try:
            while not result and time.time() < deadline and not self._cancel.is_set():
                server.handle_request()
        finally:
            server.server_close()
        if "code" not in result:
            reason = "cancelled" if self._cancel.is_set() else result.get("error", "timed out")
            raise AuthError("Sign-in did not finish: " + reason)
        self._token_request({
            "grant_type": "authorization_code",
            "code": result["code"],
            "redirect_uri": redirect,
            "client_id": client_id,
            "code_verifier": verifier,
        })

    def _token_request(self, form):
        r = requests.post(TOKEN_URL, data=form, timeout=20)
        if r.status_code != 200:
            try:
                msg = r.json().get("error_description") or r.json().get("error")
            except ValueError:
                msg = r.text[:200]
            raise AuthError(f"Spotify refused the token request: {msg}")
        data = r.json()
        self._token = data["access_token"]
        self._expires = time.time() + int(data.get("expires_in", 3600))
        if data.get("refresh_token"):
            self.config["refresh_token"] = data["refresh_token"]

    def refresh(self):
        if not self.signed_in:
            raise AuthError("Not signed in.")
        self._token_request({
            "grant_type": "refresh_token",
            "refresh_token": self.config["refresh_token"],
            "client_id": self.config["client_id"].strip(),
        })

    def access_token(self, force_refresh=False):
        with self._lock:
            if force_refresh or not self._token or time.time() > self._expires - 60:
                self.refresh()
            return self._token
