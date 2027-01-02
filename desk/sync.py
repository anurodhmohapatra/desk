"""Bring the numbers from YouTube and Instagram into the database. Each part is saved as soon as it arrives."""
import csv
import io
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from . import DeskError, db, google, instagram

PACIFIC = ZoneInfo("America/Los_Angeles")  # YouTube's reports count days in this time
FOLLOW_DAYS = 35      # how long a video's own daily numbers are followed
VIDEOS_PER_SYNC = 60  # older videos catch up over the next syncs
STALE = timedelta(minutes=30)
_here = threading.Lock()


def seconds(text):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", text or "")
    d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0)
    return d * 86400 + h * 3600 + mi * 60 + s


def number(value):
    return int(value) if value is not None else None


def pacific_day(at):
    return db.when(at).astimezone(PACIFIC).date()


def add_channel(me):
    """Save a channel that has just signed in."""
    with db.connect() as con:
        old = con.execute("SELECT 1 FROM channels WHERE id=?", (me["id"],)).fetchone()
        _channel(con, me, colour=db.colour(con, me["id"]), status="ok", note=None, **({} if old else {"added": db.now()}))


def _channel(con, me, **more):
    s = me["snippet"]
    db.put(con, "channels", {
        "id": me["id"], "title": s["title"], "handle": s.get("customUrl"),
        "subs": None if me["statistics"].get("hiddenSubscriberCount") else number(me["statistics"].get("subscriberCount")),
        "uploads": me["contentDetails"]["relatedPlaylists"].get("uploads"), "language": s.get("defaultLanguage"), **more})


def shape(v):
    """YouTube does not say which videos are Shorts: they are upright or square, and at most three minutes long."""
    length = seconds(v.get("contentDetails", {}).get("duration"))
    player = v.get("player", {})
    w, h = int(player.get("embedWidth") or 0), int(player.get("embedHeight") or 0)
    return "S" if 0 < length <= 180 and w and h >= w else "L"


def video_row(channel, v, at):
    s, st, n = v["snippet"], v["status"], v.get("statistics", {})
    thumbs = s.get("thumbnails", {})
    best = next((thumbs[k]["url"] for k in ("medium", "high", "default") if k in thumbs), None)
    topics = {re.sub(r" \(.*\)$", "", unquote(u.rsplit("/", 1)[-1]).replace("_", " "))
              for u in v.get("topicDetails", {}).get("topicCategories", [])}
    return {"id": v["id"], "channel": channel, "title": s["title"], "description": s.get("description", ""),
            "tags": json.dumps(s.get("tags", []), ensure_ascii=False), "published": s["publishedAt"],
            "publish_at": st.get("publishAt") if st["privacyStatus"] == "private" else None,
            "privacy": st["privacyStatus"], "seconds": seconds(v.get("contentDetails", {}).get("duration")),
            "format": shape(v), "thumb": best, "topics": json.dumps(sorted(topics)),
            "views": number(n.get("viewCount")) or 0, "likes": number(n.get("likeCount")),
            "comments": number(n.get("commentCount")), "refreshed": at}


PARTS = "snippet,contentDetails,status,statistics,topicDetails,player"


def fetch_videos(channel, ids):
    found = []
    for i in range(0, len(ids), 50):
        found += google.get(channel, "data", "videos", part=PARTS, id=",".join(ids[i:i + 50]), maxWidth=1000,
                            maxHeight=1000).get("items", [])
    return newest(found)


EDITED = ("title", "description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage")


def remember(sent, saved):
    """Keep YouTube's answer to a change. For up to half a minute after it, YouTube still hands out the old details, and
    without this Desk would show them, and send them back with the next edit. The answer still has a publishing time that
    was just taken away, so for what can be taken away, what Desk sent counts."""
    kept = {k: x for k, x in db.setting("saved", {}).items() if x["at"] > ago(2 / 1440)}
    for part in ("snippet", "status"):
        if part in saved:
            value = {k: x for k, x in saved[part].items() if k not in ("publishAt", "tags")}
            value.update({k: sent[part][k] for k in ("publishAt", "tags") if k in sent[part]})
            kept[f"{sent['id']} {part}"] = {"at": db.now(), "value": value}
    db.save_setting("saved", kept)


def newest(items):
    """Videos from YouTube, with the changes Desk made in the last two minutes."""
    kept = {k: x["value"] for k, x in db.setting("saved", {}).items() if x["at"] > ago(2 / 1440)}
    for v in items:
        s, st = kept.get(v["id"] + " snippet"), kept.get(v["id"] + " status")
        if s and "snippet" in v:
            v["snippet"] = {**{k: x for k, x in v["snippet"].items() if k not in EDITED}, **{k: s[k] for k in EDITED if k in s}}
        if st and "status" in v:
            v["status"] = st
    return items


def refresh_video(channel, video):
    """One video, right after Desk changed it."""
    at = db.now()
    for v in fetch_videos(channel, [video]):
        with db.connect() as con:
            db.put(con, "videos", video_row(channel, v, at))


def videos(channel):
    me = google.get(channel, "data", "channels", part="snippet,statistics,contentDetails", mine="true")["items"][0]
    try:
        listed = google.get_all(channel, "data", "playlistItems", "items", part="contentDetails", maxResults=50,
                                playlistId=me["contentDetails"]["relatedPlaylists"]["uploads"])
    except DeskError as e:
        if e.status != 404:  # a channel without any video has no list yet
            raise
        listed = []
    ids = [i["contentDetails"]["videoId"] for i in listed]
    known = [r["id"] for r in db.rows("SELECT id FROM videos WHERE channel=?", channel)]
    # A video missing from the list may only be too new for it, so ask YouTube about each one before forgetting it.
    ids += [k for k in known if k not in set(ids)]
    at = db.now()
    found = fetch_videos(channel, ids)
    with db.connect() as con:
        _channel(con, me, status="ok", videos_at=at)
        for v in found:
            row = video_row(channel, v, at)
            db.put(con, "videos", row)
            if row["privacy"] != "private":
                db.put(con, "snapshots", {"video": v["id"], "at": at, "views": row["views"]})
        gone = set(known) - {v["id"] for v in found}
        con.executemany("DELETE FROM videos WHERE id=?", [(g,) for g in gone])


def comments(channel, pages=5):
    at = db.now()
    params = {"part": "snippet,replies", "allThreadsRelatedToChannelId": channel, "maxResults": 100,
              "textFormat": "plainText", "order": "time"}
    threads, complete = [], False
    for _ in range(pages):
        data = google.get(channel, "data", "commentThreads", **params)
        threads += data.get("items", [])
        if not data.get("nextPageToken"):
            complete = True
            break
        params["pageToken"] = data["nextPageToken"]
    save = []
    for t in threads:
        top = t["snippet"]["topLevelComment"]
        s = top["snippet"]
        if (s.get("authorChannelId") or {}).get("value") == channel:
            continue  # the channel's own comment needs no reply
        replies = t.get("replies", {}).get("comments", [])
        if t["snippet"].get("totalReplyCount", 0) > len(replies):
            replies = google.get_all(channel, "data", "comments", "items", pages=5, part="snippet", parentId=top["id"],
                                     maxResults=100, textFormat="plainText")
        mine = [r["snippet"]["textDisplay"] for r in replies
                if (r["snippet"].get("authorChannelId") or {}).get("value") == channel]
        save.append({"id": top["id"], "channel": channel, "video": s.get("videoId") or t["snippet"].get("videoId"),
                     "author": s.get("authorDisplayName", ""), "text": s["textDisplay"], "at": s["publishedAt"],
                     "reply": mine[-1] if mine else None, "hidden": 0, "seen": at})
    with db.connect() as con:
        for row in save:
            db.put(con, "comments", row)
        if complete:
            con.execute("DELETE FROM comments WHERE channel=? AND hidden=0 AND seen<?", (channel, at))
        # YouTube's rules: data that was not refreshed for 30 days must go.
        con.execute("DELETE FROM comments WHERE channel=? AND seen<?", (channel, ago(30)))
        con.execute("UPDATE channels SET comments_at=? WHERE id=?", (at, channel))


def ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def numbers(channel):
    today = datetime.now(PACIFIC).date()
    ask = lambda start, end, **p: google.report(channel, start, end, **p)
    days = ask(today - timedelta(days=90), today, dimensions="day", sort="day",
               metrics="views,engagedViews,estimatedMinutesWatched,subscribersGained,subscribersLost")
    at = db.now()
    if not days:  # YouTube has not counted anything for this channel yet
        db.run("UPDATE channels SET numbers_at=? WHERE id=?", at, channel)
        return
    upto = date.fromisoformat(max(d["day"] for d in days))
    start28 = upto - timedelta(days=27)
    by_kind = {"dimensions": "creatorContentType", "metrics": "engagedViews,estimatedMinutesWatched"}
    with ThreadPoolExecutor(4) as pool:
        total = pool.submit(ask, start28, upto, metrics="views,engagedViews,averageViewPercentage")
        kinds90 = pool.submit(ask, upto - timedelta(days=89), upto, **by_kind)
        kinds365 = pool.submit(ask, upto - timedelta(days=364), upto, **by_kind)
        month = pool.submit(ask, start28, upto, dimensions="video", metrics="views", sort="-views", maxResults=200)
        total, month = total.result(), {r["video"]: r["views"] for r in month.result()}
        kinds90, kinds365 = ({r["creatorContentType"]: r for r in k.result()} for k in (kinds90, kinds365))
    t = total[0] if total else {}
    totals = {"views": t.get("views", 0), "engaged": t.get("engagedViews", 0), "watched": t.get("averageViewPercentage"),
              "start": str(start28),
              "shorts90": sum(r["engagedViews"] for k, r in kinds90.items() if k.lower() == "shorts"),
              "hours365": sum(r["estimatedMinutesWatched"] for k, r in kinds365.items() if k.lower() != "shorts") / 60}
    with db.connect() as con:
        for d in days:
            db.put(con, "channel_days", {"channel": channel, "day": d["day"], "views": d["views"],
                                         "engaged": d["engagedViews"], "minutes": d["estimatedMinutesWatched"],
                                         "subs_gained": d["subscribersGained"], "subs_lost": d["subscribersLost"]})
        con.execute("UPDATE channels SET totals=?, upto=? WHERE id=?", (json.dumps(totals), str(upto), channel))

    out = [v for v in db.rows("SELECT id, published FROM videos WHERE channel=? AND privacy<>'private' "
                              "ORDER BY published DESC", channel) if pacific_day(v["published"]) <= upto]
    first = min((pacific_day(v["published"]) for v in out), default=upto)
    for i in range(0, len(out), 200):
        ids = [v["id"] for v in out[i:i + 200]]
        got = ask(first, upto, dimensions="video", filters="video==" + ",".join(ids), sort="-views", maxResults=200,
                  metrics="views,engagedViews,estimatedMinutesWatched,averageViewPercentage,subscribersGained,likes")
        with db.connect() as con:
            for r in got:
                db.put(con, "video_numbers", {
                    "video": r["video"], "upto": str(upto), "views": r["views"], "engaged": r["engagedViews"],
                    "minutes": r["estimatedMinutesWatched"], "watched": r["averageViewPercentage"],
                    "subs": r["subscribersGained"], "likes": r["likes"], "views28": month.get(r["video"], 0)})

    seen = {r["video"]: r["upto"] for r in db.rows(
        "SELECT r.video, r.upto FROM retention r JOIN videos v ON v.id=r.video WHERE v.channel=?", channel)}
    todo = [v for v in out if v["id"] not in seen or
            (seen[v["id"]] < str(upto) and pacific_day(v["published"]) >= upto - timedelta(days=FOLLOW_DAYS))]

    def details(v):
        day, only = pacific_day(v["published"]), "video==" + v["id"]
        daily = ask(day, min(day + timedelta(days=FOLLOW_DAYS), upto), dimensions="day", metrics="views", sort="day",
                    filters=only)
        curve = ask(day, upto, dimensions="elapsedVideoTimeRatio", metrics="audienceWatchRatio", filters=only,
                    sort="elapsedVideoTimeRatio")
        sources = ask(day, upto, dimensions="insightTrafficSourceType", metrics="views", filters=only, sort="-views")
        return v["id"], daily, curve, sources

    with ThreadPoolExecutor(4) as pool:
        for vid, daily, curve, sources in pool.map(details, todo[:VIDEOS_PER_SYNC]):
            with db.connect() as con:
                if not con.execute("SELECT 1 FROM videos WHERE id=?", (vid,)).fetchone():
                    continue
                for d in daily:
                    db.put(con, "video_days", {"video": vid, "day": d["day"], "views": d["views"]})
                db.put(con, "retention", {"video": vid, "upto": str(upto),
                                          "points": json.dumps([round(100 * r["audienceWatchRatio"], 2) for r in curve])})
                con.execute("DELETE FROM traffic WHERE video=?", (vid,))
                for s in sources:
                    db.put(con, "traffic", {"video": vid, "source": s["insightTrafficSourceType"], "views": s["views"]})
    db.run("UPDATE channels SET numbers_at=? WHERE id=?", at, channel)


REACH = "channel_reach_basic_a1"


def reach(channel):
    """Click rates come as daily files that YouTube makes once it has been asked to."""
    jobs = google.get_all(channel, "reporting", "jobs", "jobs")
    job = next((j for j in jobs if j["reportTypeId"] == REACH), None)
    if not job:
        if google.can_write(channel):  # starting the reports needs the owner's full sign-in
            google.write(channel, "POST", "reporting", "jobs", {"reportTypeId": REACH, "name": "Desk"})
        return
    have = {r["id"] for r in db.rows("SELECT id FROM reach_reports WHERE channel=?", channel)}
    new = [r for r in google.get_all(channel, "reporting", f"jobs/{job['id']}/reports", "reports") if r["id"] not in have]
    new.sort(key=lambda r: r["createTime"])

    def fetch(r):
        return r, google.download(channel, r["downloadUrl"]).decode("utf-8-sig")

    with ThreadPoolExecutor(6) as pool:
        got = list(pool.map(fetch, new))
    for r, text in got:
        rows, day = list(csv.DictReader(io.StringIO(text))), r["startTime"][:10]
        with db.connect() as con:
            con.execute("DELETE FROM reach WHERE channel=? AND day=?", (channel, day))  # a later file corrects the day
            for x in rows:
                n = int(x["video_thumbnail_impressions"])
                con.execute("INSERT INTO reach VALUES(?,?,?,?,?) ON CONFLICT(video, day) DO UPDATE SET "
                            "shown=shown+excluded.shown, clicks=clicks+excluded.clicks",
                            (x["video_id"], channel, day, n, n * float(x["video_thumbnail_impressions_ctr"] or 0)))
            db.put(con, "reach_reports", {"id": r["id"], "channel": channel, "day": day, "created": r["createTime"]})


STEPS = [("videos", videos), ("comments", comments), ("numbers", numbers), ("click rate", reach)]


def sync_channel(channel, quick=False):
    notes, steps, short = [], STEPS, 2
    found = db.one("SELECT site FROM channels WHERE id=?", channel)
    if not found:
        return notes  # removed while the channels before it were synced
    if found["site"] == "instagram":
        steps, short = instagram.STEPS, 3
    for name, step in steps[:short] if quick else steps:
        try:
            step(channel)
        except DeskError as e:
            notes.append(f"{name}: {e}")
            if e.code in ("signin", "offline", "quotaExceeded", "limit", "removed"):
                break
    db.run("UPDATE channels SET note=? WHERE id=?", "; ".join(notes) or None, channel)
    return notes


def forget_ended():
    """YouTube's rules: 30 days after a sign-in has ended, the channel's data must go. The channel stays in the list."""
    with db.connect() as con:
        for c in con.execute("SELECT id FROM channels WHERE site='youtube' AND status='signin' AND videos_at<?", (ago(30),)).fetchall():
            for table in ("videos", "comments", "channel_days", "reach", "reach_reports"):
                con.execute(f"DELETE FROM {table} WHERE channel=?", (c["id"],))
            con.execute("UPDATE channels SET totals=NULL, upto=NULL WHERE id=?", (c["id"],))


def running():
    lock = db.setting("syncing")
    return bool(lock) and datetime.now(timezone.utc) - db.when(lock) < STALE


def sync(quick=False, only=None):
    """All channels. Returns {channel title: [problems]}, or None when a sync is already running."""
    with _here, db.connect() as con:
        con.execute("BEGIN IMMEDIATE")  # two programs asking at once: only one gets through
        row = con.execute("SELECT value FROM settings WHERE name='syncing'").fetchone()
        lock = json.loads(row["value"]) if row else None
        if lock and datetime.now(timezone.utc) - db.when(lock) < STALE:
            return None
        db.put(con, "settings", {"name": "syncing", "value": json.dumps(db.now())})
    try:
        result = {}
        for c in db.rows("SELECT id, title FROM channels ORDER BY added"):
            if only and c["id"] != only:
                continue
            result[c["title"]] = sync_channel(c["id"], quick)
        forget_ended()
        if result and not all(any("could not reach" in n for n in v)
                                           for v in result.values()):
            db.save_setting("synced", db.now())
        return result
    finally:
        db.save_setting("syncing", None)
