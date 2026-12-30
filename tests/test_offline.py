"""Offline tests for the Spotify client and the sign-in flow.

Prevents: a broken retry, refresh or error path that only shows up when
Spotify answers 401, 429 or an error body, and a sign-in that never
finishes. No network is used; Spotify's answers are faked.
Run with: python tests/test_offline.py   (or pytest)
"""

import os
import sys
import tempfile
import threading
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blinkify import api as apimod  # noqa: E402
from blinkify import auth as authmod  # noqa: E402
from blinkify.config import Config  # noqa: E402


class Resp:
    def __init__(self, status, body=b"", headers=None):
        self.status_code = status
        self.content = body
        self.headers = headers or {}
        self.reason = "reason"
        self.text = body.decode() if isinstance(body, bytes) else str(body)

    def json(self):
        import json
        return json.loads(self.content)


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.sent = []

    def request(self, method, url, **kw):
        self.sent.append((method, url, kw))
        return self.responses.pop(0)


class FakeAuth:
    def __init__(self):
        self.forced = 0

    def access_token(self, force_refresh=False):
        self.forced += bool(force_refresh)
        return "tok"


def client(*responses):
    a = FakeAuth()
    c = apimod.Spotify(a)
    c.session = FakeSession(responses)
    return c, a


def test_ok_json():
    c, _ = client(Resp(200, b'{"id": "u"}'))
    assert c.me() == {"id": "u"}


def test_204_is_none():
    c, _ = client(Resp(204))
    assert c.playback() is None


def test_401_refreshes_once_then_succeeds():
    c, a = client(Resp(401, b'{"error": {"status": 401, "message": "expired"}}'), Resp(200, b'{"id": "u"}'))
    assert c.me() == {"id": "u"}
    assert a.forced == 1


def test_429_short_wait_retries(monkeypatch=None):
    slept = []
    orig = apimod.time.sleep
    apimod.time.sleep = slept.append
    try:
        c, _ = client(Resp(429, headers={"Retry-After": "1"}), Resp(200, b"[true]"))
        assert c.library_contains(["spotify:track:x"]) == [True]
        assert slept == [1]
    finally:
        apimod.time.sleep = orig


def test_429_long_wait_blocks():
    c, _ = client(Resp(429, b'{"error": {"status": 429, "message": "slow"}}', headers={"Retry-After": "60"}))
    try:
        c.me()
        raise AssertionError("expected an error")
    except apimod.SpotifyError as e:
        assert e.status == 429
    assert c.blocked_until > 0
    try:
        c.me()  # refused locally, without a request
        raise AssertionError("expected an error")
    except apimod.SpotifyError as e:
        assert e.status == 429


def test_error_body_is_friendly():
    c, _ = client(Resp(404, b'{"error": {"status": 404, "message": "Player command failed: No active device found", "reason": "NO_ACTIVE_DEVICE"}}'))
    try:
        c.pause()
        raise AssertionError("expected an error")
    except apimod.SpotifyError as e:
        assert e.status == 404 and "No active device" in str(e)


def test_non_json_200_is_none():
    c, _ = client(Resp(200, b"OK"))
    assert c.next() is None


def test_library_chunks_by_40():
    uris = [f"spotify:track:{i}" for i in range(85)]
    c, _ = client(Resp(200), Resp(200), Resp(200))
    c.library_save(uris)
    sent = c.session.sent
    assert [len(s[2]["params"]["uris"].split(",")) for s in sent] == [40, 40, 5]
    assert all(s[0] == "PUT" and s[1].endswith("/me/library") for s in sent)


def test_login_round_trip():
    cfg = Config(os.path.join(tempfile.mkdtemp(), "c.json"))
    cfg.update(client_id="a" * 32)
    a = authmod.Auth(cfg)
    posted = []

    def fake_open(url):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        assert q["code_challenge_method"] == ["S256"]
        assert "streaming" in q["scope"][0]
        cb = q["redirect_uri"][0] + "?" + urllib.parse.urlencode({"code": "C", "state": q["state"][0]})
        threading.Timer(0.3, lambda: urllib.request.urlopen(cb).read()).start()

    def fake_post(url, data=None, timeout=None):
        posted.append(data)
        return Resp(200, b'{"access_token": "AT", "refresh_token": "RT", "expires_in": 3600}')

    authmod.webbrowser.open, old_open = fake_open, authmod.webbrowser.open
    authmod.requests.post, old_post = fake_post, authmod.requests.post
    try:
        a.login(timeout=10)
    finally:
        authmod.webbrowser.open, authmod.requests.post = old_open, old_post
    assert cfg["refresh_token"] == "RT"
    assert posted[0]["grant_type"] == "authorization_code" and posted[0]["code"] == "C"
    assert a.access_token() == "AT"


def test_login_cancel_stops_quickly():
    import time
    cfg = Config(os.path.join(tempfile.mkdtemp(), "c.json"))
    cfg.update(client_id="a" * 32)
    a = authmod.Auth(cfg)
    authmod.webbrowser.open, old_open = (lambda url: None), authmod.webbrowser.open
    try:
        threading.Timer(0.5, a.cancel).start()
        start = time.time()
        try:
            a.login(timeout=60)
            raise AssertionError("expected cancel")
        except authmod.AuthError as e:
            assert "cancelled" in str(e)
        assert time.time() - start < 4
    finally:
        authmod.webbrowser.open = old_open


def test_podcast_progress_and_details():
    from blinkify.models import details, entry_from, resume_ms
    ep = {"type": "episode", "uri": "spotify:episode:1", "id": "1", "name": "Ep", "release_date": "2026-12-01", "duration_ms": 600000,
          "description": "Tom &amp; Ann <b>talk</b>.", "resume_point": {"fully_played": False, "resume_position_ms": 90000}}
    assert entry_from(ep).cols[1] == "2026-12-01, heard 1:30"
    assert resume_ms(ep) == 90000
    assert "You: heard 1:30" in details(ep) and "Tom & Ann" in details(ep) and "<b>" not in details(ep)
    ep["resume_point"] = {"fully_played": True, "resume_position_ms": 599000}
    assert entry_from(ep).cols[1] == "2026-12-01, finished" and resume_ms(ep) == 0
    assert resume_ms({"type": "track"}) == 0 and resume_ms(None) == 0


def test_parse_link():
    from blinkify.models import parse_link
    assert parse_link("https://open.spotify.com/track/7iIKVmnzpCtywp7DH8ckxD") == ("track", "7iIKVmnzpCtywp7DH8ckxD")
    assert parse_link("https://open.spotify.com/intl-de/album/4aawyAB9vmqN3uQ7FjRGTy?si=abc") == ("album", "4aawyAB9vmqN3uQ7FjRGTy")
    assert parse_link("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M") == ("playlist", "37i9dQZF1DXcBWIGoYBM5M")
    assert parse_link("  open.spotify.com/artist/0OdUWJ0sBjDrqHygGUXeCF ") == ("artist", "0OdUWJ0sBjDrqHygGUXeCF")
    assert parse_link("christmas hits") is None
    assert parse_link("https://example.com/track/7iIKVmnzpCtywp7DH8ckxD") is None


def test_update_swap_runs_after_app_exits():
    """apply_and_restart from a process that then exits must lead to the new
    files in place and the data folder kept. Catches the 0.1.0 bug where the
    update never applied. The new exe is played by python -m blinkify here."""
    import shutil
    import subprocess
    import time
    base = tempfile.mkdtemp()
    app, src = os.path.join(base, "app"), os.path.join(base, "staged")
    os.makedirs(os.path.join(app, "data"))
    os.makedirs(os.path.join(src, "_internal"))
    open(os.path.join(app, "data", "config.json"), "w").write("keep")
    open(os.path.join(app, "Blinkify.exe"), "w").write("v1")
    open(os.path.join(app, "old.dll"), "w").write("old")
    open(os.path.join(src, "Blinkify.exe"), "w").write("v2")
    open(os.path.join(src, "_internal", "lib.pyd"), "w").write("lib")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # The parent: asks for the update, then exits right away like the app does.
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from blinkify import updater; "
            "updater.apply_and_restart(sys.argv[2], app_dir=sys.argv[3], "
            "launcher=[sys.executable, '-c', 'import sys; sys.path.insert(0, r\"' + sys.argv[1] + '\"); "
            "from blinkify.app import main; main()'])")
    subprocess.run([sys.executable, "-c", code, root, src, app], check=True, creationflags=0x08000000)
    for _ in range(60):
        time.sleep(0.5)
        log_path = os.path.join(app, "data", "update.log")
        if os.path.exists(log_path) and "started" in open(log_path, encoding="utf-8").read() or \
                os.path.exists(log_path) and "could not start" in open(log_path, encoding="utf-8").read():
            break
    log = open(log_path, encoding="utf-8").read() if os.path.exists(log_path) else "(no log: never ran)"
    assert open(os.path.join(app, "Blinkify.exe")).read() == "v2", "update was not applied; log: " + log
    assert open(os.path.join(app, "_internal", "lib.pyd")).read() == "lib"
    assert open(os.path.join(app, "data", "config.json")).read() == "keep"
    assert not os.path.exists(os.path.join(app, "old.dll"))
    shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                failures += 1
                print("FAIL", name, repr(e))
    print("all passed" if not failures else f"{failures} failed")
    sys.exit(1 if failures else 0)
