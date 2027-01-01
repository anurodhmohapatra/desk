"""What is working for others: the channels a user follows, and the videos that beat their own channel's usual views.

Only the official interfaces are used, with the user's own sign-in. Other channels' numbers are kept for 30 days at most."""
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from statistics import median

from . import DeskError, db, google, instagram, sync, work

BASE = 30        # a creator's "usual" is the middle of this many recent videos
NEED = 5         # with fewer other videos there is no "usual"
SURE = 8         # with fewer than this, say that it is a rough guess
RIVALS = 30      # for each channel
CREATORS = 20    # looked at for one search
EVERY = 20       # hours between automatic checks
STOP = ("quotaExceeded", "offline", "limit")


def _asker(channel, site):
    """The connected account that asks. A YouTube channel may also follow Instagram accounts, and the other way round."""
    found = db.one("SELECT id FROM channels WHERE site=? AND status='ok' ORDER BY id=? DESC, added", site, channel)
    if not found:
        raise DeskError(f"Connect {'an Instagram account' if site == 'instagram' else 'a YouTube channel'} first. Desk uses its sign-in to look.",
                        "nochannel")
    return found["id"]


def read_ref(text, site):
    """(site, name) from a link, an @handle or an ID."""
    text = str(text or "").strip()
    m = re.search(r"instagram\.com/([A-Za-z0-9._]{1,30})/?(?:$|[?#])", text)
    if m:
        return "instagram", m[1].lower()
    m = re.search(r"youtube\.com/(?:channel/(UC[\w-]{22})|(@[^/?#\s]{2,60}))", text)
    if m:
        return "youtube", m[1] or m[2]
    if re.fullmatch(r"UC[\w-]{22}", text):
        return "youtube", text
    name = text.lstrip("@")
    if site == "instagram" and re.fullmatch(r"[A-Za-z0-9._]{1,30}", name):
        return site, name.lower()
    if site == "youtube" and re.fullmatch(r"[^/?#\s@]{2,60}", name):
        return site, "@" + name
    raise DeskError("Write the @handle, or paste the link to the channel's page.", "rival")


# ---- asking

def _youtube_channels(asker, **which):
    return google.get(asker, "data", "channels", part="snippet,statistics,contentDetails", **which).get("items", [])


def _creator(me):
    st = me["statistics"]
    return {"ref": me["id"], "title": me["snippet"]["title"], "handle": me["snippet"].get("customUrl"),
            "subs": None if st.get("hiddenSubscriberCount") else sync.number(st.get("subscriberCount")),
            "uploads": me["contentDetails"]["relatedPlaylists"].get("uploads")}


def _youtube_videos(asker, uploads):
    try:
        listed = google.get(asker, "data", "playlistItems", part="contentDetails", maxResults=50, playlistId=uploads).get("items", [])
    except DeskError as e:
        if e.status == 404:  # no videos yet
            return []
        raise
    ids = [i["contentDetails"]["videoId"] for i in listed]
    rows = [sync.video_row(None, v, None) for v in sync.fetch_videos(asker, ids)] if ids else []
    return [{"video": r["id"], "title": r["title"], "thumb": r["thumb"], "published": r["published"], "format": r["format"],
             "seconds": r["seconds"], "views": r["views"], "likes": r["likes"], "comments": r["comments"],
             "link": f"https://www.youtube.com/{'shorts/' if r['format'] == 'S' else 'watch?v='}{r['id']}"}
            for r in rows if r["privacy"] == "public" and not r["publish_at"]]


MEDIA = "id,caption,view_count,like_count,comments_count,timestamp,media_product_type,permalink"


def _instagram(asker, name):
    """One public professional account and its newest Reels, through Instagram's own "business discovery"."""
    try:
        found = instagram.get(asker, asker, fields=f"business_discovery.username({name})"
                              f"{{id,username,name,followers_count,media.limit(50){{{MEDIA}}}}}")["business_discovery"]
    except DeskError as e:
        if e.code in ("signin", "limit", "offline", "permission"):
            raise
        raise DeskError(f"Instagram shows nothing for @{name}. It must be a Business or Creator account, and the name must be right.",
                        "rival", 404) from None
    who = {"ref": found["username"].lower(), "title": found.get("name") or found["username"], "handle": "@" + found["username"],
           "subs": found.get("followers_count"), "uploads": None}
    reels = []
    for m in found.get("media", {}).get("data", []):
        if m.get("media_product_type") == "REELS" and m.get("view_count") is not None:
            reels.append({"video": m["id"], "title": instagram.name_of(m.get("caption") or "Reel without a caption"), "thumb": None,
                          "published": instagram.stamp(m["timestamp"]), "format": "R", "seconds": None, "views": m["view_count"],
                          "likes": m.get("like_count"), "comments": m.get("comments_count"), "link": m.get("permalink")})
    return who, reels


# ---- following

def add_rival(channel, text):
    own = db.one("SELECT site, handle FROM channels WHERE id=?", channel)
    if not own:
        raise DeskError("Desk does not know that channel.", "channel", 404)
    if db.one("SELECT count(*) AS n FROM rivals WHERE channel=?", channel)["n"] >= RIVALS:
        raise DeskError(f"You follow {RIVALS} channels here already. Remove one first.", "rival")
    site, ref = read_ref(text, own["site"])
    asker = _asker(channel, site)
    if site == "instagram":
        who, _ = _instagram(asker, ref)
    else:
        found = _youtube_channels(asker, **({"id": ref} if ref.startswith("UC") else {"forHandle": ref}))
        if not found:
            raise DeskError(f"YouTube has no channel called {ref}.", "rival", 404)
        who = _creator(found[0])
    if who["ref"] == channel or site == own["site"] == "instagram" and who["ref"] == (own["handle"] or "").lstrip("@").lower():
        raise DeskError("That is this channel itself.", "rival")
    if db.one("SELECT 1 AS x FROM rivals WHERE channel=? AND site=? AND ref=?", channel, site, who["ref"]):
        raise DeskError("You already follow that channel here.", "rival")
    with db.connect() as con:
        return con.execute("INSERT INTO rivals(channel, site, ref, title, handle, subs, uploads, added) VALUES(?,?,?,?,?,?,?,?)",
                           (channel, site, who["ref"], who["title"], who["handle"], who["subs"], who["uploads"], db.now())).lastrowid


def remove_rival(rid):
    r = db.one("SELECT * FROM rivals WHERE id=?", rid)
    if not r:
        raise DeskError("You do not follow that channel.", "rival", 404)
    with db.connect() as con:
        con.execute("DELETE FROM finds WHERE channel=? AND rival=? AND via='' AND state='new'", (r["channel"], r["ref"]))
        con.execute("DELETE FROM rivals WHERE id=?", (rid,))


# ---- scoring

def score(videos, rules, now=None):
    """The videos that beat their creator's usual: views next to the middle of the creator's other recent videos of that kind."""
    now, out = now or datetime.now(timezone.utc), []
    for v in videos:
        if v["format"] in "SL" and v["format"] not in rules["formats"]:
            continue
        age = (now - db.when(v["published"])).total_seconds() / 3600
        if not 0 <= age <= rules["days"] * 24:
            continue
        others = [o["views"] for o in videos if o["format"] == v["format"] and o["video"] != v["video"]][:BASE]
        if len(others) < NEED:
            continue
        usual = median(others)
        times = v["views"] / max(usual, 1)
        if times < rules["times"]:
            continue
        # Reach counts twice: how far it beat the usual, and how fast views come in. A tiny channel's lucky video stays lower.
        speed = v["views"] / max(age, 1)
        out.append({**v, "usual": round(usual), "others": len(others), "times": times, "rank": times * math.log10(max(speed, 10))})
    return out


def _save(channel, site, who, found, via):
    at = db.now()
    with db.connect() as con:
        if not con.execute("SELECT 1 FROM channels WHERE id=?", (channel,)).fetchone():
            return
        for f in found:
            old = con.execute("SELECT via FROM finds WHERE channel=? AND video=?", (channel, f["video"])).fetchone()
            db.put(con, "finds", {**f, "channel": channel, "site": site, "rival": who["ref"], "creator": who["title"],
                                  "subs": who["subs"], "via": old["via"] if old and via else via, "at": at})


def check(channel):
    """Look at every followed channel. Returns how many videos beat the usual."""
    rules, rivals, total = work.playbook(channel), db.rows("SELECT * FROM rivals WHERE channel=? ORDER BY id", channel), 0
    stop = []

    def one(r):
        if stop:
            return r, None, None, stop[0]
        try:
            asker = _asker(channel, r["site"])
            if r["site"] == "instagram":
                who, videos = _instagram(asker, r["ref"])
            else:
                found = _youtube_channels(asker, id=r["ref"])
                if not found:
                    raise DeskError("YouTube no longer has this channel.", "rival", 404)
                who = _creator(found[0])
                videos = _youtube_videos(asker, who["uploads"])
            return r, who, videos, None
        except DeskError as e:
            if e.code in STOP:
                stop.append(e)
            return r, None, None, e

    with ThreadPoolExecutor(6) as pool:
        for r, who, videos, problem in pool.map(one, rivals):
            if problem:
                db.run("UPDATE rivals SET note=? WHERE id=?", str(problem), r["id"])
                continue
            good = score(videos, rules)
            _save(channel, r["site"], who, good, "")
            total += len(good)
            db.run("UPDATE rivals SET title=?, handle=?, subs=?, uploads=?, checked=?, note=? WHERE id=?", who["title"], who["handle"],
                   who["subs"], who["uploads"], db.now(), None if len(videos) > NEED else "Too few recent videos to compare", r["id"])
    if stop:
        raise stop[0]
    db.save_setting("researched", {**db.setting("researched", {}), channel: db.now()})
    return total


def search(channel, words):
    """Look for a topic on YouTube. YouTube allows about 100 searches a day for one key."""
    words = " ".join(str(words or "").split())
    if not 2 <= len(words) <= 100:
        raise DeskError("Write a topic of 2 to 100 characters.", "search")
    rules, asker = work.playbook(channel), _asker(channel, "youtube")
    since = (datetime.now(timezone.utc) - timedelta(days=rules["days"])).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = google.get(asker, "data", "search", part="snippet", q=words, type="video", order="viewCount", maxResults=50, publishedAfter=since,
                       **({"videoDuration": "short"} if rules["formats"] == "S" else {})).get("items", [])
    hits = {i["id"]["videoId"] for i in found}
    own = {r["id"] for r in db.rows("SELECT id FROM channels")}
    creators = list(dict.fromkeys(i["snippet"]["channelId"] for i in found if i["snippet"]["channelId"] not in own))[:CREATORS]
    people = [_creator(c) for c in _youtube_channels(asker, id=",".join(creators), maxResults=50)] if creators else []
    total = 0
    with ThreadPoolExecutor(6) as pool:
        for who, videos in zip(people, pool.map(lambda p: _youtube_videos(asker, p["uploads"]), people)):
            good = [v for v in score(videos, rules) if v["video"] in hits]
            _save(channel, "youtube", who, good, words)
            total += len(good)
    return {"found": total, "creators": len(people)}


def finds(channel, limit=60):
    rules = work.playbook(channel)
    since = (datetime.now(timezone.utc) - timedelta(days=rules["days"])).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = db.rows("SELECT * FROM finds WHERE channel=? AND state<>'hidden' AND published>=? AND times>=? AND at>=? ORDER BY rank DESC LIMIT ?",
                   channel, since, rules["times"], sync.ago(30), limit)
    return [{**r, "sure": r["others"] >= SURE} for r in rows if r["format"] not in "SL" or r["format"] in rules["formats"]]


def find(channel, video):
    row = db.one("SELECT * FROM finds WHERE channel=? AND video=?", channel, video)
    if not row:
        raise DeskError("Desk no longer has that video. Check again.", "find", 404)
    return row


def keep(channel, video):
    """Turn a found video into an idea. The link is kept, not the other channel's numbers."""
    f = find(channel, video)
    iid = work.add_idea(channel, {"title": f["title"][:120], "link": f["link"] or "", "note": f"Worked for {f['creator']}. Make your own "
                                  "version: another angle, another example."})
    db.run("UPDATE finds SET state='saved' WHERE channel=? AND video=?", channel, video)
    return iid


def hide(channel, video):
    find(channel, video)
    db.run("UPDATE finds SET state='hidden' WHERE channel=? AND video=?", channel, video)


def refresh():
    """Once a day, for every channel that follows someone. Returns problems in plain words."""
    notes, last = [], db.setting("researched", {})
    for c in db.rows("SELECT DISTINCT c.id, c.title FROM channels c JOIN rivals r ON r.channel=c.id ORDER BY c.added"):
        at = last.get(c["id"])
        if at and datetime.now(timezone.utc) - db.when(at) < timedelta(hours=EVERY):
            continue
        try:
            check(c["id"])
        except DeskError as e:
            notes.append(f"{c['title']}: {e}")
            if e.code in STOP:
                break
    with db.connect() as con:  # other channels' numbers that were not refreshed for 30 days must go
        con.execute("DELETE FROM finds WHERE at<?", (sync.ago(30),))
        con.execute("UPDATE rivals SET subs=NULL WHERE coalesce(checked, added)<?", (sync.ago(30),))
    return notes
