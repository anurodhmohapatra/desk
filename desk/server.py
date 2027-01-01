"""The local web server behind the screens. It listens on this computer only."""
import io
import json
import mimetypes
import os
import re
import secrets
import shutil
import threading
import time
import traceback
import zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import DeskError, __version__, actions, backup, brief, db, google, health, instagram, learn, research, stats, sync, work

IDLE = float(os.environ.get("DESK_IDLE", 30 * 60))  # stop after this many quiet seconds
HOUR = 3600
PAGES = re.compile(r"/(numbers|schedule|videos(/(?:[\w-]{11}|\d{12,25}))?|upload|comments|ideas(/\d{1,9})?|research|results|playbook|setup(/channels|/instagram|/health)?)?")
KINDS = {"video": 256 * 1024 ** 3, "thumbnail": 50 * 1024 ** 2, "subtitle": 20 * 1024 ** 2}  # YouTube's own limits
SECURE = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src 'self'; form-action 'none'; "
                               "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                               "font-src https://fonts.gstatic.com; img-src 'self' data: https://*.ytimg.com https://*.cdninstagram.com https://*.fbcdn.net; "
                               "base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
}


def key():
    """The password between the browser window and the server. Other people and web pages do not have it."""
    path = db.home() / "window.key"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_urlsafe(32))
    return path.read_text()


class Desk(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, "reuse" would let a second program take the same port.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port, demo=None):
        super().__init__(("127.0.0.1", port), Handler)
        self.port, self.key = self.server_address[1], key()
        self.demo = demo  # in the demo: what to say instead of changing anything
        self.last, self.codes, self.signins, self.signin_note = time.monotonic(), {}, {}, None
        self.working, self.lock = set(), threading.Lock()

    def begin(self, target, *args):
        threading.Thread(target=self._safely, args=(target, *args), daemon=True).start()

    def _safely(self, target, *args):
        try:
            target(*args)
        except DeskError as e:
            print(f"{target.__name__}: {e}")
        except Exception:
            traceback.print_exc()

    def upload(self, jid):
        with self.lock:
            if jid in self.working:
                return
            self.working.add(jid)
        try:
            actions.work(jid)
        finally:
            self.working.discard(jid)

    def busy(self):
        return bool(self.working) or sync.running()

    def look_after(self):
        """Carry on unfinished uploads, keep the numbers fresh, and stop when nobody needs Desk."""
        fresh = time.monotonic()
        while True:
            actions.release()
            for j in db.rows("SELECT id FROM jobs WHERE state IN ('waiting','sending','finishing')"):
                if j["id"] not in self.working:
                    self.begin(self.upload, j["id"])
            if not self.demo and time.monotonic() - fresh > HOUR:
                fresh = time.monotonic()
                self.begin(health.full_sync, not due())
            planned = db.one("SELECT 1 AS x FROM jobs WHERE state='planned'")  # only a running Desk can post these
            if time.monotonic() - self.last > IDLE and not planned and not self.busy():
                self.shutdown()
                return
            time.sleep(min(15, IDLE / 2))


def due():
    """Is it time for a full sync? YouTube finishes its counts once a day, so a few times a day is plenty."""
    oldest = db.one("SELECT min(coalesce(numbers_at, '')) AS at, count(*) AS n FROM channels")
    return bool(oldest["n"]) and (not oldest["at"] or stats.hours(oldest["at"], db.now()) > 6)


ROUTES = []


def route(method, pattern):
    def keep(f):
        ROUTES.append((method, re.compile(pattern), f))
        return f
    return keep


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Desk/" + __version__
    sys_version = ""

    def log_message(self, *args):
        pass  # addresses can hold one-time codes

    def reply(self, status, body=b"", kind="application/json", **headers):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for k, v in {**SECURE, "Content-Type": kind + ("; charset=utf-8" if kind.startswith(("text", "app")) else ""),
                     "Content-Length": str(len(body)), **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
            self.send_header(k, v)
        if self.close_connection:  # say so, or the browser may send its next request into a closed line
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def handle_any(self):
        self.unread = int(self.headers.get("Content-Length") or 0) if self.headers.get("Content-Length", "0").isdigit() else 0
        try:
            self.answer()
            if self.unread:
                self.body()
        except DeskError as e:
            self.finish_early()
            self.reply(e.status if 400 <= e.status < 600 else 400, {"error": str(e), "code": e.code})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self.finish_early()
            self.reply(500, {"error": "Something went wrong inside Desk. The details are in desk.log.", "code": "bug"})

    do_GET = do_POST = do_PUT = handle_any

    def finish_early(self):
        """An unread body would be mistaken for the next request. Read a small one, and hang up on a big one."""
        if self.unread > 1024 * 1024:
            self.close_connection = True
        elif self.unread:
            self.body()

    def answer(self):
        url = urlsplit(self.path)
        self.query = {k: v[0] for k, v in parse_qs(url.query).items()}
        # A web page can point its own name at this computer. Only Desk's real address is answered.
        if self.headers.get("Host") not in (f"127.0.0.1:{self.server.port}", f"localhost:{self.server.port}"):
            raise DeskError("Wrong address.", "host", 403)
        if self.command == "GET" and url.path == "/open":
            return self.open_window()
        if self.command == "GET" and url.path == "/signed-in":
            return self.signed_in()
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        name = f"desk{self.server.port}"  # another port is another Desk
        given = self.headers.get("X-Desk-Key") or (cookie[name].value if name in cookie else "")
        if not secrets.compare_digest(given.encode(), self.server.key.encode()):
            if self.command == "GET" and PAGES.fullmatch(url.path):
                return self.reply(403, page("Open Desk from its icon", "This window is not connected to Desk. Close it "
                                            "and open Desk from its icon, or run: desk open"), "text/html")
            raise DeskError("Open Desk from its icon.", "locked", 403)
        if self.command != "GET":
            origin = self.headers.get("Origin")
            if origin and origin not in (f"http://127.0.0.1:{self.server.port}", f"http://localhost:{self.server.port}"):
                raise DeskError("That request came from another page.", "origin", 403)
            if self.headers.get("X-Desk") != "1":
                raise DeskError("That request came from another page.", "origin", 403)
            if self.server.demo and not re.fullmatch(r"/api/(launch|quit|videos/[\w-]+/words)", url.path):
                raise DeskError(self.server.demo, "demo", 403)
        self.server.last = time.monotonic()
        if self.command == "GET" and PAGES.fullmatch(url.path):
            return self.static("index.html")
        if self.command == "GET" and re.fullmatch(r"/web/[\w.-]+", url.path):
            return self.static(url.path[5:])
        known = False
        for method, pattern, action in ROUTES:
            m = pattern.fullmatch(url.path)
            if m:
                known = True
                if method == self.command:
                    result = action(self, *m.groups())
                    return self.reply(200, result if result is not None else {"ok": True}) if result != "sent" else None
        raise DeskError("There is nothing here.", "missing", 405 if known else 404)

    def static(self, name):
        path = files("desk").joinpath("web", name)
        if not path.is_file():
            raise DeskError("There is nothing here.", "missing", 404)
        self.reply(200, path.read_bytes(), mimetypes.guess_type(name)[0] or "application/octet-stream")

    def body(self, limit=1024 * 1024):
        if self.unread > limit:
            raise DeskError("That is too big.", "size", 413)
        data = self.rfile.read(self.unread)
        self.unread = 0
        return data

    def json(self):
        try:
            data = json.loads(self.body() or b"{}")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise DeskError("Desk could not read that request.", "json")
        return data

    # ---- opening and signing in

    def open_window(self):
        """The icon asks for a one-time code, so the lasting key never appears in an address."""
        made = self.server.codes.pop(self.query.get("code", ""), None)
        if made is None or time.monotonic() - made > 60:
            return self.reply(403, page("Open Desk from its icon", "This link has already been used."), "text/html")
        self.reply(302, b"", "text/html", Location="/", Set_Cookie=(
            f"desk{self.server.port}={self.server.key}; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000"))

    def signed_in(self):
        """Google sends the browser back here. The secret `state` proves that this sign-in was started by Desk."""
        pending = self.server.signins.pop(self.query.get("state", ""), None)
        if not pending or time.time() - pending["at"] > 900:
            return self.reply(400, page("Sign-in expired", "Go back to Desk and press Sign in with Google again."), "text/html")
        note = None
        if "code" not in self.query:
            note = {"text": "The sign-in was cancelled on Google's page. Nothing was changed."}
        else:
            try:
                me, whole = google.finish_signin(pending, self.query["code"])
                if whole:
                    sync.add_channel(me)
                    self.server.begin(first_sync, me["id"])
                else:
                    note = {"title": me["snippet"]["title"],
                            "text": "Not finished. A box was left unticked on the Google page."}
            except DeskError as e:
                note = {"text": str(e)}
        self.server.signin_note = note
        # Leaving through a page of our own, not a redirect, lets the browser send the window's cookie again.
        self.reply(200, page("Finished", "Going back to Desk.", go="/setup/channels"), "text/html")


def first_sync(channel):
    while sync.sync(only=channel) is None:
        time.sleep(3)


def page(title, text, go=None):
    jump = f'<meta http-equiv="refresh" content="0;url={go}">' if go else ""
    return (f'<!doctype html><html lang="en"><meta charset="utf-8">{jump}<title>{title}</title><style>body{{font:16px/1.5 '
            f'system-ui,sans-serif;max-width:520px;margin:15vh auto;padding:0 24px;color-scheme:light dark}}</style>'
            f'<h1 style="font-size:22px">{title}</h1><p>{text}</p></html>').encode()


# ---- what the screens read

@route("GET", "/api/ping")
def ping(h):
    return {"desk": __version__}


@route("POST", "/api/launch")
def launch(h):
    code = secrets.token_urlsafe(24)
    h.server.codes[code] = time.monotonic()
    return {"path": "/open?code=" + code}


@route("GET", "/api/state")
def state(h):
    chans = [stats.channel_card(c) for c in db.rows("SELECT * FROM channels ORDER BY added, id")]
    jobs = [stats.job_card(j) for j in db.rows(
        "SELECT * FROM jobs WHERE state IN ('waiting','sending','finishing') ORDER BY id")]
    return {"key": bool(db.setting("has_key")), "channels": chans, "synced": db.setting("synced"),
            "open_in": db.setting("open_in", "tab"),
            "syncing": sync.running(), "jobs": jobs, "signin": h.server.signin_note,
            "demo": h.server.demo, "waiting": db.one("SELECT count(*) AS n FROM suggestions WHERE state='open'")["n"],
            "trouble": bool(health.newer() or db.setting("trouble") or (db.setting("backup") or {}).get("problem"))}


@route("GET", "/api/overview")
def overview(h):
    return stats.overview(h.query.get("channel", ""))


@route("GET", "/api/home")
def home(h):
    return learn.home(h.query.get("channel", ""))


@route("GET", "/api/schedule")
def schedule(h):
    return stats.schedule()


@route("GET", "/api/videos")
def videos(h):
    return stats.video_list()


@route("GET", r"/api/videos/([\w-]{11}|\d{12,25})")
def video(h, vid):
    return stats.video(vid)


@route("GET", "/api/comments")
def comments(h):
    return stats.comment_list()


@route("GET", "/api/jobs")
def jobs(h):
    return {"rows": [stats.job_card(j) for j in db.rows("SELECT * FROM jobs ORDER BY "
        "state IN ('waiting','sending','finishing') DESC, state='planned' DESC, id DESC LIMIT 20")]}


@route("GET", "/api/languages")
def languages(h):
    """YouTube's own list, kept for 30 days. It lacks Hindi in English letters, which YouTube does accept."""
    kept = db.setting("languages")
    if not kept or kept["at"] < sync.ago(30):
        first = db.one("SELECT id FROM channels WHERE site='youtube' AND status='ok' ORDER BY added")
        if not first:
            raise DeskError("Add a YouTube channel first.", "nochannel")
        got = google.get(first["id"], "data", "i18nLanguages", part="snippet", hl="en")["items"]
        rows = [{"code": i["snippet"]["hl"], "name": i["snippet"]["name"]} for i in got]
        rows.append({"code": "hi-Latn", "name": "Hindi in English letters"})
        kept = {"at": db.now(), "rows": sorted(rows, key=lambda r: r["name"])}
        db.save_setting("languages", kept)
    return {"rows": kept["rows"], "last": db.setting("language")}


@route("GET", "/pages.zip")
def google_pages(h):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files("desk").joinpath("google_pages").iterdir():
            if f.name.endswith(".html"):
                z.writestr("desk-pages/" + f.name, f.read_text(encoding="utf-8"))
    h.reply(200, out.getvalue(), "application/zip", Content_Disposition='attachment; filename="desk-pages.zip"')
    return "sent"


# ---- what the screens change

@route("POST", "/api/key")
def save_key(h):
    google.save_key(h.body().decode("utf-8", "replace"))


@route("POST", "/api/signin")
def signin(h):
    url, pending = google.start_signin(f"http://127.0.0.1:{h.server.port}/signed-in")
    h.server.signins[pending["state"]] = pending
    h.server.signin_note = None
    return {"url": url}


@route("POST", "/api/instagram")
def add_instagram(h):
    found = instagram.connect(h.json().get("token") or "")
    for account in found:
        h.server.begin(first_sync, account)
    return {"added": len(found)}


@route("POST", r"/api/channels/([\w-]+)/remove")
def remove(h, channel):
    actions.remove_channel(channel)


@route("POST", "/api/open-in")
def open_in(h):
    where = h.json().get("where")
    if where not in ("tab", "window"):
        raise DeskError("Choose a browser tab or a separate window.", "where")
    db.save_setting("open_in", where)


@route("POST", "/api/sync")
def start_sync(h):
    if not db.one("SELECT 1 AS x FROM channels"):
        raise DeskError("Add a channel first.", "nochannel")
    if not sync.running():
        h.server.begin(health.full_sync)


@route("PUT", r"/api/files/(video|thumbnail|subtitle)")
def take_file(h, kind):
    """The browser hands over a chosen file. It waits in Desk's own folder until YouTube has it."""
    size = h.unread
    if not size:
        raise DeskError("That file is empty.", "size")
    if size > KINDS[kind]:
        raise DeskError("That file is too big for YouTube.", "size", 413)
    folder = actions.uploads_folder()
    if shutil.disk_usage(folder).free < size + 500 * 1024 ** 2:
        raise DeskError("There is not enough free space on this computer to prepare that file.", "space", 507)
    ending = re.sub(r"[^.\w]", "", Path(h.query.get("name", "")).suffix)[:10]
    path = folder / (secrets.token_hex(12) + ending.lower())
    try:
        with open(path, "xb") as f:
            while h.unread:
                part = h.rfile.read(min(1024 * 1024, h.unread))
                if not part:
                    raise ConnectionResetError
                f.write(part)
                h.unread -= len(part)
                h.server.last = time.monotonic()
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return {"file": path.name}


def own_file(name):
    if not name:
        return None
    if not re.fullmatch(r"[0-9a-f]{24}(\.\w{1,9})?", str(name)):
        raise DeskError("Desk does not know that file.", "file")
    return str(actions.uploads_folder() / name)


def from_screen(d):
    subs = d.get("subtitles") or []
    if not isinstance(subs, list) or not all(isinstance(s, dict) for s in subs):
        raise DeskError("Desk could not read that request.", "json")
    if not all(isinstance(d.get(k) or "", str) for k in ("channel", "title", "description", "when", "at")) or not all(
            isinstance(t, str) for t in d.get("tags") or []):
        raise DeskError("Desk could not read that request.", "json")
    return {"channel": d.get("channel") or "", "title": d.get("title") or "", "description": d.get("description") or "",
            "tags": d.get("tags") or [], "when": d.get("when"), "at": d.get("at"), "kids": d.get("kids"),
            "ai": d.get("ai") is True, "again": d.get("again") is True, "video": own_file(d.get("video")),
            "thumbnail": own_file(d.get("thumbnail")), "idea": d["idea"] if type(d.get("idea")) is int else None,
            "subtitles": [{"file": own_file(s.get("file")) or "", "language": s.get("language")} for s in subs]}


@route("POST", "/api/uploads/check")
def check_upload(h):
    p = actions.plan(from_screen(h.json()))
    return {"channel": p["channel_title"], "site": p["site"], "caption": p["details"]["description"], "size": p["size"], "title": p["details"]["title"], "when": p["details"]["when"],
            "at": p["details"]["at"], "before": p["before"]}


@route("POST", "/api/uploads")
def start_upload(h):
    jid = actions.start(from_screen(h.json()))
    if actions.job(jid)["state"] != "planned":
        h.server.begin(h.server.upload, jid)
    return {"job": jid}


@route("POST", r"/api/jobs/(\d+)/stop")
def stop_job(h, jid):
    actions.cancel(int(jid))


@route("POST", r"/api/jobs/(\d+)/time")
def move_job(h, jid):
    actions.plan_time(int(jid), h.json().get("at"))


@route("POST", r"/api/videos/([\w-]{11}|\d{12,25})")
def edit_video(h, vid):
    d = h.json()
    if not all(isinstance(d.get(k) or "", str) for k in ("title", "description", "privacy")):
        raise DeskError("Desk could not read that request.", "json")
    actions.edit(vid, d.get("title"), d.get("description"), d.get("tags"), d.get("privacy"))
    return stats.video(vid)


@route("POST", r"/api/videos/([\w-]{11})/time")
def move_video(h, vid):
    d = h.json()
    if "at" not in d:
        raise DeskError("Pick a time first.", "time")
    actions.set_time(vid, d["at"])


@route("PUT", r"/api/videos/([\w-]{11})/thumbnail")
def thumbnail(h, vid):
    actions.set_thumbnail(vid, h.body(KINDS["thumbnail"]), h.headers.get("Content-Type", ""))


@route("PUT", r"/api/videos/([\w-]{11})/subtitles")
def subtitles(h, vid):
    actions.set_subtitles(vid, h.body(KINDS["subtitle"]), h.query.get("language", ""))


@route("POST", r"/api/videos/([\w-]{11})/words")
def words(h, vid):
    """Fetch the subtitles of an opened video, once, for the "what was being said" table."""
    actions.fetch_subtitles(vid)
    return stats.video(vid)


@route("POST", r"/api/comments/([\w.-]+)/reply")
def reply(h, cid):
    text = h.json().get("text")
    actions.reply(cid, text if isinstance(text, str) else "")


@route("POST", r"/api/comments/([\w.-]+)/(hide|show)")
def hide(h, cid, what):
    actions.hide(cid, what == "hide")


# ---- the user's own work, research and results

def one_channel(channel):
    c = db.one("SELECT * FROM channels WHERE id=?", channel)
    if not c:
        raise DeskError("Choose a channel first.", "channel", 404)
    return c


def text_of(d, *names):
    """Named texts from a request. Anything else in it is refused."""
    if not all(isinstance(d.get(k) or "", str) for k in names):
        raise DeskError("Desk could not read that request.", "json")
    return [d.get(k) or "" for k in names]


def seen(d):
    return d["version"] if type(d.get("version")) is int else None


@route("GET", "/api/playbook")
def playbook(h):
    c = one_channel(h.query.get("channel", ""))
    others = [{"id": o["id"], "title": o["title"]} for o in db.rows("SELECT id, title FROM channels ORDER BY added") if
              o["id"] != c["id"] and work.has_playbook(o["id"])]
    return {"channel": c["id"], "title": c["title"], "site": c["site"], "fields": [{"key": k, "name": n, "help": t} for k, n, t in work.FIELDS],
            "playbook": work.playbook(c["id"]), "empty": not work.has_playbook(c["id"]), "basics": work.basics(c),
            "version": work.version("playbook", c["id"]), "suggestions": work.suggestions(c["id"]), "others": others, "links": work.links(c["id"]),
            "ask": brief.ask("playbook", brief.name(c)), "lessons": brief.ask("lessons", brief.name(c))}


@route("POST", r"/api/playbook/([\w-]+)")
def save_playbook(h, channel):
    d = h.json()
    return {"version": work.save_playbook(one_channel(channel)["id"], d.get("fields"), seen=seen(d))}


@route("POST", r"/api/playbook/([\w-]+)/copy")
def copy_playbook(h, channel):
    source, = text_of(h.json(), "from")
    work.copy_playbook(one_channel(source)["id"], one_channel(channel)["id"])


@route("POST", r"/api/suggestions/(\d+)/(accept|here|dismiss)")
def decide(h, sid, what):
    work.decide(int(sid), what != "dismiss", what == "here")


@route("POST", r"/api/playbook/([\w-]+)/link")
def link_playbook(h, channel):
    other, = text_of(h.json(), "to")
    work.link(one_channel(channel)["id"], one_channel(other)["id"])


@route("POST", r"/api/playbook/([\w-]+)/unlink")
def unlink_playbook(h, channel):
    work.unlink(one_channel(channel)["id"])


@route("POST", r"/api/playbook/([\w-]+)/part")
def switch_part(h, channel):
    d = h.json()
    return {"version": work.switch(one_channel(channel)["id"], d.get("part"), d.get("shared") is True, d.get("text"), seen(d))}


@route("GET", r"/api/history/(playbook|idea)/([\w-]+)")
def history(h, kind, item):
    return {"rows": work.history(kind, item)}


@route("POST", r"/api/history/(\d+)/restore")
def restore_version(h, hid):
    return work.restore(int(hid))


def idea_card(i, results):
    return {**{k: i[k] for k in ("id", "channel", "title", "stage", "note", "link", "video", "updated", "created")}, "script": bool(i["script"]),
            "result": results.get(i["video"])}


@route("GET", "/api/ideas")
def ideas(h):
    work.link_uploads()
    chans = [stats.channel_card(c) for c in db.rows("SELECT * FROM channels ORDER BY added, id")]
    names = {c["id"]: brief.name(c) for c in chans}
    results = {v["id"]: {k: v[k] for k in ("verdict", "says", "times", "window")} for v in learn.results()["rows"]}
    return {"rows": [idea_card(i, results) for i in db.rows("SELECT * FROM ideas WHERE stage<>'dropped' ORDER BY updated DESC") if i["channel"] in names],
            "dropped": [idea_card(i, {}) for i in db.rows("SELECT * FROM ideas WHERE stage='dropped' ORDER BY updated DESC LIMIT 50") if i["channel"] in names],
            "stages": [{"key": k, "name": n} for k, n in work.STAGES], "ask": {c: brief.ask("ideas", n) for c, n in names.items()}}


@route("POST", "/api/ideas")
def add_idea(h):
    d = h.json()
    channel, title, note, link = text_of(d, "channel", "title", "note", "link")
    return {"id": work.add_idea(one_channel(channel)["id"], {"title": title, "note": note, "link": link})}


@route("GET", r"/api/ideas/(\d{1,9})")
def one_idea(h, iid):
    work.link_uploads()
    i = work.idea(int(iid))
    c = db.one("SELECT * FROM channels WHERE id=?", i["channel"])
    if not c:
        raise DeskError("This idea belongs to a channel that is not in Desk now. Connect the channel again to see it.", "idea", 404)
    used = {r["video"] for r in db.rows("SELECT video FROM ideas WHERE channel=? AND id<>? AND stage<>'dropped'", c["id"], i["id"])}
    result = next((v for v in learn.results(c["id"])["rows"] if v["id"] == i["video"]), None)
    return {**i, "title_of": c["title"], "colour": c["colour"], "site": c["site"], "version": work.version("idea", iid),
            "stages": [{"key": k, "name": n} for k, n in work.STAGES], "ask": brief.ask("script", i["id"]), "result": result,
            "playbook": work.has_playbook(c["id"]),
            "videos": [{"id": v["id"], "title": stats.short_title(v["title"])} for v in db.rows(
                "SELECT id, title FROM videos WHERE channel=? ORDER BY published DESC LIMIT 40", c["id"]) if v["id"] not in used]}


@route("POST", r"/api/ideas/(\d{1,9})")
def save_idea(h, iid):
    d = h.json()
    if not isinstance(d.get("fields"), dict):
        raise DeskError("Desk could not read that request.", "json")
    return {"version": work.save_idea(int(iid), d["fields"], seen=seen(d))}


@route("GET", "/api/research")
def read_research(h):
    c = one_channel(h.query.get("channel", ""))
    p = work.playbook(c["id"])
    return {"channel": c["id"], "title": c["title"], "site": c["site"], "rows": research.finds(c["id"]),
            "rivals": db.rows("SELECT id, site, title, handle, subs, checked, note FROM rivals WHERE channel=? ORDER BY title COLLATE NOCASE", c["id"]),
            "rules": {k: p[k] for k in ("times", "days", "formats", "topics")}, "checked": db.setting("researched", {}).get(c["id"]),
            "can_search": bool(db.one("SELECT 1 AS x FROM channels WHERE site='youtube' AND status='ok'")), "ask": brief.ask("ideas", brief.name(c))}


@route("POST", "/api/rivals")
def add_rival(h):
    channel, who = text_of(h.json(), "channel", "who")
    return {"id": research.add_rival(one_channel(channel)["id"], who)}


@route("POST", r"/api/rivals/(\d+)/remove")
def remove_rival(h, rid):
    research.remove_rival(int(rid))


@route("POST", "/api/research/check")
def check_rivals(h):
    channel, = text_of(h.json(), "channel")
    return {"found": research.check(one_channel(channel)["id"])}


@route("POST", "/api/research/search")
def search(h):
    channel, words = text_of(h.json(), "channel", "words")
    return research.search(one_channel(channel)["id"], words)


@route("POST", r"/api/finds/(save|hide)")
def settle_find(h, what):
    channel, video = text_of(h.json(), "channel", "video")
    return {"id": research.keep(channel, video)} if what == "save" else research.hide(channel, video)


@route("GET", "/api/results")
def results(h):
    pick = h.query.get("channel", "")
    c = db.one("SELECT * FROM channels WHERE id=?", pick)
    return {**learn.results(pick), "suggestions": work.suggestions(c["id"]) if c else [], "ask": c and brief.ask("lessons", brief.name(c))}


# ---- backup, health and updates

@route("GET", "/api/health")
def read_health(h):
    return {**health.checks(), "backup": backup.state()}


@route("POST", "/api/skill")
def renew_skill(h):
    from . import cli
    cli.add_skill(cli.SKILLS)


@route("POST", "/api/update")
def update(h):
    if h.server.busy():
        raise DeskError("Desk is still working. Try again when it is done.", "busy", 409)
    health.update()
    h.server.begin(stop_soon, h.server)


def stop_soon(server):
    time.sleep(1)  # the answer goes out first
    server.shutdown()


@route("POST", "/api/backup/on")
def backup_on(h):
    token, name = text_of(h.json(), "token", "name")
    return {"old": backup.connect(token, name or backup.NAME)["old"]}


@route("POST", "/api/backup/off")
def backup_off(h):
    backup.off()


@route("POST", "/api/backup/now")
def backup_now(h):
    return backup.now()


@route("GET", "/api/backup/days")
def backup_days(h):
    return {"rows": [{"day": f["day"], "size": f["size"]} for f in backup.days()]}


@route("POST", "/api/backup/restore")
def backup_restore(h):
    day, = text_of(h.json(), "day")
    if h.server.busy():
        raise DeskError("Desk is still working. Try again when the sync or upload has finished.", "busy", 409)
    backup.restore(day)


@route("POST", "/api/quit")
def quit_desk(h):
    if h.server.busy():
        raise DeskError("Desk is still working. It stops by itself when it is done.", "busy", 409)
    h.server.begin(h.server.shutdown)


def serve(port=8757):
    for p in [port, 0]:
        try:
            server = Desk(p)
            break
        except OSError:
            if not p:
                raise
    where = db.home() / "server.json"
    where.write_text(json.dumps({"port": server.port, "pid": os.getpid()}))
    print(f"Desk is running on this computer, port {server.port}.", flush=True)
    server.begin(actions.tidy)
    server.begin(server.look_after)
    server.begin(health.full_sync, not due())
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        where.unlink(missing_ok=True)
