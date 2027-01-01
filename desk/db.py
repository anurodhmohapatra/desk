"""The SQLite file that holds everything Desk knows. Sign-ins are not in it: see vault.py."""
import json
import os
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS channels(
  id TEXT PRIMARY KEY, title TEXT, handle TEXT, subs INTEGER, uploads TEXT, colour INTEGER,
  status TEXT DEFAULT 'ok', note TEXT, language TEXT, totals TEXT, upto TEXT,
  added TEXT, videos_at TEXT, numbers_at TEXT, comments_at TEXT, site TEXT DEFAULT 'youtube');
CREATE TABLE IF NOT EXISTS videos(
  id TEXT PRIMARY KEY, channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
  title TEXT, description TEXT, tags TEXT, published TEXT, publish_at TEXT, privacy TEXT, seconds INTEGER,
  format TEXT, thumb TEXT, topics TEXT, views INTEGER, likes INTEGER, comments INTEGER, refreshed TEXT, link TEXT);
CREATE INDEX IF NOT EXISTS videos_channel ON videos(channel, published);
CREATE TABLE IF NOT EXISTS snapshots(
  video TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE, at TEXT, views INTEGER, PRIMARY KEY(video, at));
CREATE TABLE IF NOT EXISTS channel_days(
  channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE, day TEXT, views INTEGER, engaged INTEGER,
  minutes INTEGER, subs_gained INTEGER, subs_lost INTEGER, PRIMARY KEY(channel, day));
CREATE TABLE IF NOT EXISTS video_days(
  video TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE, day TEXT, views INTEGER, PRIMARY KEY(video, day));
CREATE TABLE IF NOT EXISTS video_numbers(
  video TEXT PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE, upto TEXT, views INTEGER, engaged INTEGER,
  minutes INTEGER, watched REAL, subs INTEGER, likes INTEGER, views28 INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS post_numbers(
  video TEXT PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE, at TEXT, reach INTEGER, saved INTEGER, shares INTEGER,
  follows INTEGER, watch_ms REAL, skipped REAL);
CREATE TABLE IF NOT EXISTS retention(
  video TEXT PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE, upto TEXT, points TEXT);
CREATE TABLE IF NOT EXISTS traffic(
  video TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE, source TEXT, views INTEGER, PRIMARY KEY(video, source));
CREATE TABLE IF NOT EXISTS subtitles(
  id TEXT PRIMARY KEY, video TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE, language TEXT, name TEXT,
  automatic INTEGER, srt TEXT, fetched TEXT);
CREATE TABLE IF NOT EXISTS subtitle_checks(
  video TEXT PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE, at TEXT);
CREATE TABLE IF NOT EXISTS reach(
  video TEXT, channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE, day TEXT, shown INTEGER,
  clicks REAL, PRIMARY KEY(video, day));
CREATE TABLE IF NOT EXISTS reach_reports(
  id TEXT PRIMARY KEY, channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE, day TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS comments(
  id TEXT PRIMARY KEY, channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE, video TEXT, author TEXT,
  text TEXT, at TEXT, reply TEXT, hidden INTEGER DEFAULT 0, seen TEXT);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE, created TEXT, state TEXT,
  sent INTEGER DEFAULT 0, size INTEGER, hash TEXT, path TEXT, details TEXT, session TEXT, video TEXT, note TEXT,
  owner TEXT, beat TEXT);
CREATE TABLE IF NOT EXISTS playbooks(channel TEXT PRIMARY KEY, updated TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS links(channel TEXT PRIMARY KEY, brand TEXT, shared TEXT);
CREATE TABLE IF NOT EXISTS ideas(
  id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL, created TEXT, updated TEXT, title TEXT, stage TEXT DEFAULT 'idea',
  note TEXT, script TEXT, caption TEXT, link TEXT, video TEXT);
CREATE TABLE IF NOT EXISTS history(
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, item TEXT, at TEXT, who TEXT, body TEXT);
CREATE INDEX IF NOT EXISTS history_item ON history(kind, item, id);
CREATE TABLE IF NOT EXISTS suggestions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE, created TEXT, who TEXT,
  field TEXT, text TEXT, instead TEXT, why TEXT, videos TEXT, state TEXT DEFAULT 'open');
CREATE TABLE IF NOT EXISTS rivals(
  id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE, site TEXT, ref TEXT,
  title TEXT, handle TEXT, subs INTEGER, uploads TEXT, added TEXT, checked TEXT, note TEXT, UNIQUE(channel, site, ref));
CREATE TABLE IF NOT EXISTS finds(
  channel TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE, video TEXT, site TEXT, rival TEXT, creator TEXT, subs INTEGER,
  title TEXT, thumb TEXT, link TEXT, published TEXT, format TEXT, seconds INTEGER, views INTEGER, likes INTEGER, comments INTEGER,
  usual INTEGER, others INTEGER, times REAL, rank REAL, via TEXT, at TEXT, state TEXT DEFAULT 'new', PRIMARY KEY(channel, video));
CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT);
"""
# Columns that came later, for a database made by an older Desk.
ADDED = [("channels", "site", "TEXT DEFAULT 'youtube'"), ("videos", "link", "TEXT")]
COLOURS = 8  # --c0 to --c7 in style.css


def home():
    if os.environ.get("DESK_HOME"):
        path = Path(os.environ["DESK_HOME"])
    elif sys.platform == "darwin":
        path = Path.home() / "Library/Application Support/Desk"
    elif sys.platform == "win32":
        path = Path(os.environ["LOCALAPPDATA"]) / "Desk"
    else:
        path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "desk"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def when(text):
    """A time stored by us or sent by YouTube or Instagram, as an aware datetime."""
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


_ready, _making = set(), threading.Lock()


def _prepare(path):
    """Create the tables once. Several parts of Desk, or two programs, may get here at the same moment."""
    with _making:
        if path in _ready and path.exists():
            return
        for turn in range(100):
            con = sqlite3.connect(path, timeout=30)
            try:
                con.execute("PRAGMA journal_mode=WAL")
                con.executescript(SCHEMA)
                con.execute("BEGIN IMMEDIATE")  # two programs at once: the second one finds the columns already there
                for table, name, kind in ADDED:
                    if name not in {r[1] for r in con.execute(f"PRAGMA table_info({table})")}:
                        con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                _part_colours(con)
                con.commit()
                break
            except sqlite3.OperationalError as e:
                if "locked" not in str(e) or turn == 99:
                    raise
                time.sleep(0.05)
            finally:
                con.close()
        if os.name != "nt":
            path.chmod(0o600)
        _ready.add(path)


@contextmanager
def connect():
    """One transaction. It is saved when the block ends well and undone when it fails."""
    path = home() / "desk.db"
    _prepare(path)
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def rows(sql, *args):
    with connect() as con:
        return [dict(r) for r in con.execute(sql, args)]


def one(sql, *args):
    found = rows(sql, *args)
    return found[0] if found else None


def run(sql, *args):
    with connect() as con:
        return con.execute(sql, args)


def put(con, table, row):
    """Insert a row, or change just these columns when its key is already there."""
    names = list(row)
    keys = [r["name"] for r in con.execute(f"PRAGMA table_info({table})") if r["pk"]]
    change = ", ".join(f"{n}=excluded.{n}" for n in names if n not in keys) or f"{keys[0]}=excluded.{keys[0]}"
    con.execute(f"INSERT INTO {table}({', '.join(names)}) VALUES({', '.join('?' * len(names))}) "
                f"ON CONFLICT({', '.join(keys)}) DO UPDATE SET {change}", [row[n] for n in names])


def _part_colours(con):
    """An older Desk had fewer colours, so two channels may share one. The one added later gets a free colour."""
    have = con.execute("SELECT id, colour FROM channels ORDER BY added, id").fetchall()
    free, seen = [c for c in range(COLOURS) if c not in {c for _, c in have}], set()
    for channel, c in have:
        if c in seen and free:
            con.execute("UPDATE channels SET colour=? WHERE id=?", (free.pop(0), channel))
        seen.add(c)


def colour(con, channel):
    """The colour a channel has, or for a new one the first that no other channel uses."""
    have = {r["id"]: r["colour"] for r in con.execute("SELECT id, colour FROM channels")}
    if channel in have:
        return have[channel]
    return next((c for c in range(COLOURS) if c not in have.values()), len(have) % COLOURS)


def setting(name, default=None):
    row = one("SELECT value FROM settings WHERE name=?", name)
    return json.loads(row["value"]) if row else default


def save_setting(name, value):
    with connect() as con:
        put(con, "settings", {"name": name, "value": json.dumps(value)})


def look(sql, limit=1000):
    """Any question, no changes: the file is opened read-only."""
    with connect():
        pass
    con = sqlite3.connect(f"{(home() / 'desk.db').as_uri()}?mode=ro", uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    # Without this, ATTACH could still create or change a different database file.
    con.set_authorizer(lambda action, *_: sqlite3.SQLITE_DENY if action in (24, 25) else sqlite3.SQLITE_OK)
    try:
        return [dict(r) for r in con.execute(sql).fetchmany(limit)]
    finally:
        con.close()
