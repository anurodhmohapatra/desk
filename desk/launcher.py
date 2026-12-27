"""Opening Desk in the browser, and adding the icon and the daily sync to the computer."""
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
import webbrowser
from importlib.resources import as_file, files
from pathlib import Path

import requests

from . import DeskError, __version__, db
from .server import key

LABEL = "app.desk.sync"


def find():
    """The address of a running Desk, or None."""
    try:
        port = json.loads((db.home() / "server.json").read_text())["port"]
        base = f"http://127.0.0.1:{port}"
        if requests.get(base + "/api/ping", headers={"X-Desk-Key": key()}, timeout=3).json().get("desk"):
            return base
    except (OSError, ValueError, KeyError, requests.RequestException):
        pass
    return None


def me(*args):
    """The command that runs Desk again, whatever way it was installed."""
    return [sys.executable, "-m", "desk", *args]


def background():
    with open(db.home() / "desk.log", "w") as log:
        extra = {"creationflags": 0x00000008 | 0x08000000} if sys.platform == "win32" else {"start_new_session": True}
        subprocess.Popen(me("serve"), stdout=log, stderr=log, stdin=subprocess.DEVNULL, cwd=db.home(), **extra)
    for _ in range(100):
        time.sleep(0.1)
        base = find()
        if base:
            return base
    raise DeskError(f"Desk did not start. The details are in {db.home() / 'desk.log'}")


def app_browser():
    """A browser that can show a page as an app, in a window without tabs or an address bar."""
    if sys.platform == "darwin":
        for name in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
            for folder in (Path("/Applications"), Path.home() / "Applications"):
                if (folder / f"{name}.app").exists():
                    return ["open", "-na", str(folder / f"{name}.app"), "--args"]
    elif sys.platform == "win32":
        for base in filter(None, map(os.environ.get, ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"))):
            for path in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
                if (Path(base) / path).exists():
                    return [str(Path(base) / path)]
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            if shutil.which(name):
                return [name]
    return None


def open_desk(window=None):
    """Without a choice made here, the one saved in Desk is used. The icon opens Desk this way."""
    if window is None:
        window = db.setting("open_in") == "window"
    return show(find() or background(), window)


def show(base, window=False):
    """Open the Desk that is running at this address, in a browser tab or in a window of its own."""
    path = requests.post(base + "/api/launch", headers={"X-Desk-Key": key(), "X-Desk": "1"}, timeout=5).json()["path"]
    browser = app_browser() if window else None
    if browser:
        subprocess.Popen([*browser, f"--app={base}{path}", "--window-size=1320,900"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(base + path)
    return base


def install(apps=None, agents=None, start=True, daily=True):
    """Add the icon and, unless `daily` is False, a sync every morning. Returns what was made."""
    if sys.platform == "darwin":
        return _mac(Path(apps or Path.home() / "Applications"), Path(agents or Path.home() / "Library/LaunchAgents"), start, daily)
    if sys.platform == "win32":
        return _windows(daily)
    raise DeskError("Desk can add its icon on Mac and Windows. Here, run: desk open")


NO_SYNC = "No daily sync. Desk still syncs whenever it is open"


def _mac(apps, agents, start, daily):
    app = apps / "Desk.app"
    if app.exists() and not (app / "Contents/Resources/made-by-desk").exists():
        raise DeskError(f"There is already another app at {app}, so nothing was changed.")
    for folder in ("MacOS", "Resources"):
        (app / "Contents" / folder).mkdir(parents=True, exist_ok=True)
    (app / "Contents/Resources/made-by-desk").touch()
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "Desk", "CFBundleDisplayName": "Desk", "CFBundleIdentifier": "app.desk.open",
        "CFBundleExecutable": "Desk", "CFBundleIconFile": "Desk", "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": __version__, "LSMinimumSystemVersion": "12.0", "LSUIElement": True}))
    script = app / "Contents/MacOS/Desk"
    command = " ".join("'" + a.replace("'", "'\\''") + "'" for a in me("open"))
    script.write_text(f"""#!/bin/sh
{command} 2>/dev/null && exit 0
osascript -e 'display alert "Desk did not open" message "Install Desk again, then run: desk install"'
""")
    script.chmod(0o755)
    with as_file(files("desk").joinpath("web", "icon.icns")) as icon:
        shutil.copyfile(icon, app / "Contents/Resources/Desk.icns")
    plist, who = agents / f"{LABEL}.plist", f"gui/{os.getuid()}"
    if not daily:
        if start:
            subprocess.run(["launchctl", "bootout", f"{who}/{LABEL}"], capture_output=True)
        plist.unlink(missing_ok=True)
        return [f"The Desk icon: {app}", NO_SYNC]
    agents.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plistlib.dumps({
        "Label": LABEL, "ProgramArguments": me("sync", "--quiet"), "ProcessType": "Background",
        "StartCalendarInterval": {"Hour": 9, "Minute": 7}, "StandardOutPath": str(db.home() / "sync.log"),
        "StandardErrorPath": str(db.home() / "sync.log")}))
    if start:
        subprocess.run(["launchctl", "bootout", f"{who}/{LABEL}"], capture_output=True)
        subprocess.run(["launchctl", "bootstrap", who, str(plist)], check=True, capture_output=True)
    return [f"The Desk icon: {app}", "A sync every morning at 9:07, or when the computer next wakes"]


def _windows(daily):
    quiet = str(Path(sys.executable).with_name("pythonw.exe"))
    menu = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Desk.lnk"
    icon = db.home() / "Desk.ico"
    icon.write_bytes(files("desk").joinpath("web", "icon.ico").read_bytes())
    q = lambda s: "'" + str(s).replace("'", "''") + "'"
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({q(menu)});$s.TargetPath={q(quiet)};"
                    f"$s.Arguments='-m desk open';$s.IconLocation={q(icon)};$s.Save()"], check=True, capture_output=True)
    if not daily:
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", "Desk sync"], capture_output=True)
        return ["Desk in the Start menu", NO_SYNC]
    subprocess.run(["schtasks", "/Create", "/F", "/SC", "DAILY", "/ST", "09:07", "/TN", "Desk sync", "/TR",
                    f'"{quiet}" -m desk sync --quiet'], check=True, capture_output=True)
    return ["Desk in the Start menu", "A sync every morning at 9:07"]


def uninstall():
    """Take away the icon and the daily sync. The numbers and sign-ins stay."""
    if sys.platform == "darwin":
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        (Path.home() / f"Library/LaunchAgents/{LABEL}.plist").unlink(missing_ok=True)
        app = Path.home() / "Applications/Desk.app"
        if (app / "Contents/Resources/made-by-desk").exists():
            shutil.rmtree(app)
    elif sys.platform == "win32":
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", "Desk sync"], capture_output=True)
        (Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Desk.lnk").unlink(missing_ok=True)
