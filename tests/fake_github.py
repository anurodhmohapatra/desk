"""A stand-in for GitHub's API, on this computer. It keeps repositories as real Git does: blobs, trees, commits, one branch."""
import base64
import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "ghp_testtokentesttokentest"


class World:
    def __init__(self):
        self.repos, self.things, self.calls, self.version, self.down = {}, {}, [], "0.0.1", False

    def keep(self, thing):
        sha = hashlib.sha1(repr(thing).encode()).hexdigest()
        self.things[sha] = thing
        return sha

    def repo(self, name, files=None, private=True):
        tree = self.keep({p: self.keep(b) for p, b in (files if files is not None else {"README.md": b"hi"}).items()})
        self.repos[name] = {"id": len(self.repos) + 100, "full_name": "me/" + name, "private": private, "default_branch": "main",
                            "head": self.keep({"tree": tree, "parents": []})}
        return self.repos[name]

    def files(self, name):
        return {p: self.things[s] for p, s in self.things[self.things[self.repos[name]["head"]]["tree"]].items()}


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, status, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def go(self):
        w, verb = self.server.world, self.command
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "{}")
        w.calls.append(f"{verb} {self.path}")
        if self.path == "/latest":
            return self.send(200, f'__version__ = "{w.version}"\n'.encode())
        if w.down:
            return self.send(503, {"message": "down"})
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            return self.send(401, {"message": "Bad credentials"})
        if self.path == "/user":
            return self.send(200, {"login": "me"})
        if self.path == "/user/repos":
            assert body["private"] is True and body["auto_init"] is True
            return self.send(201, w.repo(body["name"]))
        m = re.fullmatch(r"/repos/me/([\w.-]+)(?:/git/(.+))?", self.path)
        r = m and w.repos.get(m[1])
        if not r:
            return self.send(404, {"message": "Not Found"})
        if not m[2]:
            return self.send(200, r)
        kind, _, rest = m[2].partition("/")
        if verb == "GET":
            if kind == "ref":
                return self.send(200, {"object": {"sha": r["head"]}})
            thing = w.things[rest]
            if kind == "blobs":
                assert "raw" in self.headers["Accept"]
                return self.send(200, thing)
            if kind == "commits":
                return self.send(200, {"tree": {"sha": thing["tree"]}})
            return self.send(200, {"tree": [{"path": p, "type": "blob", "sha": s, "size": len(w.things[s])} for p, s in thing.items()]})
        if kind == "blobs":
            return self.send(201, {"sha": w.keep(base64.b64decode(body["content"]))})
        if kind == "trees":
            assert all(t["sha"] in w.things for t in body["tree"])
            return self.send(201, {"sha": w.keep({t["path"]: t["sha"] for t in body["tree"]})})
        if kind == "commits":
            return self.send(201, {"sha": w.keep({"tree": body["tree"], "parents": body["parents"]})})
        assert verb == "PATCH" and rest == "heads/main" and body["force"] is True
        r["head"] = body["sha"]
        self.send(200, {})

    do_GET = do_POST = do_PATCH = go


def start():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    server.daemon_threads, server.world = True, World()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
