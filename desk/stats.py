"""What the screens show, worked out from the database. Every sentence and number is made here, for any channel."""
import json
import re
from datetime import datetime, timedelta, timezone
from importlib.resources import files
from statistics import median

from . import actions, db, sync

CAP = 28 * 24      # videos older than this are compared at this age, in hours
MIN_AGE = 24       # younger videos are "too early" to compare
MIN_OTHERS = 3     # a "usual" needs at least this many other videos
SOURCES = {
    "SHORTS": "Shorts feed", "YT_SEARCH": "YouTube search", "YT_OTHER_PAGE": "Other YouTube pages",
    "YT_CHANNEL": "Channel page", "SUBSCRIBER": "Home and subscriptions", "EXT_URL": "Other sites",
    "NOTIFICATION": "Notifications", "NO_LINK_OTHER": "Unknown", "PLAYLIST": "Playlists", "SOUND_PAGE": "Sound page",
    "RELATED_VIDEO": "Suggested videos", "END_SCREEN": "End screens", "HASHTAGS": "Hashtag pages",
    "NO_LINK_EMBEDDED": "Videos on other sites", "ADVERTISING": "Ads", "LIVE_REDIRECT": "Live redirects",
    "CAMPAIGN_CARD": "Campaign cards", "VIDEO_REMIXES": "Remixes", "PRODUCT_PAGE": "Product pages",
    "SHORTS_CONTENT_LINKS": "Links in Shorts", "ANNOTATION": "Annotations", "PROMOTED": "Promotions"}


def short_title(title):
    return re.sub(r"\s+", " ", re.sub(r"#\S+", "", title)).strip() or title


def hours(a, b):
    return (db.when(b) - db.when(a)).total_seconds() / 3600


class Library:
    """All videos with their view histories, read once per page."""

    def __init__(self, pick=""):
        """`pick` is a channel, a site ("youtube" or "instagram"), or nothing for everything."""
        self.now = db.now()
        self.channels = [c for c in db.rows("SELECT * FROM channels ORDER BY added, id") if pick in ("", c["site"], c["id"])]
        self.by_channel = {c["id"]: c for c in self.channels}
        self.videos = db.rows("SELECT v.*, n.upto, n.views AS counted, n.engaged, n.watched, n.subs, n.views28, "
                              "n.likes AS counted_likes, p.reach, p.saved, p.shares, p.follows, p.watch_ms, p.skipped FROM videos v "
                              "LEFT JOIN video_numbers n ON n.video=v.id LEFT JOIN post_numbers p ON p.video=v.id "
                              "ORDER BY v.published DESC")
        if pick:
            self.videos = [v for v in self.videos if v["channel"] in self.by_channel]
        self.out = [v for v in self.videos if v["privacy"] != "private"]
        self.days, self.snaps, self.clicks = {}, {}, {}
        for r in db.rows("SELECT * FROM video_days ORDER BY day"):
            self.days.setdefault(r["video"], []).append(r)
        for r in db.rows("SELECT * FROM snapshots ORDER BY at"):
            self.snaps.setdefault(r["video"], []).append(r)
        for r in db.rows("SELECT video, sum(shown) AS shown, sum(clicks) AS clicks FROM reach GROUP BY video"):
            self.clicks[r["video"]] = 100 * r["clicks"] / r["shown"] if r["shown"] else None
        self.curves = {v["id"]: self.curve(v) for v in self.out}

    def curve(self, v):
        """[(age in hours, views)], from YouTube's daily counts first and Desk's own counts after them."""
        points, total = [(0.0, 0)], 0
        for d in self.days.get(v["id"], []):
            total += d["views"]
            end = datetime.fromisoformat(d["day"]).replace(tzinfo=sync.PACIFIC) + timedelta(days=1)
            age = (end - db.when(v["published"])).total_seconds() / 3600
            if age > 0:
                points.append((age, total))
        for s in self.snaps.get(v["id"], []):
            age = hours(v["published"], s["at"])
            if age > points[-1][0]:
                points.append((age, max(s["views"], points[-1][1])))
        return points

    def at(self, vid, age):
        """Views at an age, or None when no count was made close enough to it."""
        points = self.curves[vid]
        for (a, x), (b, y) in zip(points, points[1:]):
            if a <= age <= b:
                if b - a > 96 and age not in (a, b):
                    return None
                return x + (y - x) * (age - a) / (b - a)
        return None

    def against(self, v):
        """(times the usual, age in days it was compared at) or (None, None)."""
        if v["privacy"] == "private" or len(self.curves[v["id"]]) < 2:
            return None, None
        pool = self.like(v)[:50]
        reached = sorted((self.curves[o["id"]][-1][0] for o in pool), reverse=True)
        if len(reached) < MIN_OTHERS:
            return None, None
        # The oldest videos are compared at the greatest age that enough others have reached too.
        age = min(self.curves[v["id"]][-1][0], CAP, reached[MIN_OTHERS - 1])
        mine = self.at(v["id"], age)
        if age < MIN_AGE or mine is None:
            return None, None
        others = [self.at(o["id"], age) for o in pool]
        others = [o for o in others if o is not None]
        if len(others) < MIN_OTHERS or not median(others):
            return None, None
        return mine / median(others), max(1, round(age / 24))

    def like(self, v):
        return [o for o in self.out if o["channel"] == v["channel"] and o["format"] == v["format"] and o["id"] != v["id"]]

    def rates(self, v):
        n = v["counted"]
        if self.by_channel[v["channel"]]["site"] == "instagram":
            seen = v["views"]
            return {"stayed": None if v["skipped"] is None else max(0, 100 - v["skipped"]), "watched": None, "clicks": None,
                    "likes": 100 * v["likes"] / seen if seen and v["likes"] is not None else None, "subs": v["follows"],
                    "reach": v["reach"], "saved": v["saved"], "shares": v["shares"],
                    "average": None if v["watch_ms"] is None else v["watch_ms"] / 1000}
        return {"stayed": min(100, 100 * v["engaged"] / n) if n else None, "watched": v["watched"] if n else None,
                "likes": 100 * v["counted_likes"] / n if n else None, "subs": v["subs"] if n else None,
                "clicks": self.clicks.get(v["id"])}

    def card(self, v):
        c = self.by_channel[v["channel"]]
        return {"id": v["id"], "title": short_title(v["title"]), "channel": c["title"], "channel_id": c["id"],
                "colour": c["colour"], "format": v["format"], "seconds": v["seconds"], "thumb": v["thumb"],
                "published": v["published"], "publish_at": v["publish_at"], "privacy": v["privacy"], "views": v["views"],
                "site": c["site"], "link": v["link"]}


def channel_card(c):
    views = json.loads(c["totals"])["views"] if c["totals"] else None
    return {"views28": views or (views if c["site"] == "instagram" else None),  # YouTube's 0 can mean "not counted yet"
            "id": c["id"], "site": c["site"], "title": c["title"], "handle": c["handle"], "colour": c["colour"], "subs": c["subs"],
            "status": c["status"], "note": c["note"], "write": actions.can_write(c["id"])}


def totals(lib, c):
    """The channel's counted numbers, or None while YouTube has not counted any of its videos."""
    t = json.loads(c["totals"]) if c["totals"] else None
    if t and c["site"] == "youtube" and not t["views"] and not any(v["channel"] == c["id"] and str(sync.pacific_day(v["published"])) <= c["upto"]
                                        for v in lib.out):
        return None
    return t


def overview(pick=""):
    lib = Library(pick)
    chans = []
    for c in lib.channels:
        t = totals(lib, c)
        chans.append({"id": c["id"], "site": c["site"], "title": c["title"], "colour": c["colour"], "subs": c["subs"], "note": c["note"],
                      "status": c["status"], "ready": bool(c["numbers_at"]), "views": t and t["views"],
                      "stayed": min(100, 100 * t["engaged"] / t["views"]) if t and t["views"] and "engaged" in t else None,
                      "watched": t.get("watched") if t and t["views"] else None,
                      "reach": t.get("reach") if t else None})
    upto = max((c["upto"] for c in lib.channels if c["upto"]), default=None)
    return {"channels": chans, "upto": upto, "headline": headline(lib), "days": views_each_day(lib, upto),
            "gaining": gaining(lib), "coming": coming_cards(lib)[:4], "count": len(lib.out),
            "videos": len(lib.videos), "earning": earning(lib), "latest": [{**lib.card(v), **lib.rates(v)} for v in lib.out[:8]], "first": bool(chans) and not any(c["ready"] for c in chans),
            "clicks": bool(lib.clicks), "long": any(v["format"] == "L" for v in lib.out)}


def headline(lib):
    """How few videos brought two thirds of the views, for the channel with the most views."""
    best = max((c for c in lib.channels if c["totals"] and c["site"] == "youtube"), key=lambda c: json.loads(c["totals"])["views"], default=None)
    total = json.loads(best["totals"])["views"] if best else 0
    got = sorted((v["views28"] for v in lib.out if best and v["channel"] == best["id"] and v["views28"]), reverse=True)
    if not total or len(got) < 4:
        return None
    n, part = 0, 0
    while n < len(got) and part < total * 2 / 3:
        part += got[n]
        n += 1
    if n > len(got) / 2:
        return None  # the views are spread out, so there is nothing to point at
    return {"n": n, "of": len(got), "share": min(100, round(100 * part / total)), "channel": best["title"]}


def views_each_day(lib, upto, length=8):
    rows = [r for r in db.rows("SELECT channel, day, views FROM channel_days") if r["channel"] in lib.by_channel]
    upto = upto or max((r["day"] for r in rows), default=None)
    if not upto:
        return []
    end = datetime.fromisoformat(upto).date()
    days = [str(end - timedelta(days=i)) for i in range(length - 1, -1, -1)]
    got = {"youtube": {}, "instagram": {}}
    for r in rows:
        of = got[lib.by_channel[r["channel"]]["site"]]
        of[r["day"]] = of.get(r["day"], 0) + (r["views"] or 0)
    sent = [db.when(v["published"]).astimezone().date().isoformat() for v in lib.out]
    found = [{"day": d, "views": sum(g.get(d, 0) for g in got.values()), "instagram": got["instagram"].get(d, 0),
              "videos": sent.count(d)} for d in days]
    while found and not found[0]["views"] and not found[0]["videos"]:
        found.pop(0)  # nothing had happened yet
    return found


def gaining(lib):
    """Views added in about the last two days, from Desk's own counts, or since YouTube's last finished day."""
    target = (datetime.now(timezone.utc) - timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items, since = [], None
    for c in lib.channels:
        mine = [v for v in lib.out if v["channel"] == c["id"]]
        base = db.one("SELECT max(s.at) AS at FROM snapshots s JOIN videos v ON v.id=s.video WHERE v.channel=? AND s.at<=?",
                      c["id"], target)["at"]
        if base and hours(base, lib.now) < 96:
            start = base
            was = {v["id"]: next((s["views"] for s in lib.snaps.get(v["id"], []) if s["at"] == base), None) for v in mine}
        elif c["upto"]:
            start = (datetime.fromisoformat(c["upto"]).replace(tzinfo=sync.PACIFIC) + timedelta(days=1)).astimezone(
                timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            was = {v["id"]: v["counted"] for v in mine}
        else:
            continue
        for v in mine:
            before = 0 if v["published"] >= start else was[v["id"]]
            if before is not None and (v["views"] or 0) > before:
                items.append({**lib.card(v), "gain": v["views"] - before, "days": round(hours(v["published"], lib.now) / 24)})
        since = min(since or start, start)
    items.sort(key=lambda i: -i["gain"])
    return {"since": since, "items": items[:5]}


def coming(lib):
    return sorted((v for v in lib.videos if v["publish_at"] and v["publish_at"] > lib.now), key=lambda v: v["publish_at"])


def planned(lib):
    """Reels that Desk will post later, shaped like the waiting videos that YouTube holds."""
    out = []
    for j in db.rows("SELECT * FROM jobs WHERE state='planned'"):
        d, c = json.loads(j["details"]), lib.by_channel.get(j["channel"])
        if not c:
            continue  # another channel than the chosen one
        out.append({"id": f"job{j['id']}", "job": j["id"], "title": short_title(d["title"]), "channel": c["title"],
                    "channel_id": c["id"], "colour": c["colour"], "format": "R", "seconds": None, "thumb": None,
                    "published": j["created"], "publish_at": d["at"], "privacy": "private", "views": None, "site": c["site"],
                    "link": None})
    return out


def coming_cards(lib):
    return sorted([lib.card(v) for v in coming(lib)] + planned(lib), key=lambda v: v["publish_at"])


def earning(lib):
    tiers = json.loads(files("desk").joinpath("targets.json").read_text())["tiers"]
    out = []
    for c in lib.channels:
        if c["site"] != "youtube":
            continue
        t = totals(lib, c)
        shorts = [v for v in lib.out if v["channel"] == c["id"]]
        use_shorts = sum(v["format"] == "S" for v in shorts) * 2 > len(shorts)
        have = t and (t["shorts90"] if use_shorts else t["hours365"])
        for tier in tiers:
            need = tier["shorts_views" if use_shorts else "watch_hours"]
            if (c["subs"] or 0) < tier["subscribers"] or (have or 0) < need:
                out.append({"title": c["title"], "colour": c["colour"], "subs": c["subs"], "subs_need": tier["subscribers"],
                            "kind": "shorts" if use_shorts else "hours", "have": have, "need": need, "done": False})
                break
        else:
            out.append({"title": c["title"], "colour": c["colour"], "done": True})
    return out


def video_list():
    lib = Library()
    rows, usual = [], {}
    for v in lib.videos:
        times, age = lib.against(v)
        usual[v["id"]] = times
        early = v["privacy"] != "private" and hours(v["published"], lib.now) < MIN_AGE
        rows.append({**lib.card(v), **lib.rates(v), "usual": times, "early": early})
    return {"rows": rows, "topics": topics(lib, usual), "channels": [channel_card(c) for c in lib.channels],
            "upto": max((c["upto"] for c in lib.channels if c["upto"]), default=None)}


def topics(lib, usual):
    """For each choice of channel ('' is all of them): YouTube's own topics with at least three counted Shorts."""
    out = {}
    for pick in [""] + [c["id"] for c in lib.channels]:
        groups = {}
        for v in lib.out:
            if v["format"] == "S" and v["counted"] and usual[v["id"]] and pick in ("", v["channel"]):
                for name in json.loads(v["topics"] or "[]"):
                    groups.setdefault(name, []).append(v)
        rows = [{"topic": name, "count": len(vs), "usual": median(usual[v["id"]] for v in vs),
                 "stayed": median(lib.rates(v)["stayed"] for v in vs), "watched": median(v["watched"] for v in vs)}
                for name, vs in groups.items() if len(vs) >= 3]
        out[pick] = sorted(rows, key=lambda r: -r["usual"])
    return out


def video(vid):
    lib = Library()
    v = next((v for v in lib.videos if v["id"] == vid), None)
    if not v:
        actions.video_of(vid)  # raises the plain message
    times, age = lib.against(v)
    mine, others = lib.rates(v), [lib.rates(o) for o in lib.like(v) if o["counted"] or o["reach"] is not None]

    def usual(name):
        have = [o[name] for o in others if o[name] is not None]
        return median(have) if len(have) >= MIN_OTHERS else None

    sources = db.rows("SELECT * FROM traffic WHERE video=? AND views>0 ORDER BY views DESC", vid)
    total = sum(s["views"] for s in sources)
    has_comments = db.one("SELECT count(*) AS n FROM comments WHERE video=? AND hidden=0", vid)["n"]
    return {**lib.card(v), "full_title": v["title"], "description": v["description"], "tags": json.loads(v["tags"] or "[]"),
            "usual": times, "usual_days": age, "early": hours(v["published"], lib.now) < MIN_AGE,
            "stats": mine, "usuals": {k: usual(k) for k in mine}, "upto": v["upto"], "comments": has_comments,
            "watching": watching(lib, v), "write": channel_card(lib.by_channel[v["channel"]])["write"],
            "sources": [{"name": SOURCES.get(s["source"], s["source"].replace("_", " ").capitalize()), "views": s["views"],
                         "share": 100 * s["views"] / total} for s in sources[:5]],
            "subtitles": db.rows("SELECT language, name, automatic FROM subtitles WHERE video=?", vid)}


def watching(lib, v):
    """The retention curve, the channel's usual curve, the biggest drop, and the words spoken at the drops."""
    row = db.one("SELECT points FROM retention WHERE video=?", v["id"])
    points, length = json.loads(row["points"]) if row else [], v["seconds"]
    if len(points) < 20 or not length:
        return None
    ids = [o["id"] for o in lib.like(v)[:50]]
    others = [json.loads(r["points"]) for r in db.rows(
        f"SELECT points FROM retention WHERE video IN ({','.join('?' * len(ids))})", *ids)]
    others = [o for o in others if len(o) == len(points)]
    usual = [median(o[i] for o in others) for i in range(len(points))] if len(others) >= MIN_OTHERS else None

    def at(second):
        return points[min(len(points) - 1, max(0, round(second / length * (len(points) - 1))))]

    window, drop = max(10, round(length / 20)), None
    if length > window * 2:
        start = max(range(0, length - window + 1), key=lambda s: at(s) - at(s + window))
        if at(start) - at(start + window) >= 1:
            drop = {"from": start, "to": start + window, "before": at(start), "after": at(start + window)}
    said = []
    track = db.one("SELECT srt FROM subtitles WHERE video=? AND srt<>'' LIMIT 1", v["id"])
    if track:
        lines = [c for c in actions.cues(track["srt"]) if c[0] < length]
        for i, (start, words) in enumerate(lines):
            end = lines[i + 1][0] if i + 1 < len(lines) else length
            if start > 3 and at(start) - at(end) >= 1:  # the opening seconds always fall, whatever is said
                said.append({"at": start, "words": words, "left": at(start) - at(end)})
        said = sorted(sorted(said, key=lambda s: -s["left"])[:3], key=lambda s: s["at"])
    return {"points": points, "usual": usual, "drop": drop, "said": said}


def schedule():
    lib = Library()
    return {"videos": [lib.card(v) for v in lib.videos if v["privacy"] != "private" or v["publish_at"]] + planned(lib),
            "channels": [channel_card(c) for c in lib.channels]}


def comment_list():
    lib = Library()
    titles = {v["id"]: lib.card(v) for v in lib.videos}
    rows = []
    for c in db.rows("SELECT * FROM comments ORDER BY at DESC LIMIT 1000"):
        chan = lib.by_channel[c["channel"]]
        rows.append({k: c[k] for k in ("id", "author", "text", "at", "reply")} | {
            "hidden": bool(c["hidden"]), "channel": chan["title"], "channel_id": chan["id"], "colour": chan["colour"],
            "video": titles.get(c["video"])})
    return {"rows": rows, "channels": [channel_card(c) for c in lib.channels]}


def job_card(j):
    d = json.loads(j["details"])
    c = db.one("SELECT title, colour, site FROM channels WHERE id=?", j["channel"])
    return {"id": j["id"], "state": j["state"], "title": d["title"], "channel": c["title"], "colour": c["colour"],
            "site": c["site"], "sent": j["sent"], "size": j["size"], "video": j["video"], "note": j["note"], "when": d["when"], "at": d["at"],
            "created": j["created"]}
