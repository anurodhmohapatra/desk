"""Everything that changes something on YouTube or Instagram. The screens and the commands both come through here."""
import hashlib
import json
import mimetypes
import os
import re
import secrets
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from . import DeskError, db, google, instagram, sync

for _ending, _kind in ((".mkv", "video/x-matroska"), (".webm", "video/webm"), (".m4v", "video/x-m4v"), (".flv", "video/x-flv"),
                       (".avi", "video/x-msvideo"), (".wmv", "video/x-ms-wmv"), (".3gp", "video/3gpp")):
    mimetypes.add_type(_kind, _ending)  # not every computer knows these

CHUNK = int(os.environ.get("DESK_CHUNK", 8 * 1024 * 1024))
ACTIVE = ("planned", "waiting", "sending", "finishing")
LATE = timedelta(hours=1)  # a planned Reel is still posted when Desk wakes up this much too late
ME = f"{os.getpid()}-{secrets.token_hex(4)}"
WAIT = float(os.environ.get("DESK_WAIT", 15))  # seconds between looks at YouTube's processing


def channel_of(ref):
    """Find a channel by ID, @handle or name."""
    want = ref.lstrip("@").lower()
    found = [c for c in db.rows("SELECT * FROM channels") if
             want in (c["id"].lower(), (c["handle"] or "").lstrip("@").lower(), c["title"].lower())]
    if len(found) > 1:
        raise DeskError(f"Several channels are called {ref}. Use the full name: {', '.join(c['title'] for c in found)}",
                        "channel")
    if not found:
        names = ", ".join(c["handle"] or c["title"] for c in db.rows("SELECT * FROM channels")) or "none yet"
        raise DeskError(f"No channel called {ref}. Connected: {names}", "channel", 404)
    return found[0]


def video_of(ref):
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/|/video/|^)([\w-]{11})(?:$|[?&#/])", ref)
    row = db.one("SELECT * FROM videos WHERE id=?", m[1]) if m else None
    post = re.search(r"instagram\.com/(?:[\w.]+/)?(?:reels?|p)/([\w-]+)", ref)
    if not row and (post or re.fullmatch(r"\d{12,25}", ref)):
        row = db.one("SELECT * FROM videos WHERE id=? OR link LIKE ? ESCAPE '!'", ref,
                     f"%/{post[1].replace('_', '!_')}/%" if post else "")
    if not row:
        raise DeskError("Desk does not know this video. It must be on one of your channels. Try a sync first.",
                        "video", 404)
    return row


def is_instagram(channel):
    row = db.one("SELECT site FROM channels WHERE id=?", channel)
    return bool(row) and row["site"] == "instagram"


def can_write(channel):
    return bool(instagram.vault.load(channel)) if is_instagram(channel) else google.can_write(channel)


def only_youtube(v):
    if is_instagram(v["channel"]):
        raise DeskError("Instagram does not let other apps change this. Do it in the Instagram app.", "instagram")
    return v


def moment(text):
    """A future time in YouTube's form. A time without a zone is this computer's local time."""
    try:
        at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        raise DeskError("Write the time like 2027-01-03T10:00.", "time") from None
    at = at.astimezone(timezone.utc)
    if at < datetime.now(timezone.utc) + timedelta(minutes=5):
        raise DeskError("Pick a time at least 5 minutes from now.", "time")
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def check_text(title=None, description=None, tags=None):
    if title is not None:
        if not title.strip():
            raise DeskError("Write a title.", "title")
        if len(title) > 100:
            raise DeskError(f"The title has {len(title)} characters. YouTube allows 100.", "title")
    if description is not None and len(description.encode()) > 5000:
        raise DeskError("The description is too long for YouTube.", "description")
    if any(c in (title or "") + (description or "") for c in "<>"):
        raise DeskError("YouTube does not allow < or > in the title or description.", "title")
    # YouTube counts quotation marks around tags that have a space, and the commas between tags.
    if tags and sum(len(t) + (2 if " " in t else 0) for t in tags) + len(tags) - 1 > 500:
        raise DeskError("The tags are too long. YouTube allows 500 characters in all.", "tags")


def read_srt(data):
    """Subtitles as clean text, or a clear reason why they will not work."""
    if len(data) > 20 * 1024 * 1024:
        raise DeskError("That subtitle file is too big.", "srt")
    for code in (("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",)):
        try:
            text = data.decode(code)
        except UnicodeDecodeError:
            raise DeskError("Desk cannot read that subtitle file. Save it as UTF-8 and try again.", "srt") from None
    if not cues(text):
        raise DeskError("That is not an SRT subtitle file.", "srt")
    return text.replace("\r\n", "\n")


def cues(srt):
    """[(start in seconds, words)]"""
    stamp = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})\s*-->.*")
    out = []
    for block in re.split(r"\n\s*\n", srt.replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        for i, line in enumerate(lines[:3]):
            m = stamp.match(line.strip())
            if m:
                words = re.sub(r"<[^>]+>", "", " ".join(lines[i + 1:])).strip()
                if words:
                    out.append((int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4].ljust(3, "0")) / 1000, words))
                break
    return out


# ---- editing

def edit(video, title=None, description=None, tags=None, privacy=None):
    v = only_youtube(video_of(video))
    check_text(title, description, tags)
    if privacy not in (None, "public", "unlisted", "private"):
        raise DeskError("Who can see it must be public, unlisted or private.", "privacy")
    google.need_write(v["channel"])
    now = _live(v)
    body, parts = {"id": v["id"]}, []
    if title is not None or description is not None or tags is not None:
        # YouTube wipes whatever is left out, so send back everything that is already there.
        s = {k: now["snippet"][k] for k in ("title", "description", "tags", "categoryId", "defaultLanguage",
                                            "defaultAudioLanguage") if k in now["snippet"]}
        s.update({k: x for k, x in (("title", title), ("description", description), ("tags", tags)) if x is not None})
        if not s.get("defaultAudioLanguage"):
            spoken = _spoken(v, s.get("defaultLanguage"))
            if spoken:
                s["defaultAudioLanguage"] = spoken
        body["snippet"], parts = s, ["snippet"]
    if privacy is not None and privacy != now["status"]["privacyStatus"]:
        body["status"] = _status(now, privacyStatus=privacy)
        parts.append("status")
    if parts:
        sync.remember(body, google.write(v["channel"], "PUT", "data", "videos", body, part=",".join(parts)))
        sync.refresh_video(v["channel"], v["id"])
    return db.one("SELECT * FROM videos WHERE id=?", v["id"])


def set_time(video, at):
    """Move a waiting video to another time, or keep it private when `at` is None."""
    v = only_youtube(video_of(video))
    google.need_write(v["channel"])
    at = moment(at) if at else None
    now = _live(v)
    if now["status"]["privacyStatus"] != "private":
        raise DeskError("This video is already out, so it cannot be scheduled.", "time")
    body = {"id": v["id"], "status": _status(now, privacyStatus="private", **({"publishAt": at} if at else {}))}
    sync.remember(body, google.write(v["channel"], "PUT", "data", "videos", body, part="status"))
    sync.refresh_video(v["channel"], v["id"])
    return db.one("SELECT * FROM videos WHERE id=?", v["id"])


def _spoken(v, written):
    """The spoken language of a video that has none set. YouTube calls it English if an edit leaves it out, and refuses
    an empty one. The channel's usual language is the best guess, then the language of the video's title."""
    ids = [r["id"] for r in db.rows("SELECT id FROM videos WHERE channel=? AND id<>? ORDER BY published DESC LIMIT 50",
                                    v["channel"], v["id"])]
    items = google.get(v["channel"], "data", "videos", part="snippet", id=",".join(ids)).get("items", []) if ids else []
    usual = Counter(filter(None, (i["snippet"].get("defaultAudioLanguage") for i in items))).most_common(1)
    return usual[0][0] if usual else written


def _live(v):
    items = google.get(v["channel"], "data", "videos", part="snippet,status", id=v["id"]).get("items")
    if not items:
        raise DeskError("YouTube no longer has this video.", "videoNotFound", 404)
    return sync.newest(items)[0]


def _status(now, **change):
    keep = ("embeddable", "license", "publicStatsViewable", "selfDeclaredMadeForKids")
    return {**{k: now["status"][k] for k in keep if k in now["status"]}, **change}


def set_thumbnail(video, data, kind):
    v = only_youtube(video_of(video))
    _picture(kind)
    google.write(v["channel"], "POST", "upload", "thumbnails/set", data=data, headers={"Content-Type": kind},
                 videoId=v["id"], uploadType="media")
    sync.refresh_video(v["channel"], v["id"])


def _picture(kind):
    if kind not in ("image/jpeg", "image/png"):
        raise DeskError("The thumbnail must be a JPG or PNG picture.", "thumbnail")


def set_subtitles(video, data, language):
    v = only_youtube(video_of(video))
    _subtitles(v["channel"], v["id"], read_srt(data), language)
    db.save_setting("language", language)
    fetch_subtitles(v["id"], force=True)


def _subtitles(channel, video, text, language):
    if not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", language or ""):
        raise DeskError("Choose the language of the subtitles.", "language")
    tracks = google.get(channel, "data", "captions", part="snippet", videoId=video).get("items", [])
    same = [t for t in tracks if t["snippet"]["language"].lower() == language.lower() and
            t["snippet"]["trackKind"].lower() != "asr"]
    old = next((t for t in same if not t["snippet"].get("name")), same[0] if same else None)
    meta = {"id": old["id"]} if old else {"snippet": {"videoId": video, "language": language, "name": ""}}
    line = "desk" + secrets.token_hex(12)
    body = (f"--{line}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
            f"--{line}\r\nContent-Type: application/octet-stream\r\n\r\n{text}\r\n--{line}--\r\n").encode()
    google.write(channel, "PUT" if old else "POST", "upload", "captions", data=body, uploadType="multipart",
                 part="id" if old else "snippet", headers={"Content-Type": f"multipart/related; boundary={line}"})


def fetch_subtitles(video, force=False):
    """The words of a video, kept for the "what was being said" table. Asked for only when a video is opened."""
    v = video_of(video)
    if is_instagram(v["channel"]):
        return
    last = db.one("SELECT at FROM subtitle_checks WHERE video=?", v["id"])
    have = db.one("SELECT id FROM subtitles WHERE video=?", v["id"])
    if last and not force and last["at"] > sync.ago(25 if have else 1):
        return
    if not google.can_write(v["channel"]):
        return  # YouTube gives subtitles only to a full sign-in
    tracks = google.get(v["channel"], "data", "captions", part="snippet", videoId=v["id"]).get("items", [])
    own = [t for t in tracks if t["snippet"]["trackKind"].lower() != "asr"]
    save = []
    for t in own + [t for t in tracks if t not in own]:
        # All are listed, but only the first one's words are needed, and each download uses up some of the daily limit.
        srt = b"" if save else google.download(v["channel"], google.HOSTS["data"] + "captions/" + t["id"], tfmt="srt")
        save.append({"id": t["id"], "video": v["id"], "language": t["snippet"]["language"], "name": t["snippet"].get("name"),
                     "automatic": int(t["snippet"]["trackKind"].lower() == "asr"), "srt": srt.decode("utf-8-sig", "replace"),
                     "fetched": db.now()})
    with db.connect() as con:
        con.execute("DELETE FROM subtitles WHERE video=?", (v["id"],))
        for row in save:
            db.put(con, "subtitles", row)
        db.put(con, "subtitle_checks", {"video": v["id"], "at": db.now()})


# ---- comments

def comment_of(cid):
    row = db.one("SELECT * FROM comments WHERE id=?", cid)
    if not row:
        raise DeskError("Desk does not know this comment. Try a sync first.", "comment", 404)
    return row


def reply(cid, text):
    c = comment_of(cid)
    if not text.strip():
        raise DeskError("Write a reply first.", "reply")
    if is_instagram(c["channel"]):
        instagram.reply(c["channel"], cid, text.strip())
    else:
        google.write(c["channel"], "POST", "data", "comments",
                     {"snippet": {"parentId": cid, "textOriginal": text.strip()}}, part="snippet")
    db.run("UPDATE comments SET reply=? WHERE id=?", text.strip(), cid)


def hide(cid, hidden=True):
    c = comment_of(cid)
    if is_instagram(c["channel"]):
        instagram.hide(c["channel"], cid, hidden)
    else:
        google.write(c["channel"], "POST", "data", "comments/setModerationStatus", id=cid,
                     moderationStatus="rejected" if hidden else "published")
    db.run("UPDATE comments SET hidden=? WHERE id=?", int(hidden), cid)


# ---- uploading

def uploads_folder():
    path = db.home() / "uploads"
    path.mkdir(exist_ok=True, mode=0o700)
    return path


def fingerprint(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while part := f.read(1024 * 1024):
            h.update(part)
    return h.hexdigest()


def plan(details):
    """Check an upload completely before anything is sent. Returns what the user should look at once more."""
    d = {"tags": [], "description": "", "subtitles": [], "thumbnail": None, "ai": False, "at": None, **details}
    channel = channel_of(d.get("channel") or "")
    reel = channel["site"] == "instagram"
    if not reel:
        google.need_write(channel["id"])
    elif channel["status"] == "signin" or not can_write(channel["id"]):
        raise DeskError("The token of this Instagram account has ended. Give Desk a new one first.", "signin", 401)
    path = Path(d.get("video") or "")
    if not d.get("video") or not path.is_file():
        raise DeskError("Choose the video file.", "video")
    if not path.stat().st_size:
        raise DeskError("That video file is empty.", "video")
    kind = mimetypes.guess_type(path.name)[0] or ""
    if not kind.startswith("video/"):
        raise DeskError("That does not look like a video file.", "video")
    if reel:
        _check_reel(d, path, kind)
    else:
        check_text(d.get("title") or "", d["description"], d["tags"])
    if d.get("when") not in ("private", "now", "time"):
        raise DeskError("Choose when it goes out.", "when")
    if d["when"] == "time":
        d["at"] = moment(d["at"])
    else:
        d["at"] = None
    if not reel and not isinstance(d.get("kids"), bool):
        raise DeskError("Answer whether it is made for kids. YouTube needs this.", "kids")
    if d["thumbnail"]:
        if not Path(d["thumbnail"]).is_file():
            raise DeskError("Desk cannot find the thumbnail file.", "thumbnail")
        _picture(mimetypes.guess_type(d["thumbnail"])[0])
    used = set()
    for s in d["subtitles"]:
        if not Path(s["file"]).is_file():
            raise DeskError("Desk cannot find the subtitle file.", "srt")
        read_srt(Path(s["file"]).read_bytes())
        if not s.get("language"):
            raise DeskError("Choose the language of the subtitles.", "language")
        if s["language"] in used:
            raise DeskError("Two subtitle files have the same language.", "language")
        used.add(s["language"])
    code = fingerprint(path)
    before = db.one("SELECT * FROM jobs WHERE channel=? AND hash=? AND state NOT IN ('failed','cancelled') "
                    "ORDER BY id DESC", channel["id"], code)
    keep = {k: d[k] for k in ("title", "description", "tags", "when", "at", "ai", "thumbnail", "subtitles")}
    keep["kids"] = d.get("kids")
    keep["again"] = bool(d.get("again"))
    if d.get("idea"):
        keep["idea"] = d["idea"]
    return {"channel": channel["id"], "site": channel["site"], "channel_title": channel["title"], "file": path.name, "size": path.stat().st_size,
            "hash": code, "path": str(path.resolve()), "details": keep,
            "before": {"at": before["created"], "video": before["video"], "state": before["state"]} if before else None}


def _check_reel(d, path, kind):
    """Instagram's own rules for a Reel. Its caption is the description, or the title when there is no description."""
    caption = (d["description"] or d.get("title") or "").strip()
    if kind not in ("video/mp4", "video/quicktime", "video/x-m4v"):
        raise DeskError("Instagram takes only MP4 and MOV videos.", "video")
    if path.stat().st_size > 300 * 1024 ** 2:
        raise DeskError("That video is too big. Instagram allows 300 MB for a Reel.", "video")
    if len(caption) > 2200:
        raise DeskError(f"The caption has {len(caption)} characters. Instagram allows 2,200.", "description")
    if len(re.findall(r"#\w", caption)) > 30:
        raise DeskError("Instagram allows 30 hashtags in a caption.", "description")
    if d.get("when") == "private":
        raise DeskError("Instagram has no private Reels for other apps. Post it now, or choose a time.", "when")
    if d["thumbnail"] or d["subtitles"] or d["tags"]:
        raise DeskError("Thumbnails, subtitle files and tags are only for YouTube. Leave them out for a Reel.", "instagram")
    d["description"], d["title"] = caption, instagram.name_of(caption) if caption else path.stem[:100]


def start(details):
    p = plan(details)
    state = "planned" if p["site"] == "instagram" and p["details"]["when"] == "time" else "waiting"
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        same = con.execute("SELECT 1 FROM jobs WHERE channel=? AND hash=? AND state NOT IN ('failed','cancelled')",
                           (p["channel"], p["hash"])).fetchone()
        if same and not p["details"]["again"]:
            raise DeskError("This exact file was already uploaded to this channel. Nothing was sent.", "duplicate", 409)
        return con.execute("INSERT INTO jobs(channel, created, state, size, hash, path, details) VALUES(?,?,?,?,?,?,?)",
                           (p["channel"], db.now(), state, p["size"], p["hash"], p["path"],
                            json.dumps(p["details"], ensure_ascii=False))).lastrowid


def job(jid):
    row = db.one("SELECT * FROM jobs WHERE id=?", jid)
    if not row:
        raise DeskError("There is no such upload.", "job", 404)
    return row


def _set(jid, **change):
    db.run(f"UPDATE jobs SET {', '.join(k + '=?' for k in change)} WHERE id=?", *change.values(), jid)


def _claim(jid):
    """Make sure only one program works on an upload. A program that stopped loses its claim after two minutes."""
    old = (datetime.now(timezone.utc) - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    done = db.run("UPDATE jobs SET owner=?, beat=? WHERE id=? AND state IN ('waiting','sending','finishing') AND "
                  "(owner IS NULL OR owner=? OR beat<?)", ME, db.now(), jid, ME, old)
    return done.rowcount == 1


def work(jid):
    """Do one upload to the end. Safe to call again after a crash: it carries on where YouTube says it stopped."""
    if not _claim(jid):
        return job(jid)
    stop = threading.Event()

    def beat():
        while not stop.wait(20):
            _set(jid, beat=db.now())
    threading.Thread(target=beat, daemon=True).start()
    try:
        reel = is_instagram(job(jid)["channel"])
        if job(jid)["state"] in ("waiting", "sending"):
            (_send_reel if reel else _send_video)(jid)
        if job(jid)["state"] == "finishing":
            (_finish_reel if reel else _finish)(jid)
    except DeskError as e:
        if job(jid)["state"] == "finishing":  # the video itself is safely online
            _set(jid, state="done", note=str(e))
        elif e.code == "offline":
            _set(jid, note=str(e))  # stays active and is tried again
        else:
            _set(jid, state="failed", note=str(e))
            clean(job(jid))
    finally:
        stop.set()
        _set(jid, owner=None)
    return job(jid)


def _open_session(j):
    d = json.loads(j["details"])
    status = {"privacyStatus": "public" if d["when"] == "now" else "private", "selfDeclaredMadeForKids": d["kids"],
              "containsSyntheticMedia": d["ai"]}
    if d["when"] == "time":
        if db.when(d["at"]) < datetime.now(timezone.utc):
            raise DeskError("The time you chose has passed, so nothing was uploaded. Upload it again with a new time.", "time")
        status["publishAt"] = d["at"]
    body = {"snippet": {"title": d["title"], "description": d["description"], "tags": d["tags"]}, "status": status}
    try:
        r = google.write(j["channel"], "POST", "upload", "videos", body, raw=True, uploadType="resumable",
                         part="snippet,status", headers={
                             "X-Upload-Content-Length": str(j["size"]),
                             "X-Upload-Content-Type": mimetypes.guess_type(j["path"])[0] or "video/*"})
    except DeskError as e:
        if e.code == "unsure" or e.status >= 500:  # no video exists before its first byte, so trying again is safe
            raise requests.ConnectionError from None
        raise
    return google.trusted(r.headers["Location"])


def _put(j, url, data, span):
    return requests.put(google.trusted(url), data=data, timeout=300, headers={
        "Authorization": "Bearer " + google.token(j["channel"]), "Content-Range": f"bytes {span}/{j['size']}"})


def _where(j, url):
    """Ask YouTube how much it has. Returns (video or None, bytes received), or (None, None) for a dead session."""
    r = _put(j, url, b"", "*")
    if r.status_code in (200, 201):
        return r.json(), j["size"]
    if r.status_code == 308:
        got = r.headers.get("Range")
        return None, int(got.rsplit("-", 1)[1]) + 1 if got else 0
    if r.status_code in (404, 410):
        return None, None
    if r.status_code >= 500:
        raise requests.ConnectionError
    raise google.problem(r)


def _send_video(jid):
    j = job(jid)
    path = Path(j["path"])
    if not path.is_file() or path.stat().st_size != j["size"] or fingerprint(path) != j["hash"]:
        raise DeskError("The video file was moved or changed, so nothing more was sent. Upload it again.", "video")
    url, video, sent = j["session"], None, 0
    misses = 0
    while True:
        try:
            if url:
                video, sent = _where(j, url)
                if sent is None:
                    if j["sent"] >= j["size"]:
                        raise DeskError("YouTube stopped answering about this upload. Look at the channel before you "
                                        "upload it again.", "unsure")
                    url, sent = None, 0
            if not url:
                url = _open_session(j)
                _set(jid, session=url)
            _set(jid, state="sending", sent=sent, note=None)
            with open(path, "rb") as f:
                while not video:
                    if job(jid)["state"] == "cancelled":
                        requests.delete(google.trusted(url), timeout=30)
                        return
                    f.seek(sent)
                    data = f.read(CHUNK)
                    if sent + len(data) == j["size"]:
                        _set(jid, sent=j["size"])  # from here on YouTube may already have made the video
                    r = _put(j, url, data, f"{sent}-{sent + len(data) - 1}")
                    if r.status_code in (200, 201):
                        video = r.json()
                    elif r.status_code == 308:
                        got = r.headers.get("Range")
                        sent = int(got.rsplit("-", 1)[1]) + 1 if got else 0
                        _set(jid, sent=sent)
                        misses = 0
                    elif r.status_code >= 500:
                        raise requests.ConnectionError
                    else:
                        raise google.problem(r)
            break
        except requests.RequestException:
            misses += 1
            if misses > 5:
                raise DeskError("The connection to YouTube broke. Desk will carry on when it is back.", "offline") from None
            time.sleep(min(2 ** misses, 30) * WAIT / 15)
            j = job(jid)
    _set(jid, state="finishing", video=video["id"], sent=j["size"], note=None)


def _finish(jid):
    """Subtitles straight away, then the thumbnail, which a Short accepts only after processing."""
    j = job(jid)
    d, vid, notes = json.loads(j["details"]), j["video"], []
    d.setdefault("finished", [])

    def once(name, action):
        if name in d["finished"]:
            return
        try:
            action()
        except DeskError as e:
            notes.append(f"{name}: {e}")
        d["finished"].append(name)
        _set(jid, details=json.dumps(d, ensure_ascii=False))

    for s in d["subtitles"]:
        def send(s=s):
            _subtitles(j["channel"], vid, read_srt(Path(s["file"]).read_bytes()), s["language"])
        once(f"Subtitles ({s['language']})", send)
    if d["thumbnail"]:
        def picture():
            _wait_processed(j["channel"], vid)
            google.write(j["channel"], "POST", "upload", "thumbnails/set", data=Path(d["thumbnail"]).read_bytes(),
                         headers={"Content-Type": mimetypes.guess_type(d["thumbnail"])[0]}, videoId=vid, uploadType="media")
        once("Thumbnail", picture)
    try:
        sync.refresh_video(j["channel"], vid)
    except DeskError:
        pass  # the next sync brings it in
    if d["subtitles"]:
        db.save_setting("language", d["subtitles"][0]["language"])
    _set(jid, state="done", note="; ".join(notes) or None)
    clean(j)


# ---- posting a Reel. Instagram keeps an upload hidden until it is published, and publishing is the one step that must
# never happen twice.

def release():
    """Start the planned Reels whose time has come. Instagram cannot hold a Reel for later, so Desk does."""
    for j in db.rows("SELECT * FROM jobs WHERE state='planned'"):
        late = datetime.now(timezone.utc) - db.when(json.loads(j["details"])["at"])
        if late > LATE:
            done = db.run("UPDATE jobs SET state='failed', note=? WHERE id=? AND state='planned'",
                          "Desk was not running at that time, so nothing was posted. Upload it again.", j["id"])
            if done.rowcount:
                clean(j)
        elif late >= timedelta(0):
            db.run("UPDATE jobs SET state='waiting' WHERE id=? AND state='planned'", j["id"])


def plan_time(jid, at):
    """Move a planned Reel to another time."""
    j, at = job(jid), moment(at)
    details = json.dumps({**json.loads(j["details"]), "at": at}, ensure_ascii=False)
    if not db.run("UPDATE jobs SET details=? WHERE id=? AND state='planned'", details, jid).rowcount:
        raise DeskError("This Reel is already on its way, so its time cannot be changed.", "job", 409)


class _Stopped(Exception):
    pass


class _Rest:
    """The part of a file that Instagram does not have yet. Counts what was sent, and stops when the user says so."""

    def __init__(self, jid, file, sent, size):
        self.jid, self.file, self.sent, self.left, self.noted = jid, file, sent, size - sent, sent
        file.seek(sent)

    def __len__(self):
        return self.left

    def read(self, n=-1):
        if self.sent - self.noted >= min(CHUNK, 512 * 1024):  # not at every small piece, which would be slow
            if job(self.jid)["state"] == "cancelled":
                raise _Stopped
            _set(self.jid, sent=self.sent)
            self.noted = self.sent
        data = self.file.read(CHUNK if n is None or n < 0 else min(n, CHUNK))
        self.sent += len(data)
        self.left -= len(data)
        return data

    def __iter__(self):
        while data := self.read():
            yield data


def _send_reel(jid):
    j = job(jid)
    d, account, path = json.loads(j["details"]), j["channel"], Path(j["path"])
    if d.get("publishing"):  # Desk stopped in the middle of publishing
        return _published(jid, d)
    if not path.is_file() or path.stat().st_size != j["size"] or fingerprint(path) != j["hash"]:
        raise DeskError("The video file was moved or changed, so nothing was posted. Upload it again.", "video")
    place, misses, end, before = json.loads(j["session"]) if j["session"] else None, 0, None, None
    while True:
        try:
            if not place:
                place = instagram.new_reel(account, d["description"], d["ai"])
                _set(jid, session=json.dumps(place), sent=0)
            state, got, why = instagram.reel_state(account, place["id"])
            if state == "EXPIRED":  # Instagram keeps an unfinished upload for 24 hours
                place = None
                continue
            if state == "ERROR":
                raise DeskError(f"Instagram could not use this video. {why}".strip(), "processing")
            if state == "FINISHED":
                break
            if got < j["size"]:
                if job(jid)["state"] == "cancelled":
                    return
                if before == (place["id"], got):  # sent, but Instagram does not count it yet
                    before = None
                    raise DeskError("Instagram has not taken the video yet.", "offline")
                before = place["id"], got
                _set(jid, state="sending", sent=got, note=None)
                with open(path, "rb") as f:
                    instagram.send_reel(account, place["url"], _Rest(jid, f, got, j["size"]), got, j["size"])
                _set(jid, sent=j["size"])
                continue
            _set(jid, sent=j["size"])
            end = end or time.time() + 1800
            if time.time() > end:
                raise DeskError("Instagram is taking too long to prepare this video, so it was not posted.", "processing")
            time.sleep(WAIT)
        except _Stopped:
            return
        except (requests.RequestException, DeskError) as e:
            if isinstance(e, DeskError) and e.code not in ("unsure", "offline"):
                raise
            misses += 1  # nothing is visible on Instagram yet, so every step up to here is safe to repeat
            if misses > 5:
                raise DeskError("The connection to Instagram broke. Desk will carry on when it is back.", "offline") from None
            time.sleep(min(2 ** misses, 30) * WAIT / 15)
    if d["when"] == "time" and datetime.now(timezone.utc) - db.when(d["at"]) > LATE:
        raise DeskError("Sending this took until more than an hour after its time, so nothing was posted. Upload it again.", "time")
    d["publishing"] = True
    if not db.run("UPDATE jobs SET details=?, sent=size, state='sending' WHERE id=? AND state IN ('waiting','sending')",
                  json.dumps(d, ensure_ascii=False), jid).rowcount:
        return  # stopped just in time
    try:
        media = instagram.publish_reel(account, place["id"])
    except DeskError as e:
        if e.code != "unsure":
            raise
        return _published(jid, d)
    _set(jid, state="finishing", video=media, note=None)


def _published(jid, d):
    """The answer to publishing was lost. Ask Instagram what happened, and never publish again."""
    j = job(jid)
    place = json.loads(j["session"])
    for _ in range(10):
        try:
            state = instagram.reel_state(j["channel"], place["id"])[0]
        except DeskError as e:
            if e.code == "offline":
                raise  # asked again later
            break  # whatever the problem is, the Reel may be posted already
        if state == "PUBLISHED":
            return _set(jid, state="finishing", note=None)
        time.sleep(WAIT)
    raise DeskError("Instagram did not say whether this Reel was posted. Look at your profile before you post it again.",
                    "unsure")


def _finish_reel(jid):
    j = job(jid)
    try:
        if j["video"]:
            instagram.refresh_post(j["channel"], j["video"])
        else:
            instagram.posts(j["channel"])
    except DeskError:
        pass  # the next sync brings it in
    _set(jid, state="done", note=None)
    clean(j)


def _wait_processed(channel, vid, limit=1800):
    end = time.time() + limit
    while time.time() < end:
        items = google.get(channel, "data", "videos", part="processingDetails", id=vid).get("items", [])
        state = items[0].get("processingDetails", {}).get("processingStatus") if items else None
        if state == "succeeded":
            return
        if state in ("failed", "terminated"):
            raise DeskError("YouTube could not process the video.", "processing")
        time.sleep(WAIT)
    raise DeskError("YouTube is still processing the video. Add the thumbnail later from the video's page.", "processing")


def clean(j):
    """Delete Desk's own copies of the files. Files elsewhere on the computer are never touched."""
    d, own = json.loads(j["details"]), uploads_folder().resolve()
    for name in [j["path"], d.get("thumbnail"), *[s["file"] for s in d.get("subtitles", [])]]:
        if name and Path(name).resolve().parent == own:
            Path(name).unlink(missing_ok=True)


def tidy():
    """Delete files that were handed over but never uploaded, once they are two days old."""
    active = " ".join(j["path"] + j["details"] for j in db.rows(
        "SELECT path, details FROM jobs WHERE state IN ('planned','waiting','sending','finishing')"))
    for f in uploads_folder().iterdir():
        if f.name not in active and time.time() - f.stat().st_mtime > 2 * 86400:
            f.unlink(missing_ok=True)


def cancel(jid):
    done = db.run("UPDATE jobs SET state='cancelled', note=NULL WHERE id=? AND state IN ('planned','waiting','sending') "
                  "AND sent<size", jid)
    if not done.rowcount:
        raise DeskError("This upload can no longer be stopped.", "job", 409)
    clean(job(jid))


def remove_channel(channel):
    c = channel_of(channel)
    for j in db.rows("SELECT * FROM jobs WHERE channel=?", c["id"]):
        if j["state"] in ACTIVE:
            raise DeskError("A video is still uploading to this channel. Wait for it, or stop it first.", "job", 409)
    if c["site"] == "instagram":
        instagram.vault.forget(c["id"])
    else:
        google.forget(c["id"])
    db.run("DELETE FROM channels WHERE id=?", c["id"])
