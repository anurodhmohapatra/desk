"""Everything that talks to Instagram: the token, the calls, and bringing the numbers into the database.

It uses Meta's Graph API with a token the user makes in their own Meta app ("API setup with Unified login"). That needs a
business portfolio, which is free, and no Facebook Page."""
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests

from . import DeskError, db, vault

VERSION = "v27.0"
HOSTS = {"graph": "https://graph.facebook.com/", "upload": "https://rupload.facebook.com/"}
PACIFIC = ZoneInfo("America/Los_Angeles")  # Instagram's daily numbers count days in this time
PER_SYNC = 50     # posts whose numbers are asked for in one sync. Older ones take turns
TALKING = 25      # newest posts with comments whose comments are read
FOLLOW_DAYS = 35  # posts younger than this are counted in every sync

# Tests point Desk at a stand-in Instagram on this computer. It can never be another computer.
_fake = os.environ.get("DESK_FAKE_META")
if _fake:
    if urlsplit(_fake).hostname != "127.0.0.1":
        raise SystemExit("DESK_FAKE_META must be on 127.0.0.1")
    HOSTS = {k: f"{_fake}/{k}/" for k in HOSTS}


def trusted(url):
    """The upload address comes from Meta's answer. Never send a token anywhere else."""
    if not str(url).startswith(HOSTS["upload"]):
        raise DeskError("Instagram sent an unexpected address, so Desk stopped.", "address")
    return url


# ---- calls

def problem(r):
    try:
        error = r.json()["error"]
        code, sub = error.get("code"), error.get("error_subcode")
        message = error.get("error_user_msg") or error.get("message") or ""
    except (ValueError, KeyError, TypeError, AttributeError):
        code, sub, message = None, None, ""
    if code == 190:
        return DeskError("This Instagram token has ended. Make a new one and give it to Desk.", "signin", 401)
    if sub == 2207042:
        return DeskError("This account has reached Instagram's posting limit for today. Try again tomorrow.", "postlimit", 429)
    if code in (4, 17, 32, 613, 80002):
        return DeskError("Instagram asks Desk to slow down. Try again in an hour.", "limit", 429)
    if code == 10 or code is not None and 200 <= code < 300:
        return DeskError(f"Your Instagram token does not allow this. Add the permission in your Meta app and make a new "
                         f"token. Instagram said: {message}", "permission", 403)
    return DeskError(f"Instagram said no: {message or r.status_code}", "metric" if code == 100 else "instagram", r.status_code)


def _send(method, path, token, tries=1, **params):
    """One call. The token goes in a header, so it never appears in an address."""
    for turn in range(tries):
        last = turn == tries - 1
        try:
            r = requests.request(method, f"{HOSTS['graph']}{VERSION}/{path}", timeout=60,
                                 headers={"Authorization": "Bearer " + token},
                                 **{"params" if method == "GET" else "data": params})
        except requests.RequestException:
            if not last:
                time.sleep(2 ** turn)
                continue
            if method == "GET":
                raise DeskError("Desk could not reach Instagram. Check your internet connection.", "offline", 502) from None
            raise DeskError("Instagram did not answer, so this may or may not have gone through. Sync and look before "
                            "you try again.", "unsure", 502) from None
        if r.status_code >= 500 and not last:
            time.sleep(2 ** turn)
            continue
        if not r.ok:
            if r.status_code >= 500 and method != "GET":
                raise DeskError("Instagram had a problem, so this may or may not have gone through. Sync and look before "
                                "you try again.", "unsure", 502)
            raise problem(r)
        return r.json()


def token(account):
    saved = vault.load(account)
    if not saved:
        raise DeskError("Give Desk a new token for this Instagram account.", "signin", 401)
    return saved["token"]


def _call(method, account, path, tries=1, **params):
    try:
        return _send(method, path, token(account), tries, **params)
    except DeskError as e:
        if e.code == "signin":
            db.run("UPDATE channels SET status='signin' WHERE id=?", account)
        raise


def get(account, path, **params):
    return _call("GET", account, path, tries=3, **params)


def write(account, path, **params):
    """A change on Instagram. Sent once only, so a slow answer can never post something twice."""
    return _call("POST", account, path, **params)


def pages(ask, limit=100):
    """All items of a list. Meta's own "next" address holds the token, so only its marker is used."""
    items, after = [], {}
    for _ in range(limit):
        data = ask(**after)
        items += data.get("data", [])
        paging = data.get("paging", {})
        if not paging.get("next") or not paging.get("cursors", {}).get("after"):
            break
        after = {"after": paging["cursors"]["after"]}
    return items


# ---- connecting

PROFILE = "id,username,name,followers_count"


def connect(text):
    """Save the token for every Instagram account it opens, and return their IDs."""
    text = "".join(str(text).split())
    if not text:
        raise DeskError("Paste the token first.", "token")
    if not re.fullmatch(r"[\w.|-]{20,}", text):
        raise DeskError("That does not look like a token. Copy all of it from Meta's page.", "token")
    if text.startswith("IG"):
        raise DeskError("That token is for Meta's other login. In your Meta app, open the tab called API setup with "
                        "Unified login and generate the token there.", "token")
    try:
        found = pages(lambda **after: _send("GET", "me/assigned_instagram_accounts", text, 3, fields="id,username", **after))
        people = [_send("GET", a["id"], text, 3, fields=PROFILE) for a in found]
    except DeskError as e:
        if e.code == "signin":
            raise DeskError("Instagram did not accept that token. Copy it again, or generate a new one.", "token") from None
        raise
    if not people:
        raise DeskError("That token opens no Instagram account. When you generate it, choose your professional account.",
                        "noaccount")
    for p in people:
        vault.save(p["id"], {"token": text})
        with db.connect() as con:
            old = con.execute("SELECT 1 FROM channels WHERE id=?", (p["id"],)).fetchone()
            _profile(con, p, colour=db.colour(con, p["id"]), status="ok", note=None, **({} if old else {"added": db.now()}))
    return [p["id"] for p in people]


def _profile(con, p, **more):
    # The same name is often used on YouTube too, so say which one this is.
    db.put(con, "channels", {"id": p["id"], "site": "instagram", "title": f"{p.get('name') or p['username']} on Instagram",
                             "handle": "@" + p["username"], "subs": p.get("followers_count"), **more})


# ---- reading

FIELDS = ("id,caption,media_type,media_product_type,permalink,thumbnail_url,media_url,timestamp,like_count,comments_count")
REEL = "views,reach,saved,shares,ig_reels_avg_watch_time,reels_skip_rate"
POST = "views,reach,saved,shares,follows"
BASIC = "views,reach,saved,shares"
STOP = ("signin", "offline", "limit", "permission")  # problems that the next call would have too


def stamp(text):
    """Instagram's times end in +0000, which older Pythons cannot read."""
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def name_of(caption, reel=True):
    """Instagram posts have no title, so the first line of the caption stands in for it."""
    line = next((x.strip() for x in (caption or "").splitlines() if x.strip()), "")
    return (line[:99] + "…" if len(line) > 100 else line) or ("Reel" if reel else "Post") + " without a caption"


def media_row(account, m, at):
    reel = m.get("media_product_type") == "REELS"
    picture = m.get("thumbnail_url") or (m.get("media_url") if m.get("media_type") != "VIDEO" else None)
    return {"id": m["id"], "channel": account, "title": name_of(m.get("caption"), reel), "description": m.get("caption") or "",
            "tags": "[]", "published": stamp(m["timestamp"]), "privacy": "public", "format": "R" if reel else "P",
            "thumb": picture, "topics": "[]", "likes": m.get("like_count"), "comments": m.get("comments_count"),
            "link": m.get("permalink"), "refreshed": at}


def _gone(account, media):
    try:
        get(account, media, fields="id")
    except DeskError as e:
        if e.code in STOP:
            raise
        return e.code == "metric"  # Meta's code 100: there is no such thing
    return False


def posts(account):
    me = get(account, account, fields=PROFILE)
    found = pages(lambda **after: get(account, f"{account}/media", fields=FIELDS, limit=100, **after))
    at = db.now()
    # Deleting a post here also deletes its history, so ask about each missing one. A Reel from the last hour may only be
    # too new for Instagram's list.
    hour = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    known = {r["id"] for r in db.rows("SELECT id FROM videos WHERE channel=? AND published<?", account, hour)}
    gone = [(i,) for i in known - {m["id"] for m in found} if _gone(account, i)]
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if not con.execute("SELECT 1 FROM channels WHERE id=?", (account,)).fetchone():
            raise DeskError("This account was removed from Desk.", "removed")  # saving it now would bring it back
        _profile(con, me, status="ok", videos_at=at)
        for m in found:
            db.put(con, "videos", media_row(account, m, at))
        con.executemany("DELETE FROM videos WHERE id=?", gone)


def refresh_post(account, media):
    """One post, right after Desk made it."""
    m = get(account, media, fields=FIELDS)
    with db.connect() as con:
        db.put(con, "videos", media_row(account, m, db.now()))


def _values(answer):
    out = {}
    for d in answer.get("data", []):
        values = d.get("values") or [{}]
        out[d["name"]] = d["total_value"].get("value") if d.get("total_value") else values[0].get("value")
    return out


def _count(account, v):
    """The numbers of one post. One metric that Instagram does not have for a post spoils the whole answer, so ask again
    with fewer. A post from before the account was professional has no numbers at all."""
    for metrics in (REEL if v["format"] == "R" else POST, BASIC):
        try:
            return v["id"], _values(get(account, f"{v['id']}/insights", metric=metrics))
        except DeskError as e:
            if e.code in STOP:
                raise
    return v["id"], {}


def views(account):
    recent = (datetime.now(timezone.utc) - timedelta(days=FOLLOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    todo = db.rows("SELECT v.id, v.format FROM videos v LEFT JOIN post_numbers p ON p.video=v.id WHERE v.channel=? "
                   "ORDER BY v.published>=? DESC, CASE WHEN v.published>=? THEN v.published END DESC, coalesce(p.at, ''), "
                   "v.published DESC LIMIT ?", account, recent, recent, PER_SYNC)
    at = db.now()
    with ThreadPoolExecutor(4) as pool:
        for vid, x in pool.map(lambda v: _count(account, v), todo):
            with db.connect() as con:
                if not con.execute("SELECT 1 FROM videos WHERE id=?", (vid,)).fetchone():
                    continue
                db.put(con, "post_numbers", {
                    "video": vid, "at": at, "reach": x.get("reach"), "saved": x.get("saved"), "shares": x.get("shares"),
                    "follows": x.get("follows"), "watch_ms": x.get("ig_reels_avg_watch_time"), "skipped": x.get("reels_skip_rate")})
                if x.get("views") is not None:
                    con.execute("UPDATE videos SET views=? WHERE id=?", (x["views"], vid))
                    db.put(con, "snapshots", {"video": vid, "at": at, "views": x["views"]})


def comments(account):
    me = db.one("SELECT handle FROM channels WHERE id=?", account)["handle"].lstrip("@")
    at = db.now()
    for v in db.rows("SELECT id FROM videos WHERE channel=? AND comments>0 ORDER BY published DESC LIMIT ?", account, TALKING):
        try:
            found = pages(lambda **after: get(account, f"{v['id']}/comments", limit=50, **after,
                                              fields="id,text,timestamp,username,hidden,replies{id,text,username,timestamp}"), 10)
        except DeskError as e:
            if e.code in STOP:
                raise
            continue  # one post with a problem does not stop the rest
        with db.connect() as con:
            for c in found:
                if c.get("username") == me:
                    continue  # the account's own comment needs no reply
                mine = sorted((r for r in c.get("replies", {}).get("data", []) if r.get("username") == me),
                              key=lambda r: r["timestamp"])
                db.put(con, "comments", {
                    "id": c["id"], "channel": account, "video": v["id"], "author": "@" + (c.get("username") or "unknown"),
                    "text": c.get("text") or "", "at": stamp(c["timestamp"]), "reply": mine[-1]["text"] if mine else None,
                    "hidden": int(bool(c.get("hidden"))), "seen": at})
            con.execute("DELETE FROM comments WHERE video=? AND seen<?", (v["id"], at))
    db.run("DELETE FROM comments WHERE channel=? AND video IN (SELECT id FROM videos WHERE comments=0)", account)
    db.run("UPDATE channels SET comments_at=? WHERE id=?", at, account)


def numbers(account):
    """The whole account: the last 28 days, and the views of each of the last 8 days."""
    today = datetime.now(PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0)
    edge = lambda days: int((today - timedelta(days=days)).timestamp())
    ask = lambda metric, a, b: _values(get(account, f"{account}/insights", metric=metric, period="day",
                                           metric_type="total_value", since=edge(a), until=edge(b)))
    total = ask("views,reach", 28, 0)
    have = {r["day"] for r in db.rows("SELECT day FROM channel_days WHERE channel=?", account)}
    days = {}
    for back in range(1, 12):
        day = str((today - timedelta(days=back)).date())
        if back <= 3 or day not in have:  # Instagram may correct a day for up to 48 hours
            days[day] = ask("views", back, back - 1).get("views")
    with db.connect() as con:
        for day, n in days.items():
            if n is not None:
                db.put(con, "channel_days", {"channel": account, "day": day, "views": n})
        con.execute("UPDATE channels SET totals=?, numbers_at=? WHERE id=?",
                    (json.dumps({"views": total.get("views") or 0, "reach": total.get("reach")}), db.now(), account))


STEPS = [("posts", posts), ("views", views), ("comments", comments), ("numbers", numbers)]


# ---- changing

def reply(account, comment, text):
    write(account, f"{comment}/replies", message=text)


def hide(account, comment, hidden):
    write(account, comment, hide="true" if hidden else "false")


def new_reel(account, caption, ai):
    """A place to send the video to. Nothing is visible on Instagram until it is published."""
    made = write(account, f"{account}/media", media_type="REELS", upload_type="resumable", caption=caption,
                 **({"is_ai_generated": "true"} if ai else {}))
    return {"id": made["id"], "url": trusted(made.get("uri"))}


def reel_state(account, container):
    """(status, bytes received, Instagram's explanation)"""
    x = get(account, container, fields="status_code,status,video_status")
    got = (x.get("video_status") or {}).get("uploading_phase", {}).get("bytes_transferred") or 0
    return x.get("status_code"), int(got), x.get("status") or ""


def send_reel(account, url, data, offset, size):
    """Send the rest of the file. Raises requests' own errors when the connection breaks, so the caller can carry on."""
    r = requests.post(trusted(url), data=data, timeout=300, headers={
        "Authorization": "OAuth " + token(account), "offset": str(offset), "file_size": str(size)})
    try:
        info = r.json().get("debug_info") or {}
    except (ValueError, AttributeError):
        info = {}
    if r.status_code >= 500 or info.get("retriable"):
        raise requests.ConnectionError
    if info:
        raise DeskError(f"Instagram did not take the video: {info.get('message') or r.status_code}", "processing")
    if not r.ok:
        raise problem(r)


def publish_reel(account, container):
    return write(account, f"{account}/media_publish", creation_id=container)["id"]
