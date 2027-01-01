"""Is everything still working? Checks in plain words, the chores after a sync, and updating Desk."""
import hashlib
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from . import DeskError, __version__, backup, db, learn, research, sync

LATEST = "https://raw.githubusercontent.com/anurodhmohapatra/desk/main/desk/__init__.py"
if backup._fake:
    LATEST = backup._fake + "/latest"


def _numbers(text):
    return tuple(int(x) for x in re.findall(r"\d+", text)[:4])


def look_for_update():
    """Once a day. It fetches one small public file and sends nothing about the user."""
    kept = db.setting("latest") or {}
    if kept.get("at", "") > sync.ago(.9):
        return
    try:
        r = requests.get(LATEST, timeout=15)
        found = re.search(r'__version__ = "(\d+(?:\.\d+){1,3})"', r.text) if r.ok else None
    except requests.RequestException:
        found = None
    if found:
        db.save_setting("latest", {"at": db.now(), "version": found[1]})


def newer():
    latest = (db.setting("latest") or {}).get("version")
    return latest if latest and _numbers(latest) > _numbers(__version__) else None


def chores():
    """What follows a sync. One part that fails does not stop the others, and the problem is shown under Backup and health."""
    trouble = {}
    for name, job in (("Research", research.refresh), ("Results", learn.tidy), ("Backup", backup.auto), ("Updates", look_for_update),
                      ("Claude skill", fresh_skill)):
        try:
            notes = job()
            if isinstance(notes, list) and notes:
                trouble[name] = "; ".join(notes)
        except DeskError as e:
            trouble[name] = str(e)
        except Exception as e:  # a mistake in one chore must not end the program that keeps the numbers fresh
            print(f"{name}: {type(e).__name__}: {e}", file=sys.stderr)
            trouble[name] = "Something went wrong inside Desk. The details are in Desk's log."
    db.save_setting("trouble", trouble)
    return trouble


def full_sync(quick=False, only=None):
    result = sync.sync(quick, only)
    if result is not None:
        chores()
    return result


# ---- the Claude skill keeps up with Desk

def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def skill_state():
    """'missing', 'current', 'old' (made by Desk) or 'changed' (by someone else)."""
    from . import cli
    file = Path(cli.SKILLS).expanduser() / "desk" / "SKILL.md"
    if not file.exists():
        return "missing"
    text = file.read_text(encoding="utf-8")
    return "current" if text == cli.skill_text() else "old" if _hash(text) == db.setting("skill") else "changed"


def fresh_skill():
    """After an update, renew the skill that Desk itself put there. One that somebody changed is left alone."""
    from . import cli
    if skill_state() == "old":
        cli.add_skill(cli.SKILLS)


# ---- what the screen shows

def checks():
    """[{name, ok, text, go?}]"""
    out = []

    def add(name, ok, text, go=None):
        out.append({"name": name, "ok": ok, "text": text, "go": go})

    for c in db.rows("SELECT * FROM channels ORDER BY added"):
        if c["status"] != "ok":
            add(c["title"], False, "The sign-in has ended. Connect it again.", "/setup/instagram" if c["site"] == "instagram" else "/setup/channels")
        else:
            add(c["title"], not c["note"], c["note"] or "Connected and up to date.")
    synced = db.setting("synced")
    fresh = bool(synced) and datetime.now(timezone.utc) - db.when(synced) < timedelta(hours=36)
    add("Numbers", fresh, "Fetched in the last day and a half." if fresh else "Not fetched for a while. Press Sync now in the settings menu.")
    bad = db.rows("SELECT r.title, c.title AS own, r.note FROM rivals r JOIN channels c ON c.id=r.channel WHERE r.note IS NOT NULL AND r.note NOT LIKE 'Too few%'")
    if db.one("SELECT 1 AS x FROM rivals"):
        add("Research", not bad, f"{bad[0]['title']}, followed for {bad[0]['own']}: {bad[0]['note']}" if bad else "Every channel you follow could be read.",
            "/research" if bad else None)
    b = backup.state()
    add("Backup", b["on"] and not b["problem"] and bool(b["last"]), b["problem"] or ("Saved on GitHub." if b["last"] else
        "Your repository has earlier backups. Bring one back, or press Back up now." if b["old"] else "On, but nothing has been saved yet." if b["on"] else "Off. If this computer is lost, your playbooks and scripts are lost too."))
    skill = skill_state()
    add("Claude", skill == "current", {"missing": "Claude does not know Desk yet. Add the skill.", "current": "Claude knows how to work with this Desk.",
                                       "old": "Claude has an older description of Desk. Renew it.",
                                       "changed": "Claude has a different description of Desk. Renew it. The one there now is kept beside it."}[skill])
    new = newer()
    add("Version", not new, f"Desk {new} is out. You have {__version__}." if new else f"Desk {__version__}.")
    for name, text in (db.setting("trouble") or {}).items():
        if name not in ("Research", "Backup"):
            add(name, False, text)
    return {"checks": out, "skill": skill, "newer": new, "version": __version__}


def update():
    """Fetch the newest Desk the way it was installed. The user's own data is in another folder and is not touched."""
    uv = shutil.which("uv") or next((str(p) for p in (Path.home() / ".local/bin/uv", Path("/opt/homebrew/bin/uv"), Path("/usr/local/bin/uv"))
                                     if p.exists()), None)
    if not uv or "tools" not in Path(sys.prefix).parts:
        raise DeskError("This Desk was not installed with uv, so it cannot update itself. Update it the way you installed it.", "update")
    try:
        r = subprocess.run([uv, "tool", "upgrade", "desk"], capture_output=True, text=True, timeout=300,
                           **({"creationflags": 0x08000000} if os.name == "nt" else {}))
    except (OSError, subprocess.SubprocessError):
        raise DeskError("The update did not finish. Nothing of yours was changed. Try again later.", "update") from None
    if r.returncode:
        raise DeskError("The update did not work, and your Desk is as it was. In a terminal, run: uv tool upgrade desk", "update")
    return r.stderr.strip() or r.stdout.strip()
