"""Makes docs/demo.mp4, docs/demo.gif and docs/social.png from the demo's made-up channels. Needs Chrome and ffmpeg.

    uv run --with playwright python docs/make_video.py
    uv run --with playwright python docs/make_video.py social    (only the picture)
"""
import base64
import json
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

HERE, ROOM = Path(__file__).parent, Path(tempfile.mkdtemp())
sys.path.insert(0, str(HERE.parent))

from desk import db, demo, server  # noqa: E402

FPS, W, H = 15, 1280, 800
COMMAND = "uvx --from git+https://github.com/anurodhmohapatra/desk desk demo"
LOGO = "data:image/png;base64," + base64.b64encode((HERE / "logo.png").read_bytes()).decode()
FONT = "font-family:'IBM Plex Sans',system-ui,sans-serif"
EXTRAS = """() => {
  document.body.insertAdjacentHTML('beforeend', `<div id="cap" style="position:fixed;left:50%;bottom:28px;transform:translateX(-50%);background:#16181D;
    color:#fff;font-size:21px;font-weight:500;padding:12px 22px;border-radius:8px;z-index:9;white-space:nowrap"></div>
    <svg id="cur" width="26" height="26" viewBox="0 0 24 24" style="position:fixed;left:0;top:0;z-index:10;pointer-events:none"><path d="M4 2l15 12-7 1 4 7-3 1-4-7-5 5z" fill="#16181D" stroke="#fff" stroke-width="1.5"/></svg>`);
  document.documentElement.style.scrollbarWidth = 'none';
}"""


class Film:
    def __init__(self, page):
        self.page, self.n, self.at = page, 0, (900, 520)

    def hold(self, seconds):
        for _ in range(round(seconds * FPS)):
            self.frame()

    def frame(self):
        self.page.screenshot(path=ROOM / f"{self.n:05d}.png")
        self.n += 1

    def say(self, words):
        self.page.evaluate("w => document.querySelector('#cap').textContent = w", words)

    def cursor(self):
        self.page.evaluate("([x, y]) => document.querySelector('#cur').style.transform = `translate(${x}px,${y}px)`", self.at)

    def click(self, where):
        box = self.page.locator(where).first.bounding_box()
        (a, b), x, y = self.at, box["x"] + min(box["width"] / 2, 90), box["y"] + box["height"] / 2
        for i in range(1, 11):
            t = i / 10
            t = t * t * (3 - 2 * t)
            self.at = (a + (x - a) * t, b + (y - b) * t)
            self.cursor()
            self.frame()
        self.page.mouse.click(x, y)
        self.page.wait_for_timeout(400)

    def scroll(self, to, seconds=1.2):
        start, steps = self.page.evaluate("scrollY"), round(seconds * FPS)
        for i in range(1, steps + 1):
            t = i / steps
            self.page.evaluate("y => scrollTo(0, y)", start + (to - start) * t * t * (3 - 2 * t))
            self.frame()


def card(inside):
    return f'<body style="margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;background:#fff;color:#16181D;{FONT}">{inside}</body>'


def start_card(typed):
    return card(f'<img src="{LOGO}" width="96"><h1 style="font-size:44px;margin:18px 0 6px">Desk</h1><p style="font-size:23px;margin:0 0 40px;color:#5B6068">'
                f'A free YouTube dashboard that runs on your own computer</p><div style="background:#16181D;color:#E8EAED;font:20px ui-monospace,Menlo,monospace;'
                f'padding:22px 26px;border-radius:10px;width:930px;box-sizing:border-box">$ {typed}<span style="background:#8AABFF">&nbsp;</span></div>')


def film(browser, base, path):
    page = browser.new_page(viewport={"width": W, "height": H}, color_scheme="light")
    f = Film(page)
    page.set_content(start_card(""))
    f.hold(.6)
    for i in range(3, len(COMMAND) + 3, 3):
        page.set_content(start_card(COMMAND[:i]))
        f.frame()
    f.hold(1)
    page.goto(base + path, wait_until="networkidle")
    page.evaluate(EXTRAS)
    f.cursor()
    f.say("All your channels in one place (these are made up)")
    f.hold(3)
    f.say("What is gaining views right now")
    f.scroll(130)
    f.hold(2)
    f.click("a[href='/videos/demo0000002']")
    f.say("The moment people leave your video")
    f.hold(2.8)
    f.say("...and what you were saying")
    f.scroll(330)
    f.hold(3)
    f.scroll(0, .6)
    f.click("nav a[href='/schedule']")
    f.say("Everything that is waiting to go out")
    f.hold(2.6)
    f.click("nav a[href='/comments']")
    f.say("Comments that still need a reply")
    f.hold(2.4)
    f.click("a.main[href='/upload']")
    f.say("Upload and schedule from the same place")
    f.hold(2.6)
    page.set_content(card(f'<img src="{LOGO}" width="96"><h1 style="font-size:40px;margin:18px 0 8px">Free. No account. No server.</h1>'
                          '<p style="font-size:24px;color:#5B6068;margin:0">github.com/anurodhmohapatra/desk</p>'))
    f.hold(2.6)
    page.close()
    source = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(ROOM / "%05d.png")]
    subprocess.run([*source, "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(HERE / "demo.mp4")], check=True)
    subprocess.run([*source, "-vf", "fps=7.5,scale=880:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
                    str(HERE / "demo.gif")], check=True)
    print(f"{f.n / FPS:.0f} seconds")


def add_instagram():
    """A made-up Instagram account, only for the picture: the demo itself has YouTube channels."""
    account, now = "demoinstagram", datetime.now(timezone.utc).replace(microsecond=0)
    upto = datetime.fromisoformat(db.one("SELECT max(upto) AS upto FROM channels")["upto"]).date()
    views = [round(1500 * (1 + .9 / (1 + d)) * (1 + .12 * (-1) ** d)) for d in range(28)]
    with db.connect() as con:
        db.put(con, "channels", {"id": account, "site": "instagram", "title": "Tiny Kitchen on Instagram", "handle": "@tinykitchen.demo",
            "subs": 460, "colour": 2, "status": "ok", "added": demo.stamp(now + timedelta(seconds=9)), "upto": str(upto), "videos_at": demo.stamp(now),
            "numbers_at": demo.stamp(now), "comments_at": demo.stamp(now), "totals": json.dumps({"views": sum(views), "reach": sum(views) // 2})})
        for d, n in enumerate(views):
            db.put(con, "channel_days", {"channel": account, "day": str(upto - timedelta(days=d)), "views": n})
        for i, (title, age, seen, sign, colours) in enumerate([("The rice trick, in ten seconds", 1, 3400, "🍚", "#F09AC8,#9B2C6B"),
                                                               ("Chutney, but faster", 3, 9800, "🌶️", "#FF8A5B,#9B2226")]):
            db.put(con, "videos", {"id": f"{account}{i}", "channel": account, "title": title, "published": demo.stamp(now - timedelta(days=age)),
                "privacy": "public", "format": "R", "thumb": demo.picture(sign, colours, True), "views": seen, "likes": seen // 20, "comments": 0})
            db.put(con, "post_numbers", {"video": f"{account}{i}", "at": demo.stamp(now), "reach": seen // 2, "skipped": 31 - 4 * i})


def social(browser, base, path):
    """The picture shown when the GitHub link is shared. Upload it by hand in the repository's settings."""
    add_instagram()
    page = browser.new_page(viewport={"width": 1280, "height": 1130}, color_scheme="light")
    page.goto(base + path, wait_until="networkidle")
    shot = "data:image/png;base64," + base64.b64encode(page.screenshot()).decode()
    page.set_viewport_size({"width": 1280, "height": 640})
    page.set_content(f'<body style="margin:0;height:640px;overflow:hidden;position:relative;background:#F1F3F6;color:#16181D;{FONT}">'
                     f'<div style="position:absolute;left:64px;top:130px;width:450px"><img src="{LOGO}" width="104" style="margin-left:-8px"><h1 style="font-size:76px;margin:16px 0 10px;letter-spacing:-.02em">Desk</h1>'
                     '<p style="font-size:33px;line-height:1.3;margin:0">A free YouTube and Instagram dashboard that runs on your own computer</p></div>'
                     f'<img src="{shot}" style="position:absolute;left:570px;top:72px;width:860px;border:1px solid #DFE2E6;border-radius:12px;box-shadow:0 20px 60px #16181d2e"></body>')
    page.screenshot(path=HERE / "social.png")


demo.prepare(ROOM / "desk")
desk = server.Desk(0, demo=demo.NOTE)
threading.Thread(target=desk.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{desk.port}"


def link():
    """A link that signs one window in, once."""
    return requests.post(base + "/api/launch", headers={"X-Desk-Key": desk.key, "X-Desk": "1"}, timeout=5).json()["path"]


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome")
    if sys.argv[1:] != ["social"]:
        film(browser, base, link())
    social(browser, base, link())
    browser.close()
