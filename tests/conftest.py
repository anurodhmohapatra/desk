import json
import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).parent))
import fake_github  # noqa: E402
import fake_instagram  # noqa: E402
import fake_youtube  # noqa: E402

_fake, _meta, _git = fake_youtube.start(), fake_instagram.start(), fake_github.start()
os.environ.update(DESK_FAKE_GOOGLE=f"http://127.0.0.1:{_fake.server_address[1]}", DESK_FAKE_META=f"http://127.0.0.1:{_meta.server_address[1]}",
                  DESK_FAKE_GITHUB=f"http://127.0.0.1:{_git.server_address[1]}", DESK_WAIT="0.02", DESK_CHUNK="1000",
                  PYTHON_KEYRING_BACKEND="filekeyring.Keyring", DESK_HOME=tempfile.mkdtemp())
os.environ["DESK_TEST_VAULT"] = os.environ["DESK_HOME"] + "/vault.json"

from desk import cli, google, server  # noqa: E402

KEY = json.dumps({"installed": {"client_id": "test-id", "client_secret": "test-secret"}})
A, B = "UCaaaaaaaaaaaaaaaaaaaaaa", "UCbbbbbbbbbbbbbbbbbbbbbb"


class App:
    """The real server, used the way the browser uses it."""

    def __init__(self, world):
        self.world, self.server = world, server.Desk(0)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.port}"
        self.web = requests.Session()
        self.web.headers["X-Desk"] = "1"
        path = requests.post(self.base + "/api/launch", headers={"X-Desk-Key": self.server.key, "X-Desk": "1"}).json()["path"]
        assert self.web.get(self.base + path).status_code == 200

    def get(self, path, status=200):
        r = self.web.get(self.base + path)
        assert r.status_code == status, r.text
        return r.json()

    def post(self, path, body=None, status=200, method="POST", **kw):
        r = self.web.request(method, self.base + path, **({"data": body} if isinstance(body, (bytes, str)) else {"json": body or {}}), **kw)
        assert r.status_code == status, r.text
        return r.json()

    def put(self, path, data, status=200, **kw):
        return self.post(path, data, status, "PUT", **kw)

    def signin(self, channel):
        self.world.next_channel = channel
        return self.web.get(self.post("/api/signin")["url"])


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("DESK_HOME", str(tmp_path / "desk"))
    monkeypatch.setenv("DESK_TEST_VAULT", str(tmp_path / "vault.json"))
    google._tokens.clear()
    _fake.world = fake_youtube.example()
    _git.world = fake_github.World()
    monkeypatch.setattr(cli, "SKILLS", str(tmp_path / "skills"))  # never the real ones
    return _fake.world


@pytest.fixture
def empty(world, monkeypatch):
    monkeypatch.setattr(server, "first_sync", lambda c: None)
    app = App(world)
    yield app
    app.server.shutdown()
    app.server.server_close()


@pytest.fixture
def app(empty):
    from desk import sync
    empty.post("/api/key", KEY)
    empty.signin(A)
    empty.signin(B)
    result = sync.sync()
    assert result == {"Asli Test": [], "Pothi <b>Test</b>": []}, result
    return empty


@pytest.fixture
def git(app):
    """The stand-in GitHub, for a Desk with two channels."""
    return _git.world


@pytest.fixture
def insta(empty):
    """Desk with one Instagram account and no Google key. `insta.meta` is the stand-in Instagram."""
    from desk import sync
    empty.meta = _meta.world = fake_instagram.World()
    empty.post("/api/instagram", {"token": fake_instagram.TOKEN})
    result = sync.sync()
    assert result == {"Asli Insta on Instagram": []}, result
    return empty
