"""A copy of Desk's database in the user's own private GitHub repository: one file for each day, for the last 30 days.

Sign-ins are never in it. The repository holds only backups and has no history of its own, so old files really go."""
import base64
import gzip
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

from . import DeskError, db, vault

HOST = "https://api.github.com"
NAME = "desk-backup"
DAYS = 30
BIGGEST = 40 * 1024 ** 2          # packed
UNPACKED = 2 * 1024 ** 3
FILE = re.compile(r"desk-(\d{4}-\d\d-\d\d)\.db\.gz")
MARK = "made-by-desk.json"
README = """# Desk backup

Made by [Desk](https://github.com/anurodhmohapatra/desk). Each file is a copy of Desk's database on one day: your numbers, playbooks, ideas,
scripts and comments. Your sign-ins are not in it.

Keep this repository **private**. To bring a backup back, open Desk, then Backup and health, and choose a day.
Do not add other files here. Desk replaces everything in this repository.
"""
_busy = threading.Lock()

# Tests point Desk at a stand-in GitHub on this computer. It can never be another computer.
_fake = os.environ.get("DESK_FAKE_GITHUB")
if _fake:
    if urlsplit(_fake).hostname != "127.0.0.1":
        raise SystemExit("DESK_FAKE_GITHUB must be on 127.0.0.1")
    HOST = _fake


# ---- GitHub

def _gh():
    """The sign-in of GitHub's own program, if the user has it. It is read each time and never kept or printed."""
    if HOST != "https://api.github.com":
        return None  # a stand-in must never see a real sign-in
    found = shutil.which("gh") or next((p for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh") if Path(p).exists()), None)
    if not found:
        return None
    try:
        r = subprocess.run([found, "auth", "token", "--hostname", "github.com"], capture_output=True, text=True, timeout=15,
                           **({"creationflags": 0x08000000} if os.name == "nt" else {}))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None


def _token():
    saved = vault.load("github")
    found = saved["token"] if saved else _gh()
    if not found:
        raise DeskError("Connect GitHub first.", "github", 401)
    return found


def _signed(token):
    def add(request):
        request.headers["Authorization"] = "Bearer " + token
        return request
    return add


def _call(method, path, token, ok404=False, raw=False, **body):
    try:
        # As `auth`, because a .netrc file on the computer would otherwise replace the header.
        r = requests.request(method, HOST + path, timeout=120, json=body or None, allow_redirects=False, auth=_signed(token), headers={
            "X-GitHub-Api-Version": "2022-11-28",
            "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json"})
    except requests.RequestException:
        raise DeskError("Desk could not reach GitHub. Check your internet connection.", "offline", 502) from None
    if ok404 and r.status_code == 404:
        return None
    if r.status_code == 401:
        raise DeskError("GitHub did not accept the sign-in. Connect GitHub again.", "github", 401)
    if r.status_code in (301, 302, 307, 308):
        raise DeskError("The backup repository was moved or renamed. Turn the backup off and on again.", "backup", 409)
    if not r.ok:
        try:
            why = r.json().get("message")
        except (ValueError, AttributeError):
            why = None
        if r.status_code in (403, 404):
            why = (why or "") + ". The token needs the “repo” permission."
        raise DeskError(f"GitHub said no: {why or r.status_code}", "backup", 502)
    return r.content if raw else (r.json() if r.content else {})


def _repository(token, conf):
    """The repository, only if it is still the same one and still private."""
    repo = _call("GET", f"/repos/{conf['owner']}/{conf['name']}", token, ok404=True)
    if not repo:
        raise DeskError("The backup repository is gone from GitHub. Turn the backup off and on again.", "backup", 404)
    if repo["id"] != conf["id"]:
        raise DeskError("There is a different repository under that name now, so Desk sent nothing.", "backup", 409)
    if repo.get("private") is not True:
        raise DeskError("The backup repository is not private any more, so Desk sent nothing. Make it private on GitHub.", "public", 409)
    return repo


def _files(token, repo):
    """(every file, the backups among them)"""
    where = f"/repos/{repo['full_name']}"
    ref = _call("GET", f"{where}/git/ref/heads/{repo['default_branch']}", token)
    tree = _call("GET", f"{where}/git/commits/{ref['object']['sha']}", token)["tree"]["sha"]
    files = _call("GET", f"{where}/git/trees/{tree}", token)["tree"]
    return files, [{"day": FILE.fullmatch(f["path"])[1], "sha": f["sha"], "size": f.get("size"), "path": f["path"]}
                   for f in files if f["type"] == "blob" and FILE.fullmatch(f["path"])]


# ---- turning it on and off

def connect(token=None, name=NAME):
    """Use, or make, a private repository. One with other things in it is refused, because a backup replaces everything."""
    name = str(name or NAME).strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", name) or name in (".", ".."):
        raise DeskError("A repository name has only letters, numbers, dots, dashes and underscores.", "backup")
    token = "".join(str(token or "").split())
    if token and not re.fullmatch(r"\w{20,255}", token):
        raise DeskError("That does not look like a GitHub token. Copy all of it.", "github")
    use = token or _token()
    owner = _call("GET", "/user", use)["login"]
    repo = _call("GET", f"/repos/{owner}/{name}", use, ok404=True)
    if not repo:
        repo = _call("POST", "/user/repos", use, name=name, private=True, auto_init=True, has_issues=False, has_wiki=False,
                     description="Private backups made by Desk")
        made, have = True, []
    else:
        made, have = False, []
    if repo.get("private") is not True:
        raise DeskError(f"Your repository {name} is public. Make it private, or choose another name.", "public", 409)
    if not made:
        try:
            files, have = _files(use, repo)
        except DeskError as e:
            if e.code != "backup":
                raise
            raise DeskError(f"Desk cannot use your repository {name}, perhaps because it is empty. Choose another name.", "backup", 409) from None
        if not any(f["path"] == MARK for f in files) and any(f["path"] != "README.md" for f in files):
            raise DeskError(f"Your repository {name} already has other files. Choose another name, because a backup replaces everything in it.",
                            "backup", 409)
    if token:
        vault.save("github", {"token": token})
    # With earlier backups in it, perhaps of another computer, nothing is sent by itself until the user has chosen.
    conf = {"owner": owner, "name": name, "id": repo["id"], "old": bool(have)}
    db.save_setting("backup", conf)
    return conf


def off():
    """Stop making backups. The repository and the files in it stay."""
    vault.forget("github")
    db.save_setting("backup", None)


def state():
    conf = db.setting("backup")
    return {"on": bool(conf), "gh": None if conf else bool(_gh()), "name": conf and conf["name"],
            "page": conf and f"https://github.com/{conf['owner']}/{conf['name']}", "last": conf and conf.get("last"), "old": bool(conf and conf.get("old")),
            "problem": conf and conf.get("problem"), "before": (db.home() / "before-restore.db").exists()}


# ---- making one

def snapshot():
    """The whole database, packed. Left out: upload addresses and file paths of this computer, and other channels' numbers,
    which YouTube allows for 30 days only and which Desk can look up again."""
    with tempfile.TemporaryDirectory(dir=db.home()) as folder:
        path = Path(folder) / "copy.db"
        with db.connect() as live:
            copy = sqlite3.connect(path)
            try:
                live.backup(copy)
                copy.execute("PRAGMA journal_mode=DELETE")
                copy.execute("UPDATE jobs SET session=NULL, path=NULL")
                copy.execute("DELETE FROM finds")
                copy.execute("UPDATE rivals SET subs=NULL")
                copy.execute("DELETE FROM settings WHERE name IN ('syncing', 'saved', 'backup', 'trouble', 'researched')")
                copy.commit()
                copy.execute("VACUUM")
            finally:
                copy.close()
        return gzip.compress(path.read_bytes(), 9, mtime=0)


def _mark():
    """Changes when the user's own work changes."""
    return db.one("SELECT coalesce(max(id), 0) AS id FROM history")["id"]


def now():
    """Send today's backup, in place of an earlier one from today."""
    conf = db.setting("backup")
    if not conf:
        raise DeskError("Turn the backup on first.", "backup")
    if not _busy.acquire(blocking=False):
        raise DeskError("A backup is already being made.", "busy", 409)
    try:
        token, mark = _token(), _mark()
        repo = _repository(token, conf)
        data = snapshot()
        if len(data) > BIGGEST:
            raise DeskError(f"The backup is {len(data) / 1e6:.0f} MB, which is too big for this.", "backup")
        where, today = f"/repos/{repo['full_name']}", date.today()
        _, have = _files(token, repo)
        oldest = str(today - timedelta(days=DAYS))
        keep = [f for f in have if f["day"] > oldest and f["day"] != str(today)]
        blob = lambda b: _call("POST", f"{where}/git/blobs", token, content=base64.b64encode(b).decode(), encoding="base64")["sha"]
        tree = [{"path": f["path"], "mode": "100644", "type": "blob", "sha": f["sha"]} for f in keep]
        tree += [{"path": p, "mode": "100644", "type": "blob", "sha": blob(b)} for p, b in (
            (f"desk-{today}.db.gz", data), ("README.md", README.encode()), (MARK, json.dumps({"format": 1}).encode()))]
        sha = _call("POST", f"{where}/git/trees", token, tree=tree)["sha"]
        # A commit without a parent: the repository keeps no history, so what is older than 30 days is no longer in it.
        commit = _call("POST", f"{where}/git/commits", token, message=f"Backup of {today}", tree=sha, parents=[])["sha"]
        _call("PATCH", f"{where}/git/refs/heads/{repo['default_branch']}", token, sha=commit, force=True)
        db.save_setting("backup", {**conf, "last": db.now(), "mark": mark, "problem": None, "old": False})
        return {"size": len(data)}
    except DeskError as e:
        if db.setting("backup"):
            db.save_setting("backup", {**conf, "problem": str(e)})
        raise
    finally:
        _busy.release()


def auto():
    """After a sync: once a day, and sooner when a playbook, idea or script has changed."""
    conf = db.setting("backup")
    if not conf:
        return []
    if conf.get("old"):
        return ["Your repository has earlier backups. Bring one back, or press Back up now."]
    age = datetime.now(timezone.utc) - db.when(conf["last"]) if conf.get("last") else None
    if age and age < timedelta(hours=20) and (conf.get("mark") == _mark() or age < timedelta(minutes=50)):
        return []
    try:
        now()
    except DeskError as e:
        return [] if e.code == "busy" else [str(e)]
    return []


# ---- bringing one back

def days():
    conf = db.setting("backup")
    if not conf:
        raise DeskError("Connect GitHub first.", "backup")
    token = _token()
    return sorted(_files(token, _repository(token, conf))[1], key=lambda f: f["day"], reverse=True)


def _unpack(data, path):
    d = zlib.decompressobj(31)
    try:
        with open(path, "wb") as f:
            size = 0
            while data:
                part = d.decompress(data, 1024 * 1024)
                size += len(part)
                if size > UNPACKED:
                    raise DeskError("That backup is too big.", "backup")
                f.write(part)
                data = d.unconsumed_tail
            if not d.eof:
                raise zlib.error
    except zlib.error:
        raise DeskError("That backup is damaged. Choose another day.", "backup") from None


def _check(path):
    """It must be a whole Desk database, with nothing in it that could run."""
    con = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        good = con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        kinds = con.execute("SELECT type, name FROM sqlite_master").fetchall()
    except sqlite3.DatabaseError:
        good, kinds = False, []
    finally:
        con.close()
    names = {n for t, n in kinds if t == "table"}
    if not good or not {"channels", "videos", "settings"} <= names or any(t in ("trigger", "view") for t, _ in kinds):
        raise DeskError("That backup is damaged. Choose another day.", "backup")


def _copy(source, target):
    a, b = sqlite3.connect(source, timeout=30), sqlite3.connect(target, timeout=30)
    try:
        a.backup(b)
    finally:
        a.close()
        b.close()


def restore(which):
    """Replace Desk's database with a backup. The one in use now is kept beside it, so this can be undone once."""
    from . import sync
    if sync.running() or db.one("SELECT 1 AS x FROM jobs WHERE state IN ('waiting','sending','finishing')"):
        raise DeskError("Desk is still working. Try again when the sync or upload has finished.", "busy", 409)
    live, before = db.home() / "desk.db", db.home() / "before-restore.db"
    keep = {k: db.setting(k) for k in ("backup", "open_in")}
    with tempfile.TemporaryDirectory(dir=db.home()) as folder:
        path = Path(folder) / "restored.db"
        if which == "before":
            if not before.exists():
                raise DeskError("There is nothing to go back to.", "backup", 404)
            shutil.copyfile(before, path)
        else:
            found = next((f for f in days() if f["day"] == which), None)
            if not found:
                raise DeskError("There is no backup of that day.", "backup", 404)
            conf = db.setting("backup")
            _unpack(_call("GET", f"/repos/{conf['owner']}/{conf['name']}/git/blobs/{found['sha']}", _token(), raw=True), path)
        _check(path)
        with db.connect():
            pass
        old = Path(folder) / "before.db"
        _copy(live, old)
        old.replace(before)
        if os.name != "nt":
            before.chmod(0o600)
        _copy(path, live)
    db._ready.discard(live)  # a backup from an older Desk may lack newer tables and columns
    with db.connect() as con:
        # An upload that was waiting then may have gone out since. Never send it again by itself.
        con.execute("UPDATE jobs SET state='cancelled', note='Stopped because a backup was brought back.' "
                    "WHERE state IN ('waiting','sending','finishing','planned')")
        for c in con.execute("SELECT id FROM channels").fetchall():
            if not vault.load(c["id"]):  # another computer: 30 days to sign in again, as after any ended sign-in
                con.execute("UPDATE channels SET status='signin', videos_at=? WHERE id=?", (db.now(), c["id"]))
        for k in ("syncing", "saved"):
            con.execute("DELETE FROM settings WHERE name=?", (k,))
    if keep["backup"]:
        keep["backup"] = {**keep["backup"], "old": False}
    for k, v in {**keep, "has_key": bool(vault.load("key"))}.items():
        db.save_setting(k, v)
