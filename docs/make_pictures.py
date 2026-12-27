"""Makes the pictures for docs/index.html: the real Desk with two made-up channels. Never touches real channels.

    uv run python docs/make_pictures.py
"""
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

HERE, ROOM = Path(__file__).parent, Path(tempfile.mkdtemp())
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "tests")]
os.environ.update(DESK_HOME=str(ROOM / "desk"), DESK_TEST_VAULT=str(ROOM / "vault.json"),
                  PYTHON_KEYRING_BACKEND="filekeyring.Keyring", DESK_FAKE_GOOGLE="http://127.0.0.1:9")

import requests  # noqa: E402

from desk import db, google, server, vault  # noqa: E402

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
random.seed(4)
NOW = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
stamp = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
UPTO = (NOW - timedelta(days=3)).date()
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
    with db.connect() as con:
        for i, (cid, title, handle, subs) in enumerate([(KITCHEN, "Tiny Kitchen", "@tinykitchen.demo", 740),
                                                        (TRAINS, "Slow Trains", "@slowtrains.demo", 1310)]):
            mine = [v for v in VIDEOS if v[4] == cid and v[1] > 3]
            db.put(con, "channels", {"id": cid, "title": title, "handle": handle, "subs": subs, "colour": i, "status": "ok",
                "added": stamp(NOW + timedelta(seconds=i)), "upto": str(UPTO), "videos_at": stamp(NOW), "numbers_at": stamp(NOW),
                "comments_at": stamp(NOW), "totals": json.dumps({"views": sum(v[2] for v in mine), "engaged": sum(v[2] for v in mine) * (.66 - i * .2),
                "watched": 71 - 28 * i, "start": str(UPTO - timedelta(days=27)), "shorts90": 412000, "hours365": 2140})})
        for d in range(28):
            day = UPTO - timedelta(days=d)
            for cid, size in ((KITCHEN, 5200), (TRAINS, 900)):
                db.put(con, "channel_days", {"channel": cid, "day": str(day), "views": int(size * (1 + 1.6 * math.exp(-d / 2)) * random.uniform(.7, 1.2)),
                                             "engaged": 0, "minutes": 0, "subs_gained": 0, "subs_lost": 0})
        for i, (title, age, views, length, cid, sign, colours) in enumerate(VIDEOS):
            vid, out, short = f"demo{i:07d}", NOW - timedelta(days=age), length < 180
            db.put(con, "videos", {"id": vid, "channel": cid, "title": title, "description": title.split(" #")[0] + ".\n\nMade for the Desk preview.",
                "tags": "[]", "published": stamp(out if age > 0 else NOW), "publish_at": None if age > 0 else stamp(out),
                "privacy": "public" if age > 0 else "private", "seconds": length, "format": "S" if short else "L",
                "thumb": picture(sign, colours, short), "topics": json.dumps(["Food"] if cid == KITCHEN else ["Travel"]), "views": views,
                "likes": views // 28, "comments": sum(c[0] == i for c in COMMENTS), "refreshed": stamp(NOW)})
            if age < 0:
                continue
            db.put(con, "snapshots", {"video": vid, "at": stamp(NOW), "views": views})
            if age > 2:
                db.put(con, "snapshots", {"video": vid, "at": stamp(NOW - timedelta(hours=49)), "views": int(views * (.72 if age < 7 else .97))})
            if age < 4:
                continue
            days = int(age) - 2
            for d in range(days):
                db.put(con, "video_days", {"video": vid, "day": str((out + timedelta(days=d)).date()), "views": int(views * .7 / days)})
            good = min(1.25, .8 + views / 60000)
            db.put(con, "video_numbers", {"video": vid, "upto": str(UPTO), "views": int(views * .7), "engaged": int(views * .7 * .58 * good),
                "minutes": views, "watched": (62 if short else 41) * good, "subs": views // 900, "likes": views // 40, "views28": views})
            curve = [round((34 + 82 * math.exp(-p / 22) + (18 * good if p < 78 else 18 * good - (p - 78) * 1.5)) * (1 if short else .8), 1) for p in range(100)]
            db.put(con, "retention", {"video": vid, "upto": str(UPTO), "points": json.dumps(curve)})
            for name, share in (("SHORTS", .9), ("YT_SEARCH", .06), ("SUBSCRIBER", .03), ("YT_CHANNEL", .01)) if short else (("RELATED_VIDEO", .5), ("YT_SEARCH", .3), ("SUBSCRIBER", .2)):
                db.put(con, "traffic", {"video": vid, "source": name, "views": int(views * .7 * share)})
            db.put(con, "reach", {"video": vid, "channel": cid, "day": str(UPTO), "shown": views * 14, "clicks": views * (.7 + i / 40)})
            db.put(con, "subtitle_checks", {"video": vid, "at": stamp(NOW)})
        times = [f"00:00:{s:02d},000" for s in (1, 7, 14, 20, 27, 33, 40, 46, 52)]
        db.put(con, "subtitles", {"id": "demo", "video": "demo0000002", "language": "en", "name": "", "automatic": 0, "fetched": stamp(NOW),
            "srt": "\n\n".join(f"{i + 1}\n{times[i]} --> {times[i + 1]}\n{w}" for i, w in enumerate(WORDS))})
        for i, (video, who, text, age, reply) in enumerate(COMMENTS):
            db.put(con, "comments", {"id": f"demo{i}", "channel": VIDEOS[video][4], "video": f"demo{video:07d}", "author": who, "text": text,
                                     "at": stamp(NOW - timedelta(hours=age)), "reply": reply, "hidden": 0, "seen": stamp(NOW)})
    for name, value in (("has_key", True), ("synced", stamp(NOW)), ("language", "en"), ("languages", {"at": stamp(NOW), "rows": [{"code": "en", "name": "English"}]})):
        db.save_setting(name, value)
    for cid in (KITCHEN, TRAINS):
        vault.save(cid, {"refresh": "demo", "scopes": sorted(google.SCOPES)})


def shoot():
    desk = server.Desk(0)
    threading.Thread(target=desk.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{desk.port}"

    def chrome(address, name, height, dark):
        who = "dark" if dark else "light"
        file = ROOM / f"{name}.png"
        subprocess.run([CHROME, "--headless=new", f"--user-data-dir={ROOM / who}", "--hide-scrollbars", "--no-first-run", "--virtual-time-budget=6000",
                        f"--blink-settings=preferredColorScheme={0 if dark else 1}", f"--window-size=1280,{height}",
                        f"--screenshot={file}", base + address], check=True, capture_output=True, timeout=60)
        file.replace(HERE / f"{name}.png")

    def all_of(dark, pages):
        path = requests.post(base + "/api/launch", headers={"X-Desk-Key": desk.key, "X-Desk": "1"}, timeout=5).json()["path"]
        for i, (address, name, height) in enumerate(pages):
            chrome(path if not i else address, name, height, dark)  # the one-time link opens the overview and signs the window in

    pages = [("/", "overview", 1130), ("/videos/demo0000002", "video", 1180), ("/schedule", "schedule", 800),
             ("/videos", "videos", 900), ("/comments", "comments", 800), ("/upload", "upload", 900)]
    jobs = [threading.Thread(target=all_of, args=a) for a in ((False, pages), (True, [("/", "overview-dark", 1130)]))]
    [j.start() for j in jobs]
    [j.join() for j in jobs]


fill()
shoot()
