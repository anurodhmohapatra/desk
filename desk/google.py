"""Everything that talks to Google: signing in, and calling the three YouTube APIs."""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
from urllib.parse import urlencode, urlsplit

import requests

from . import DeskError, db, vault

HOSTS = {
    "data": "https://www.googleapis.com/youtube/v3/",
    "upload": "https://www.googleapis.com/upload/youtube/v3/",
    "analytics": "https://youtubeanalytics.googleapis.com/v2/",
    "reporting": "https://youtubereporting.googleapis.com/v1/",
    "token": "https://oauth2.googleapis.com/token",
    "revoke": "https://oauth2.googleapis.com/revoke",
    "auth": "https://accounts.google.com/o/oauth2/v2/auth",
}
A = "https://www.googleapis.com/auth/"
READ = {A + "youtube.readonly", A + "yt-analytics.readonly"}
WRITE = {A + "youtube.upload", A + "youtube.force-ssl"}
SCOPES = READ | WRITE

# Tests point Desk at a stand-in YouTube on this computer. It can never be another computer.
_fake = os.environ.get("DESK_FAKE_GOOGLE")
if _fake:
    if urlsplit(_fake).hostname != "127.0.0.1":
        raise SystemExit("DESK_FAKE_GOOGLE must be on 127.0.0.1")
    HOSTS = {k: f"{_fake}/{k}/" if k in ("data", "upload", "analytics", "reporting") else f"{_fake}/{k}" for k in HOSTS}

_tokens, _lock, _kept = {}, threading.Lock(), threading.local()


def trusted(url):
    """Upload and report addresses come from Google's answers. Never send a sign-in anywhere else."""
    parts = urlsplit(url)
    if _fake:
        ok = url.startswith(_fake + "/")
    else:
        ok = parts.scheme == "https" and (parts.hostname or "").endswith(".googleapis.com")
    if not ok:
        raise DeskError("Google sent an unexpected address, so Desk stopped.", "address")
    return url


# ---- key and sign-in

def save_key(text):
    try:
        data = json.loads(text)
    except ValueError:
        raise DeskError("That is not a key file. Choose the JSON file you downloaded from Google.", "key") from None
    if not isinstance(data, dict) or "installed" not in data:
        raise DeskError("That file is not for a desktop app. Make the key again and choose Desktop app.", "key")
    app = data["installed"]
    if not app.get("client_id") or not app.get("client_secret"):
        raise DeskError("That key file is incomplete. Download it from Google again.", "key")
    vault.save("key", {"id": app["client_id"], "secret": app["client_secret"]})
    db.save_setting("has_key", True)


def start_signin(redirect):
    key = vault.load("key")
    if not key:
        raise DeskError("Add the key from Google first.", "key")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(32)
    url = HOSTS["auth"] + "?" + urlencode({
        "client_id": key["id"], "redirect_uri": redirect, "response_type": "code", "scope": " ".join(sorted(SCOPES)),
        "access_type": "offline", "prompt": "consent", "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256"})
    return url, {"state": state, "verifier": verifier, "redirect": redirect, "at": time.time()}


def finish_signin(pending, code):
    """Swap Google's code for a sign-in, and return the channel it belongs to."""
    key = vault.load("key")
    answer = _token({"client_id": key["id"], "client_secret": key["secret"], "code": code,
                     "code_verifier": pending["verifier"], "grant_type": "authorization_code",
                     "redirect_uri": pending["redirect"]})
    granted = set(answer.get("scope", "").split())
    found = _send("GET", HOSTS["data"] + "channels", answer["access_token"],
                  params={"part": "snippet,statistics,contentDetails", "mine": "true"}) if A + "youtube.readonly" \
        in granted or A + "youtube.force-ssl" in granted else {}
    if not found:
        raise DeskError("Not finished. A box was left unticked on the Google page. Sign in again and tick every box.",
                        "boxes")
    if not found.get("items"):
        raise DeskError("That Google account has no YouTube channel. Sign in again and pick your channel.", "nochannel")
    me = found["items"][0]
    missing = SCOPES - granted
    if missing or not answer.get("refresh_token"):
        return me, False
    vault.save(me["id"], {"refresh": answer["refresh_token"], "scopes": sorted(granted), **key})
    with _lock:
        _tokens[me["id"]] = (answer["access_token"], time.time() + answer.get("expires_in", 3600) - 120)
    return me, True


def _token(data):
    try:
        r = requests.post(HOSTS["token"], data=data, timeout=30)
    except requests.RequestException:
        raise DeskError("Desk could not reach Google. Check your internet connection.", "offline", 502) from None
    try:
        answer = r.json()
    except ValueError:
        answer = {}
    if r.ok:
        return answer
    if answer.get("error") == "invalid_grant":
        raise DeskError("Google has ended this sign-in. Sign in to the channel again.", "signin", 401)
    raise DeskError(f"Google did not finish the sign-in: {answer.get('error_description') or answer.get('error') or r.status_code}",
                    "signin", 401)


def token(channel):
    with _lock:
        kept = _tokens.get(channel)
        if kept and kept[1] > time.time():
            return kept[0]
        saved = vault.load(channel)
        if not saved:
            raise DeskError("Sign in to this channel again.", "signin", 401)
        try:
            answer = _token({"client_id": saved["id"], "client_secret": saved["secret"],
                             "refresh_token": saved["refresh"], "grant_type": "refresh_token"})
        except DeskError as e:
            if e.code == "signin":
                db.run("UPDATE channels SET status='signin' WHERE id=?", channel)
            raise
        _tokens[channel] = (answer["access_token"], time.time() + answer.get("expires_in", 3600) - 120)
        return answer["access_token"]


def can_write(channel):
    saved = vault.load(channel)
    return bool(saved) and WRITE <= set(saved["scopes"])


def need_write(channel):
    if not can_write(channel):
        raise DeskError("Desk may only read this channel. Sign in to it again and tick every box to change things.",
                        "readonly", 403)


def forget(channel):
    """Take back Desk's access at Google, then delete the sign-in from this computer."""
    saved = vault.load(channel)
    if saved:
        try:
            requests.post(HOSTS["revoke"], data={"token": saved["refresh"]}, timeout=15)
        except requests.RequestException:
            pass  # the sign-in is deleted here either way
    vault.forget(channel)
    with _lock:
        _tokens.pop(channel, None)


# ---- calls

WORDS = {
    "quotaExceeded": "YouTube's daily limit for your key is used up. It starts again at midnight Pacific time.",
    "uploadLimitExceeded": "This channel has reached YouTube's upload limit for today. Try again tomorrow.",
    "commentsDisabled": "Comments are turned off here.",
    "accessNotConfigured": "One of the YouTube services is not turned on for your key. Do step 2 of the setup again.",
    "SERVICE_DISABLED": "One of the YouTube services is not turned on for your key. Do step 2 of the setup again.",
    "insufficientPermissions": "Desk is not allowed to do this. Sign in to the channel again and tick every box.",
    "ACCESS_TOKEN_SCOPE_INSUFFICIENT": "Desk is not allowed to do this. Sign in to the channel again and tick every box.",
    "youtubeSignupRequired": "That Google account has no YouTube channel.",
    "videoNotFound": "YouTube no longer has this video.",
    "invalidPublishAt": "YouTube did not accept that time. Pick a time in the future.",
}


def problem(r):
    try:
        error = r.json()["error"]
        reasons = [e.get("reason") for e in error.get("errors", [])] + [d.get("reason") for d in error.get("details", [])]
        message = error.get("message", "")
    except (ValueError, KeyError, TypeError, AttributeError):
        reasons, message = [], ""
    for reason in reasons:
        if reason in WORDS:
            return DeskError(WORDS[reason], reason, r.status_code)
    reason = next(filter(None, reasons), "youtube")
    return DeskError(f"YouTube said no: {message or r.status_code}", reason, r.status_code)


def _send(method, url, access, tries=1, raw=False, **kw):
    headers = {"Authorization": "Bearer " + access, **kw.pop("headers", {})}
    for turn in range(tries):
        last = turn == tries - 1
        try:
            if method == "GET":  # reading reuses its connection, which is quicker
                _kept.web = web = getattr(_kept, "web", None) or requests.Session()
            else:
                web = requests
            r = web.request(method, url, headers=headers, timeout=60, **kw)
        except requests.RequestException:
            if not last:
                time.sleep(2 ** turn)
                continue
            if method == "GET":
                raise DeskError("Desk could not reach YouTube. Check your internet connection.", "offline", 502) from None
            raise DeskError("YouTube did not answer, so this may or may not have gone through. Sync and look before "
                            "you try again.", "unsure", 502) from None
        if r.status_code >= 500 and not last:
            time.sleep(2 ** turn)
            continue
        if not r.ok:
            raise problem(r)
        return r if raw else (r.json() if r.content else {})


def get(channel, api, path, **params):
    return _send("GET", HOSTS[api] + path, token(channel), tries=3, params=params)


def get_all(channel, api, path, key, pages=1000, **params):
    items = []
    for _ in range(pages):
        data = get(channel, api, path, **params)
        items += data.get(key, [])
        if not data.get("nextPageToken"):
            break
        params["pageToken"] = data["nextPageToken"]
    return items


def download(channel, url, **params):
    return _send("GET", trusted(url), token(channel), tries=3, raw=True, params=params).content


def write(channel, method, api, path, body=None, data=None, headers=None, raw=False, **params):
    """A change on YouTube. Sent once only, so a slow answer can never post something twice."""
    need_write(channel)
    kw = {"json": body} if body is not None else {"data": data} if data is not None else {}
    return _send(method, HOSTS[api] + path, token(channel), params=params, headers=headers or {}, raw=raw, **kw)


def report(channel, start, end, **params):
    data = get(channel, "analytics", "reports", ids="channel==MINE", startDate=str(start), endDate=str(end), **params)
    names = [c["name"] for c in data.get("columnHeaders", [])]
    return [dict(zip(names, r)) for r in data.get("rows") or []]
