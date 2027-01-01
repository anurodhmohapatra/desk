"""Makes the pictures for docs/index.html: the real Desk with the demo's made-up channels. Never touches real channels.

    uv run python docs/make_pictures.py
"""
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import requests

HERE, ROOM = Path(__file__).parent, Path(tempfile.mkdtemp())
sys.path.insert(0, str(HERE.parent))

from desk import demo, server  # noqa: E402

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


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
            chrome(path if not i else address, name, height, dark)  # the one-time link opens the home screen and signs the window in

    pages = [("/", "overview", 830), ("/videos/demo0000002", "video", 1180), ("/schedule", "schedule", 800),
             ("/videos", "videos", 900), ("/comments", "comments", 800), ("/upload", "upload", 900)]
    jobs = [threading.Thread(target=all_of, args=a) for a in ((False, pages), (True, [("/", "overview-dark", 830)]))]
    [j.start() for j in jobs]
    [j.join() for j in jobs]


demo.prepare(ROOM / "desk")
shoot()
