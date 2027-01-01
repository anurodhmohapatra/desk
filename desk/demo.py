"""Desk with two made-up channels, to look around before making a Google key. It never touches your real Desk."""
import json
import math
import os
import random
import tempfile
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from . import backup, db, google, health, instagram, vault, work

NOTE = "This is the demo, so nothing was changed. For your own channels, install Desk and run: desk open"
stamp = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
KITCHEN, TRAINS = "UCdemokitchen00000000000", "UCdemotrains000000000000"
# title, days old (less than 0 is scheduled), views, seconds, channel, sign, colours
VIDEOS = [
    ("One pan, one egg, one minute #Shorts", .4, 640, 38, KITCHEN, "🍳", "#F2B84B,#E4572E"),
    ("Why your rice sticks #Shorts", 2, 5200, 44, KITCHEN, "🍚", "#6CCBA5,#0B6E4F"),
    ("The 3 rupee chutney trick #Shorts", 4, 48200, 52, KITCHEN, "🌿", "#9BD770,#2E7D32"),
    ("I burned this so you don't have to #Shorts", 6, 7100, 41, KITCHEN, "🔥", "#FF8A5B,#9B2226"),
    ("Tea, but wait for it #Shorts", 9, 21900, 47, KITCHEN, "☕", "#D9A066,#6F4518"),
    ("Onions without crying #Shorts", 12, 6300, 39, KITCHEN, "🧅", "#D8A7CA,#7B2D5B"),
    ("Two minute garlic bread #Shorts", 15, 5800, 55, KITCHEN, "🥖", "#F4D58D,#BC6C25"),
    ("The lazy lunchbox #Shorts", 19, 4900, 50, KITCHEN, "🍱", "#8AABFF,#2454C7"),
    ("The slowest train in the hills", 5, 3900, 1124, TRAINS, "🚂", "#7FB7BE,#1B4965"),
    ("A night on the coast line", 13, 2700, 1480, TRAINS, "🌙", "#5B4BB5,#14161A"),
    ("Tiny stations nobody gets off at", 21, 3100, 960, TRAINS, "🚉", "#E0A458,#8F5400"),
    ("Breakfast on platform 4", 27, 1900, 870, TRAINS, "🫖", "#F09AC8,#9B2C6B"),
    ("Leftover rice, new dinner #Shorts", -1, 0, 46, KITCHEN, "🥘", "#F2B84B,#9B2226"),
    ("The bridge that sings", -3, 0, 1010, TRAINS, "🌉", "#79C6D9,#1B4965"),
    ("Pickle in ten minutes #Shorts", -5, 0, 49, KITCHEN, "🥒", "#9BD770,#0B6E4F"),
]
COMMENTS = [(2, "@demo_viewer_1", "Tried it with peanuts. Never going back.", 5, None), (1, "@demo_viewer_2", "So THAT is why. Ten years of sticky rice.", 9, None),
            (8, "@demo_viewer_3", "Which month did you travel? The fog is unreal.", 20, None), (4, "@demo_viewer_4", "I waited for it. Worth it.", 30, None),
            (2, "@demo_viewer_5", "Can I make this without a grinder?", 40, "Yes! Use a rolling pin and some patience.")]
WORDS = ["Three rupees of coriander.", "Wash it, but do not dry it.", "This is the part people skip.", "A pinch of sugar. Trust me.",
         "Now the long bit, just stir.", "Keep stirring.", "And that is the whole trick.", "Tell me what you put in yours."]




def picture(sign, colours, tall):
    a, b = colours.split(",")
    w, h = (180, 320) if tall else (320, 180)
    return "data:image/svg+xml," + quote(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}"><defs><linearGradient id="g" x2="1" y2="1"><stop stop-color="{a}"/>'
        f'<stop offset="1" stop-color="{b}"/></linearGradient></defs><rect width="{w}" height="{h}" fill="url(#g)"/>'
        f'<text x="50%" y="52%" font-size="96" text-anchor="middle" dominant-baseline="middle">{sign}</text></svg>')


def fill():
    """Write the made-up channels into Desk's folder, with times counted back from now."""
    random.seed(4)
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    upto = (now - timedelta(days=3)).date()
    with db.connect() as con:
        for i, (cid, title, handle, subs) in enumerate([(KITCHEN, "Tiny Kitchen", "@tinykitchen.demo", 740),
                                                        (TRAINS, "Slow Trains", "@slowtrains.demo", 1310)]):
            mine = [v for v in VIDEOS if v[4] == cid and v[1] > 3]
            db.put(con, "channels", {"id": cid, "title": title, "handle": handle, "subs": subs, "colour": i, "status": "ok",
                "added": stamp(now + timedelta(seconds=i)), "upto": str(upto), "videos_at": stamp(now), "numbers_at": stamp(now),
                "comments_at": stamp(now), "totals": json.dumps({"views": sum(v[2] for v in mine), "engaged": sum(v[2] for v in mine) * (.66 - i * .2),
                "watched": 71 - 28 * i, "start": str(upto - timedelta(days=27)), "shorts90": 412000, "hours365": 2140})})
        for d in range(28):
            day = upto - timedelta(days=d)
            for cid, size in ((KITCHEN, 5200), (TRAINS, 900)):
                db.put(con, "channel_days", {"channel": cid, "day": str(day), "views": int(size * (1 + 1.6 * math.exp(-d / 2)) * random.uniform(.7, 1.2)),
                                             "engaged": 0, "minutes": 0, "subs_gained": 0, "subs_lost": 0})
        for i, (title, age, views, length, cid, sign, colours) in enumerate(VIDEOS):
            vid, out, short = f"demo{i:07d}", now - timedelta(days=age), length < 180
            db.put(con, "videos", {"id": vid, "channel": cid, "title": title, "description": title.split(" #")[0] + ".\n\nMade for the Desk demo.",
                "tags": "[]", "published": stamp(out if age > 0 else now), "publish_at": None if age > 0 else stamp(out),
                "privacy": "public" if age > 0 else "private", "seconds": length, "format": "S" if short else "L",
                "thumb": picture(sign, colours, short), "topics": json.dumps(["Food"] if cid == KITCHEN else ["Travel"]), "views": views,
                "likes": views // 28, "comments": sum(c[0] == i for c in COMMENTS), "refreshed": stamp(now)})
            db.put(con, "subtitle_checks", {"video": vid, "at": stamp(now)})
            if age < 0:
                continue
            db.put(con, "snapshots", {"video": vid, "at": stamp(now), "views": views})
            if age > 2:
                db.put(con, "snapshots", {"video": vid, "at": stamp(now - timedelta(hours=49)), "views": int(views * (.72 if age < 7 else .97))})
            if age < 4:
                continue
            days = int(age) - 2
            weight = [math.exp(-d / 1.5) for d in range(days)]  # most views come early
            for d in range(days):
                db.put(con, "video_days", {"video": vid, "day": str((out + timedelta(days=d)).date()), "views": int(views * .9 * weight[d] / sum(weight))})
            good = min(1.25, .8 + views / 60000)
            db.put(con, "video_numbers", {"video": vid, "upto": str(upto), "views": int(views * .7), "engaged": int(views * .7 * .58 * good),
                "minutes": views, "watched": (62 if short else 41) * good, "subs": views // 900, "likes": views // 40, "views28": views})
            curve = [round((34 + 82 * math.exp(-p / 22) + (18 * good if p < 78 else 18 * good - (p - 78) * 1.5)) * (1 if short else .8), 1) for p in range(100)]
            db.put(con, "retention", {"video": vid, "upto": str(upto), "points": json.dumps(curve)})
            for name, share in (("SHORTS", .9), ("YT_SEARCH", .06), ("SUBSCRIBER", .03), ("YT_CHANNEL", .01)) if short else (("RELATED_VIDEO", .5), ("YT_SEARCH", .3), ("SUBSCRIBER", .2)):
                db.put(con, "traffic", {"video": vid, "source": name, "views": int(views * .7 * share)})
            db.put(con, "reach", {"video": vid, "channel": cid, "day": str(upto), "shown": views * 14, "clicks": views * (.7 + i / 40)})
        times = [f"00:00:{s:02d},000" for s in (1, 7, 14, 20, 27, 33, 40, 46, 52)]
        db.put(con, "subtitles", {"id": "demo", "video": "demo0000002", "language": "en", "name": "", "automatic": 0, "fetched": stamp(now),
            "srt": "\n\n".join(f"{i + 1}\n{times[i]} --> {times[i + 1]}\n{w}" for i, w in enumerate(WORDS))})
        for i, (video, who, text, age, reply) in enumerate(COMMENTS):
            db.put(con, "comments", {"id": f"demo{i}", "channel": VIDEOS[video][4], "video": f"demo{video:07d}", "author": who, "text": text,
                                     "at": stamp(now - timedelta(hours=age)), "reply": reply, "hidden": 0, "seen": stamp(now)})
    for name, value in (("has_key", True), ("synced", stamp(now)), ("language", "en"), ("languages", {"at": stamp(now), "rows": [{"code": "en", "name": "English"}]})):
        db.save_setting(name, value)
    for cid in (KITCHEN, TRAINS):
        vault.save(cid, {"refresh": "demo", "scopes": sorted(google.SCOPES)})


def fill_work():
    """A playbook, ideas at every stage and other channels' good videos, so that no new screen is empty."""
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    book = {"niche": "Small meals in under a minute, made with what is left in the kitchen.", "audience": "Students and tired people who can boil water.",
            "language": "English voice, English text on screen.", "voice": "Warm, dry and short. “Trust me.” is allowed once a video.",
            "avoid": "No “hey guys”. No expensive tools.", "hooks": "Start with the finished plate or with the mistake.",
            "length": "40 to 60 seconds.", "titles": "Say the dish and the surprise.", "topics": "one pan dinner, leftover rice"}
    work.save_playbook(KITCHEN, {**work.basics({"site": "youtube"}), **book})
    work.save_playbook(KITCHEN, {"avoid": "No “hey guys”. No expensive tools. No washing up jokes."}, "claude")
    for title, stage, video in (("Noodles from the packet, but better", "idea", ""), ("Why restaurant eggs taste different", "idea", ""), ("The five minute dal", "script", ""),
                                ("Toast for people who hate mornings", "ready", ""), ("Why your rice sticks", "published", "demo0000001"),
                                ("The 3 rupee chutney trick", "learned", "demo0000002")):
        script = "" if stage == "idea" else "0:00  The pot boils over.\nThis is the only mistake you can make.\n\n0:04  Lentils go in.\nWash them twice. Not once.\n\n0:30  The spoon stands up.\nNow it is dinner."
        work.add_idea(KITCHEN, {"title": title, "stage": stage, "video": video, "script": script, "note": "Seen in the comments." if stage == "idea" else ""})
    work.add_idea(TRAINS, {"title": "The last steam train that still sells tickets", "stage": "script", "script": "Morning. Nobody on the platform but the driver."})
    work.suggest(KITCHEN, "hooks", "Show the mistake in the first second, then say what it costs.", "The three videos that open on a mistake kept more people than "
                 "usual and reached the most viewers.", ["demo0000001", "demo0000002", "demo0000003"])
    with db.connect() as con:
        for i, (name, subs) in enumerate((("Pan & Simple", 18400), ("Hostel Chef", 2300), ("Nani's Shortcuts", 91000))):
            con.execute("INSERT INTO rivals(channel, site, ref, title, handle, subs, added, checked) VALUES(?,?,?,?,?,?,?,?)",
                        (KITCHEN, "youtube", f"UCdemorival{i:013d}", name, "@demo", subs, stamp(now), stamp(now)))
        for i, (title, who, subs, times, views, sign, colours) in enumerate((
                ("The egg trick nobody told me", "Hostel Chef", 2300, 31.4, 412000, "🥚", "#F4D58D,#BC6C25"), ("Dinner for 20 rupees", "Pan & Simple", 18400, 8.2, 690000, "🍛", "#E0A458,#8F5400"),
                ("Stop washing your mushrooms", "Nani's Shortcuts", 91000, 5.1, 1240000, "🍄", "#D8A7CA,#7B2D5B"), ("Rice, but it is cake", "Hostel Chef", 2300, 3.6, 47000, "🍰", "#8AABFF,#2454C7"))):
            db.put(con, "finds", {"channel": KITCHEN, "video": f"demofind{i:03d}", "site": "youtube", "rival": "demo", "creator": who, "subs": subs, "title": title,
                "thumb": picture(sign, colours, True), "link": "https://www.youtube.com/", "published": stamp(now - timedelta(days=i * 2 + 1)), "format": "S", "seconds": 35 + i * 6, "views": views,
                "usual": int(views / times), "others": 30 if i else 7, "times": times, "rank": 100 - i, "via": "", "at": stamp(now), "state": "new"})
    for name, value in (("researched", {KITCHEN: stamp(now)}), ("backup", {"owner": "demo", "name": "desk-backup", "id": 1, "last": stamp(now)})):
        db.save_setting(name, value)


def prepare(folder):
    """From here on, this program uses `folder`, keeps sign-ins in memory only and cannot reach Google or Instagram."""
    os.environ["DESK_HOME"] = str(folder)
    kept = {}
    vault.load, vault.save, vault.forget = kept.get, kept.__setitem__, lambda name: kept.pop(name, None)
    for site in (google, instagram):
        site.HOSTS.update(dict.fromkeys(site.HOSTS, "http://127.0.0.1:9/"))
    backup.HOST = "http://127.0.0.1:9"
    health.LATEST = "http://127.0.0.1:9/"
    fill()
    fill_work()


def run(window=False):
    from . import launcher, server
    with tempfile.TemporaryDirectory(prefix="desk-demo-", ignore_cleanup_errors=True) as folder:
        prepare(folder)
        desk = server.Desk(0, demo=NOTE)
        print("The Desk demo is open. The channels are made up, and nothing goes to YouTube.\n"
              "Press Ctrl+C here to stop it. It also stops by itself after you close it.", flush=True)
        desk.begin(desk.look_after)
        desk.begin(launcher.show, f"http://127.0.0.1:{desk.port}", window)
        try:
            desk.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            desk.server_close()
