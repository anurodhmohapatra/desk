"""Every endpoint, used through the real server against the stand-in YouTube."""
import hashlib
import http.client
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests
from conftest import A, B, KEY

from desk import DeskError, actions, db, server, stats, sync, vault

VIDEO = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 14  # 3.6 kB, so four pieces of 1000
SRT = "1\r\n00:00:01,000 --> 00:00:03,000\r\nनमस्ते\r\n\r\n2\r\n00:00:04,000 --> 00:00:05,500\r\nWorld\r\n".encode()
later = lambda **k: (datetime.now(timezone.utc) + timedelta(**k)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def finish(app, jid, want="done"):
    for _ in range(500):
        j = next(j for j in app.get("/api/jobs")["rows"] if j["id"] == jid)
        if j["state"] == want:
            return j
        assert j["state"] not in ("failed", "cancelled", "done"), j
        time.sleep(.02)
    raise AssertionError(j)


def details(app, data=VIDEO, **more):
    file = app.put("/api/files/video?name=film.mp4", data)["file"]
    return {"channel": A, "title": "A new film", "video": file, "when": "private", "kids": False, **more}


# ---- safety of the server itself

def test_strangers_are_refused(app):
    for path in ("/api/state", "/api/overview", "/web/app.js"):
        assert requests.get(app.base + path).status_code == 403
    assert "from its icon" in requests.get(app.base + "/").text
    assert app.web.get(app.base + "/api/state", headers={"Host": "evil.example"}).status_code == 403
    assert app.web.post(app.base + "/api/sync", headers={"Origin": "https://evil.example"}).status_code == 403
    assert app.web.post(app.base + "/api/sync", headers={"X-Desk": None}).status_code == 403
    assert app.server.server_address[0] == "127.0.0.1"


def test_a_refused_request_does_not_break_the_next_one(app):
    url = app.base + "/api/sync"
    small = app.web.post(url, headers={"X-Desk": None}, data=b"x" * 1000)
    assert small.status_code == 403 and "Connection" not in small.headers
    line = http.client.HTTPConnection("127.0.0.1", app.server.port, timeout=10)
    line.request("POST", "/api/key", headers={"X-Desk": "1", "X-Desk-Key": app.server.key, "Content-Length": str(1024 * 1024 + 1)})
    big = line.getresponse()  # only announced: Windows can lose an answer that comes while the body is still being sent
    assert big.status == 413 and big.headers["Connection"] == "close"
    line.close()
    assert app.get("/api/ping")["desk"]


def test_window_code_works_once(app):
    path = app.post("/api/launch")["path"]
    assert requests.get(app.base + path, allow_redirects=False).status_code == 302
    assert requests.get(app.base + path, allow_redirects=False).status_code == 403


def test_pages_and_files(app):
    for path in ("/", "/numbers", "/schedule", "/videos", "/videos/short000002", "/upload", "/comments", "/setup", "/setup/channels"):
        r = app.web.get(app.base + path)
        assert r.status_code == 200 and "app.js" in r.text and "script-src 'self'" in r.headers["Content-Security-Policy"]
    for name in ("app.js", "style.css", "theme.js", "icon.png"):
        assert app.web.get(app.base + "/web/" + name).ok
    for path in ("/nope", "/web/none.js", "/web/..%2fdb.py", "/api/nope", "/videos/x"):
        assert app.web.get(app.base + path).status_code == 404
    assert app.web.get(app.base + "/api/sync").status_code == 405
    assert app.web.get(app.base + "/pages.zip").content[:2] == b"PK"
    assert app.get("/api/ping")["desk"]


# ---- setup

@pytest.mark.parametrize("text", ["hello", "[]", '{"web": {}}', '{"installed": {"client_id": "x"}}'])
def test_bad_key_files(empty, text):
    assert empty.post("/api/key", text, 400)["code"] == "key"
    assert empty.get("/api/state")["key"] is False


def test_signin_without_key(empty):
    assert empty.post("/api/signin", status=400)["code"] == "key"


def test_setup_and_signin(empty):
    empty.post("/api/key", KEY)
    page = empty.signin(A)
    assert "/setup/channels" in page.text
    s = empty.get("/api/state")
    assert s["key"] and [c["title"] for c in s["channels"]] == ["Asli Test"] and s["channels"][0]["write"] and not s["signin"]
    assert empty.get("/api/overview")["first"] is True
    empty.signin(B)
    assert [c["colour"] for c in empty.get("/api/state")["channels"]] == [0, 1]
    empty.signin(A)  # again: no second copy
    assert len(empty.get("/api/state")["channels"]) == 2


def test_signin_problems(empty):
    empty.post("/api/key", KEY)
    empty.world.leave_out = ("youtube.force-ssl",)
    empty.signin(A)
    s = empty.get("/api/state")
    assert s["channels"] == [] and "unticked" in s["signin"]["text"] and s["signin"]["title"] == "Asli Test"
    assert vault.load(A) is None
    empty.world.leave_out, empty.world.deny = (), True
    empty.signin(A)
    assert "cancelled" in empty.get("/api/state")["signin"]["text"]
    empty.world.deny = False
    assert empty.web.get(empty.base + "/signed-in?code=x&state=made-up").status_code == 400
    empty.world.next_channel = None
    url = empty.post("/api/signin")["url"]
    empty.web.get(url)
    assert "no YouTube channel" in empty.get("/api/state")["signin"]["text"]


def test_secrets_stay_out_of_the_database(app):
    raw = (db.home() / "desk.db").read_bytes() + b"".join(p.read_bytes() for p in db.home().glob("desk.db-*"))
    for c in (A, B):
        assert vault.load(c)["refresh"].encode() not in raw
    assert b"test-secret" not in raw
    if os.name != "nt":  # Windows keeps this folder private by itself
        assert (db.home() / "window.key").stat().st_mode & 0o77 == 0
        assert (db.home() / "desk.db").stat().st_mode & 0o77 == 0


def test_remove_channel(app):
    refresh = vault.load(B)["refresh"]
    app.post(f"/api/channels/{B}/remove")
    assert refresh in app.world.revoked and vault.load(B) is None
    assert [c["id"] for c in app.get("/api/state")["channels"]] == [A]
    for t in ("videos", "comments"):
        assert db.one(f"SELECT count(*) AS n FROM {t} WHERE channel=?", B)["n"] == 0
    app.post("/api/channels/UCnobody/remove", status=404)


def test_every_channel_has_its_own_colour(app):
    """An older Desk had six colours, so a seventh channel shared one."""
    with db.connect() as con:
        for i in range(2, 7):
            db.put(con, "channels", {"id": f"UC{i}", "title": f"Channel {i}", "colour": i % 6, "status": "ok", "added": f"2099-01-0{i}T00:00:00Z"})
        assert db.colour(con, "new") == 6 and db.colour(con, "UC6") == 0
    db._ready.clear()  # as if Desk starts again
    assert [r["colour"] for r in db.rows("SELECT colour FROM channels ORDER BY added, id")] == [0, 1, 2, 3, 4, 5, 6]


# ---- reading

def test_overview(app):
    o = app.get("/api/overview")
    a, b = o["channels"]
    assert a["subs"] == 62 and a["views"] > 20000 and round(a["stayed"]) == 60 and a["watched"] == 71.5
    assert b["views"] is None and b["ready"]  # a channel too new to be counted
    assert o["headline"]["channel"] == "Asli Test" and 2 / 3 <= o["headline"]["share"] / 100 + .005
    assert len(o["days"]) == 8 and o["days"][-1]["day"] == o["upto"]
    assert [v["id"] for v in o["coming"]] == ["waiting0001", "waiting0002"]
    gains = {v["id"]: v["gain"] for v in o["gaining"]["items"]}
    assert gains["short000000"] == 900 and gains["short000001"] == 1900  # both came out after the last counted day
    assert o["earning"][0]["kind"] == "shorts" and o["earning"][0]["have"] > 0 and o["earning"][1]["have"] is None


def test_gaining_uses_own_counts(app):
    """After two days of syncing, the gain is measured from Desk's own count."""
    old = sync.ago(2.1)
    for v in ("short000002", "short000004"):
        db.run("INSERT INTO snapshots VALUES(?,?,?)", v, old, 1000)
    got = app.get("/api/overview")["gaining"]
    assert got["since"] == old and got["items"][0]["id"] == "short000002" and got["items"][0]["gain"] == 23000


def test_videos(app):
    d = app.get("/api/videos")
    rows = {r["id"]: r for r in d["rows"]}
    assert len(rows) == 13
    assert rows["short000002"]["title"] == "The big hit" and rows["short000002"]["format"] == "S"
    assert rows["short000002"]["usual"] > 3 and rows["short000000"]["usual"] is None and rows["short000000"]["early"]
    assert rows["longvideo01"]["format"] == "L" and rows["longvideo01"]["clicks"] is None
    assert rows["waiting0001"]["privacy"] == "private" and rows["waiting0001"]["publish_at"]
    names = {t["topic"] for t in d["topics"][""]}
    assert "Knowledge" in names and all(t["count"] >= 3 for t in d["topics"][""])
    assert json.loads(db.one("SELECT topics FROM videos WHERE id='short000006'")["topics"]) == ["Knowledge", "Lifestyle"]


def test_video_page(app):
    v = app.get("/api/videos/short000002")
    w = v["watching"]
    assert len(w["points"]) == 100 and len(w["usual"]) == 100 and w["drop"]["to"] - w["drop"]["from"] == 10
    assert w["drop"]["before"] > w["drop"]["after"] and w["said"] == []
    assert v["sources"][0]["name"] == "Shorts feed" and v["sources"][-1]["name"] == "New thing"
    assert abs(sum(s["share"] for s in v["sources"]) - 100) < 1
    v = app.post("/api/videos/short000002/words")
    assert v["watching"]["said"][-1]["words"] == "आपको क्या लगता है?" and v["subtitles"][0]["language"] == "hi"
    n = len(app.world.calls)
    app.post("/api/videos/short000002/words")  # kept: YouTube is not asked again
    assert len(app.world.calls) == n
    assert app.get("/api/videos/short000000")["watching"] is None
    assert app.get("/api/videos/nothere0000", 404)["code"] == "video"


def test_click_rate_arrives_on_the_second_sync(app):
    assert app.world.jobs[A]
    sync.sync()
    row = next(r for r in app.get("/api/videos")["rows"] if r["id"] == "longvideo01")
    assert round(row["clicks"], 2) == 4.0  # weighed by impressions, and the corrected file replaced the first
    sync.sync()
    assert db.one("SELECT sum(shown) AS n FROM reach WHERE channel=?", A)["n"] == 2000


def test_schedule_and_comments(app):
    ids = [v["id"] for v in app.get("/api/schedule")["videos"]]
    assert "waiting0001" in ids and "private0001" not in ids
    rows = {c["id"]: c for c in app.get("/api/comments")["rows"]}
    assert set(rows) == {"Ugw1", "Ugw2", "Ugw3", "Ugw4"}  # the channel's own comment is left out
    assert rows["Ugw1"]["reply"] is None and rows["Ugw2"]["reply"] == "Thank you!"
    assert rows["Ugw3"]["reply"] == "Late reply"  # it was behind YouTube's first five replies


def test_languages(app):
    got = app.get("/api/languages")
    assert {"hi", "en", "hi-Latn"} <= {r["code"] for r in got["rows"]}
    n = len(app.world.calls)
    app.get("/api/languages")
    assert len(app.world.calls) == n


# ---- sync

def test_sync_button_and_deleted_video(app):
    del app.world.videos["short000007"]
    app.world.videos["short000006"]["statistics"]["viewCount"] = "5000"
    app.world.threads.pop(0)
    before = db.setting("synced")
    time.sleep(1.1)
    app.post("/api/sync")
    for _ in range(300):
        if db.setting("synced") != before and not app.get("/api/state")["syncing"]:
            break
        time.sleep(.02)
    ids = {r["id"]: r for r in app.get("/api/videos")["rows"]}
    assert "short000007" not in ids and ids["short000006"]["views"] == 5000
    assert "Ugw1" not in {c["id"] for c in app.get("/api/comments")["rows"]}


def test_two_syncs_do_not_run_together(app):
    db.save_setting("syncing", db.now())
    assert sync.sync() is None
    db.save_setting("syncing", sync.ago(1))  # left behind by a crash
    assert sync.sync() is not None


def test_one_bad_part_does_not_stop_the_rest(app):
    app.world.faults = [{"on": "commentThreads", "do": 403, "reason": "commentsDisabled", "times": 1}]
    result = sync.sync()
    assert "turned off" in result["Asli Test"][0] and result["Pothi <b>Test</b>"] == []
    assert "turned off" in app.get("/api/overview")["channels"][0]["note"]
    app.world.faults = [{"on": "/data/videos", "do": 503, "times": 2}]
    assert sync.sync() == {"Asli Test": [], "Pothi <b>Test</b>": []}  # a short hiccup is tried again


def test_quota_and_ended_signin(app):
    app.world.faults = [{"on": "GET /data/channels", "do": 403, "reason": "quotaExceeded", "times": 1}]
    assert "daily limit" in sync.sync()["Asli Test"][0]
    from desk import google
    google._tokens.clear()
    app.world.refresh.pop(vault.load(A)["refresh"])
    assert "ended this sign-in" in sync.sync()["Asli Test"][0]
    assert app.get("/api/state")["channels"][0]["status"] == "signin"
    app.signin(A)
    assert app.get("/api/state")["channels"][0]["status"] == "ok"


def test_data_goes_30_days_after_a_signin_ends(app):
    db.run("UPDATE channels SET status='signin', videos_at=? WHERE id=?", sync.ago(29), A)
    sync.forget_ended()
    assert db.one("SELECT count(*) AS n FROM videos WHERE channel=?", A)["n"] == 11
    db.run("UPDATE channels SET videos_at=?", sync.ago(31))
    sync.forget_ended()
    assert [db.one("SELECT count(*) AS n FROM videos WHERE channel=?", c)["n"] for c in (A, B)] == [0, 2]
    assert app.get("/api/overview")["channels"][0]["views"] is None


# ---- editing

def test_edit_keeps_everything_else(app):
    v = app.world.videos["short000004"]
    old = json.loads(json.dumps({k: v[k] for k in ("snippet", "status")}))
    got = app.post("/api/videos/short000004", {"title": "Better title"})
    assert got["full_title"] == "Better title"
    assert v["snippet"] == {**old["snippet"], "title": "Better title"} and v["status"] == old["status"]
    app.post("/api/videos/short000004", {"privacy": "unlisted"})
    assert v["status"] == {**old["status"], "privacyStatus": "unlisted"}
    app.post("/api/videos/short000004", {"description": "", "tags": []})
    assert v["snippet"]["description"] == "" and "tags" not in v["snippet"] and v["snippet"]["title"] == "Better title"


def test_edit_never_calls_a_hindi_video_english(app):
    s = app.world.videos["short000004"]["snippet"]
    del s["defaultAudioLanguage"]
    app.post("/api/videos/short000004", {"title": "Better title"})
    assert app.world.videos["short000004"]["snippet"]["defaultAudioLanguage"] == "hi"  # as the channel's other videos
    for v in app.world.videos.values():
        v["snippet"].pop("defaultAudioLanguage", None)
    app.world.videos["short000005"]["snippet"]["defaultLanguage"] = "ta"
    app.post("/api/videos/short000005", {"title": "Better title"})
    assert app.world.videos["short000005"]["snippet"]["defaultAudioLanguage"] == "ta"  # as its own title


def test_two_quick_edits_both_stay(app):
    assert app.post("/api/videos/short000004", {"title": "First"})["full_title"] == "First"
    app.post("/api/videos/short000004", {"description": "Second"})
    s = app.world.videos["short000004"]["snippet"]
    assert (s["title"], s["description"]) == ("First", "Second")
    app.post("/api/videos/short000004", {"tags": ["new"]})
    assert app.post("/api/videos/short000004", {"title": "Third"})["full_title"] == "Third"
    assert app.world.videos["short000004"]["snippet"]["tags"] == ["new"]
    app.world.videos["short000004"]["stale"] = 5
    sync.sync()
    assert app.get("/api/videos/short000004")["full_title"] == "Third"  # a sync does not bring the old one back


def test_editing_a_waiting_video_keeps_its_time(app):
    at = app.world.videos["waiting0001"]["status"]["publishAt"]
    app.post("/api/videos/waiting0001", {"title": "New name", "privacy": "private"})
    assert app.world.videos["waiting0001"]["status"]["publishAt"] == at


@pytest.mark.parametrize("change", [{"title": ""}, {"title": "x" * 101}, {"title": "a < b"}, {"description": "é" * 2501},
                                    {"tags": ["x" * 499, "yy"]}, {"privacy": "secret"}, {"title": 5}])
def test_bad_edits_are_stopped_here(app, change):
    n = len(app.world.calls)
    app.post("/api/videos/short000004", change, 400)
    assert not [c for c in app.world.calls[n:] if c.startswith("PUT")]


def test_change_time(app):
    at = later(days=3)
    app.post("/api/videos/waiting0001/time", {"at": at})
    s = app.world.videos["waiting0001"]["status"]
    assert s["publishAt"] == at.replace(".000", "") and s["embeddable"] and s["selfDeclaredMadeForKids"] is False
    app.post("/api/videos/waiting0001/time", {"at": None})
    assert "publishAt" not in app.world.videos["waiting0001"]["status"]
    assert "waiting0001" not in [v["id"] for v in app.get("/api/schedule")["videos"]]
    app.post("/api/videos/private0001/time", {"at": at})
    assert app.world.videos["private0001"]["status"]["publishAt"]
    for body in ({"at": later(minutes=-5)}, {"at": "soon"}, {"at": 5}, {}):
        assert app.post("/api/videos/waiting0001/time", body, 400)["code"] == "time"
    assert "already out" in app.post("/api/videos/short000004/time", {"at": at}, 400)["error"]


def test_thumbnail(app):
    app.put("/api/videos/short000004/thumbnail", b"\x89PNG", headers={"Content-Type": "image/png"})
    assert app.world.videos["short000004"]["thumbnail"] == b"\x89PNG"
    app.put("/api/videos/short000004/thumbnail", b"GIF", 400, headers={"Content-Type": "image/gif"})


def test_subtitles_add_and_replace(app):
    app.put("/api/videos/short000004/subtitles?language=hi", SRT)
    mine = [c for c in app.world.captions.values() if c["video"] == "short000004"]
    assert len(mine) == 1 and "नमस्ते" in mine[0]["srt"]
    app.put("/api/videos/short000004/subtitles?language=hi", SRT.replace(b"World", b"Again"))
    mine = [c for c in app.world.captions.values() if c["video"] == "short000004"]
    assert len(mine) == 1 and "Again" in mine[0]["srt"]
    app.put("/api/videos/short000003/subtitles?language=hi", SRT)  # beside YouTube's automatic ones
    assert len([c for c in app.world.captions.values() if c["video"] == "short000003"]) == 2
    v = app.get("/api/videos/short000003")
    assert [s["automatic"] for s in v["subtitles"]] == [0, 1]
    app.put("/api/videos/short000004/subtitles?language=en", "\ufeffhello".encode(), 400)
    app.put("/api/videos/short000004/subtitles?language=en", b"\xff\x00bad", 400)
    app.put("/api/videos/short000004/subtitles?language=", SRT, 400)
    app.put("/api/videos/short000004/subtitles?language=hi-Latn", SRT.decode().encode("utf-16"))
    assert app.get("/api/languages")["last"] == "hi-Latn"


# ---- comments

def test_reply_and_hide(app):
    assert app.post("/api/comments/Ugw1/reply", {"text": "  "}, 400)["code"] == "reply"
    app.post("/api/comments/Ugw1/reply", {"text": "Kal aayega!"})
    assert app.world.threads[0]["all"][-1]["snippet"]["textDisplay"] == "Kal aayega!"
    rows = {c["id"]: c for c in app.get("/api/comments")["rows"]}
    assert rows["Ugw1"]["reply"] == "Kal aayega!"
    app.post("/api/comments/Ugw4/hide")
    assert app.world.threads[3]["status"] == "rejected"
    sync.sync()
    assert {c["id"]: c for c in app.get("/api/comments")["rows"]}["Ugw4"]["hidden"]
    app.post("/api/comments/Ugw4/show")
    assert app.world.threads[3]["status"] == "published"
    app.post("/api/comments/nothing/reply", {"text": "x"}, 404)


def test_a_lost_answer_never_replies_twice(app):
    app.world.faults = [{"on": "POST /data/comments", "do": "drop", "after": True}]
    got = app.post("/api/comments/Ugw1/reply", {"text": "Once"}, 502)
    assert "may or may not" in got["error"] and len(app.world.threads[0]["all"]) == 1


# ---- uploading

def test_upload_private_with_everything(app):
    d = details(app, description="Words", tags=["a", "b c"], ai=True,
                thumbnail=app.put("/api/files/thumbnail?name=t.png", b"\x89PNG!")["file"],
                subtitles=[{"file": app.put("/api/files/subtitle?name=hi.srt", SRT)["file"], "language": "hi"},
                           {"file": app.put("/api/files/subtitle?name=en.srt", SRT)["file"], "language": "en"}])
    check = app.post("/api/uploads/check", d)
    assert check["channel"] == "Asli Test" and check["before"] is None and not app.world.sessions
    j = finish(app, app.post("/api/uploads", d)["job"])
    v = app.world.videos[j["video"]]
    assert hashlib.sha256(v["file"]).digest() == hashlib.sha256(VIDEO).digest()
    assert v["status"]["privacyStatus"] == "private" and v["status"]["containsSyntheticMedia"] and "publishAt" not in v["status"]
    assert v["status"]["selfDeclaredMadeForKids"] is False
    assert v["snippet"]["tags"] == ["a", "b c"] and v["thumbnail"] == b"\x89PNG!" and j["note"] is None
    assert {c["language"] for c in app.world.captions.values() if c["video"] == j["video"]} == {"hi", "en"}
    assert list(actions.uploads_folder().iterdir()) == []  # Desk's own copies are gone
    assert j["video"] in {r["id"] for r in app.get("/api/videos")["rows"]}
    sync.sync()  # YouTube's list does not have it yet, and it must not vanish
    assert j["video"] in {r["id"] for r in app.get("/api/videos")["rows"]}


def test_upload_scheduled_and_public(app):
    at = later(days=1)
    j = finish(app, app.post("/api/uploads", details(app, when="time", at=at))["job"])
    s = app.world.videos[j["video"]]["status"]
    assert s["privacyStatus"] == "private" and s["publishAt"] == at.replace(".000", "")
    assert j["video"] in {v["id"] for v in app.get("/api/schedule")["videos"]}
    j = finish(app, app.post("/api/uploads", details(app, VIDEO + b"2", when="now", channel=B))["job"])
    v = app.world.videos[j["video"]]
    assert v["status"]["privacyStatus"] == "public" and v["channel"] == B


def test_same_file_twice_is_stopped(app):
    finish(app, app.post("/api/uploads", details(app))["job"])
    again = details(app)
    assert app.post("/api/uploads/check", again)["before"]["video"]
    assert app.post("/api/uploads", again, 409)["code"] == "duplicate"
    finish(app, app.post("/api/uploads", {**again, "again": True})["job"])
    finish(app, app.post("/api/uploads", details(app, channel=B))["job"])  # another channel is fine


@pytest.mark.parametrize("fault", [
    {"on": "PUT /session", "do": "drop", "skip": 1}, {"on": "PUT /session", "do": 503, "skip": 2, "times": 2},
    {"on": "PUT /session", "do": "drop", "skip": 3, "after": True}, {"on": "POST /upload/videos", "do": "drop"}])
def test_broken_connections_make_one_whole_video(app, fault):
    app.world.faults = [dict(fault)]
    n = len(app.world.videos)
    d, jid = details(app), None
    jid = app.post("/api/uploads", d)["job"]
    for _ in range(300):
        j = db.one("SELECT state, note FROM jobs WHERE id=?", jid)
        if j["state"] in ("done", "failed"):
            break
        time.sleep(.02)
    made = [v for v in app.world.videos.values() if v.get("file")]
    assert j["state"] == "done" and len(made) == 1 and made[0]["file"] == VIDEO and len(app.world.videos) == n + 1


def test_upload_carries_on_after_a_crash(app, tmp_path):
    film = tmp_path / "film.mp4"
    film.write_bytes(VIDEO)
    jid = actions.start({"channel": A, "title": "Crash", "video": str(film), "when": "private", "kids": False})
    app.world.faults = [{"on": "PUT /session", "do": "drop", "skip": 2, "times": 50}]
    assert actions.work(jid)["state"] == "sending"
    sent = actions.job(jid)["sent"]
    assert 0 < sent < len(VIDEO)
    app.world.faults = []
    n = len(app.world.calls)
    j = actions.work(jid)
    assert j["state"] == "done" and app.world.videos[j["video"]]["file"] == VIDEO
    assert "POST /upload/videos" not in app.world.calls[n:]  # the same upload, not a new one
    assert film.exists()  # a file outside Desk's folder is never deleted


def test_changed_file_is_not_sent(app, tmp_path):
    film = tmp_path / "film.mp4"
    film.write_bytes(VIDEO)
    jid = actions.start({"channel": A, "title": "Changed", "video": str(film), "when": "private", "kids": False})
    film.write_bytes(VIDEO[::-1])
    j = actions.work(jid)
    assert j["state"] == "failed" and "changed" in j["note"] and not app.world.sessions


def test_only_one_program_works_on_an_upload(app, tmp_path):
    film = tmp_path / "film.mp4"
    film.write_bytes(VIDEO)
    jid = actions.start({"channel": A, "title": "One", "video": str(film), "when": "private", "kids": False})
    db.run("UPDATE jobs SET owner='other', beat=? WHERE id=?", db.now(), jid)
    assert actions.work(jid)["state"] == "waiting" and not app.world.sessions


def test_extra_problems_do_not_lose_the_video(app):
    app.world.faults = [{"on": "thumbnails/set", "do": 400, "reason": "invalidImage"}]
    d = details(app, thumbnail=app.put("/api/files/thumbnail?name=t.jpg", b"jpg")["file"])
    j = finish(app, app.post("/api/uploads", d)["job"])
    assert j["video"] and j["note"].startswith("Thumbnail")


def test_stop_an_upload(app, tmp_path):
    film = tmp_path / "film.mp4"
    film.write_bytes(VIDEO)
    jid = actions.start({"channel": A, "title": "Stop", "video": str(film), "when": "private", "kids": False})
    app.post(f"/api/jobs/{jid}/stop")
    assert actions.work(jid)["state"] == "cancelled" and not app.world.sessions
    app.post(f"/api/jobs/{jid}/stop", status=409)
    app.post("/api/jobs/999/stop", status=409)


def test_bad_uploads_are_stopped_here(app):
    good = details(app)
    bad = [({"channel": "UCx"}, 404), ({"title": ""}, 400), ({"title": "x" * 101}, 400), ({"video": None}, 400),
           ({"video": "../../desk.db"}, 400), ({"video": "a" * 24}, 400), ({"when": "someday"}, 400), ({"kids": None}, 400),
           ({"when": "time", "at": None}, 400), ({"when": "time", "at": later(minutes=-1)}, 400), ({"tags": "x"}, 200),
           ({"subtitles": ["x"]}, 400), ({"subtitles": [{"file": "/etc/passwd", "language": "hi"}]}, 400), ({"title": ["x"]}, 400)]
    for change, status in bad:
        app.post("/api/uploads/check", {**good, **change}, status)
    app.put("/api/files/video?name=x.mp4", b"", 400)
    txt = app.put("/api/files/video?name=x.txt", b"hello")["file"]
    app.post("/api/uploads/check", {**good, "video": txt}, 400)
    r = app.web.post(app.base + "/api/uploads", data="not json")
    assert r.status_code == 400 and not app.world.sessions


def test_read_only_signin_changes_nothing(app):
    saved = vault.load(A)
    from desk import google
    vault.save(A, {**saved, "scopes": sorted(google.READ)})
    n = len(app.world.calls)
    assert app.post("/api/videos/short000004", {"title": "x"}, 403)["code"] == "readonly"
    app.post("/api/videos/waiting0001/time", {"at": None}, 403)
    app.post("/api/comments/Ugw1/hide", status=403)
    app.post("/api/uploads/check", details(app), 403)
    assert app.world.calls[n:] == []
    assert app.get("/api/state")["channels"][0]["write"] is False


# ---- the database question, the commands, stopping

def test_query_cannot_change_anything(app, tmp_path):
    assert db.look("SELECT count(*) AS n FROM videos") == [{"n": 13}]
    for sql in ("DELETE FROM videos", f"ATTACH '{tmp_path}/x.db' AS x", "PRAGMA journal_mode=DELETE"):
        try:
            db.look(sql)
        except sqlite3.Error:
            pass
    assert db.look("SELECT count(*) AS n FROM videos") == [{"n": 13}] and not (tmp_path / "x.db").exists()


def desk(*args, ok=True):
    r = subprocess.run([sys.executable, "-m", "desk", *args], capture_output=True, text=True, encoding="utf-8", env={
        **os.environ, "PYTHONPATH": str(Path(__file__).parent)})
    assert (r.returncode == 0) == ok, r.stdout + r.stderr
    return r.stdout + r.stderr


def test_reading_commands(app):
    for name in ("channels", "overview", "videos", "schedule", "comments", "uploads"):
        json.loads(desk(name, "--json"))
        assert desk(name)
    assert "Asli Test" in desk("overview")
    assert len(json.loads(desk("videos", "--channel", "@aslitest", "--format", "long", "--json"))) == 1
    assert "Biggest drop" in desk("video", "https://youtube.com/shorts/short000002")
    assert json.loads(desk("query", "SELECT 1 AS x", "--json")) == [{"x": 1}]
    assert "database said" in desk("query", "DELETE FROM videos", ok=False)
    assert "up to date" in desk("sync")
    assert "No channel called" in desk("videos", "--channel", "@nobody", ok=False)


def test_changing_commands_stop_without_yes(app, tmp_path):
    film, srt, pic = tmp_path / "film.mp4", tmp_path / "w.srt", tmp_path / "t.png"
    film.write_bytes(VIDEO), srt.write_bytes(SRT), pic.write_bytes(b"\x89PNG")
    commands = [["edit", "short000004", "--title", "From the command"], ["time", "waiting0001", "never"],
                ["thumbnail", "short000004", str(pic)], ["subtitles", "short000004", str(srt), "hi"],
                ["reply", "Ugw1", "Hello"], ["hide", "Ugw4"], ["show", "Ugw4"],
                ["upload", str(film), "--channel", "@aslitest", "--title", "CLI film", "--kids", "no", "--subtitles", f"{srt}:hi"]]
    is_change = lambda c: c.startswith(("PUT", "POST")) and "/token" not in c
    for c in commands:
        n = len(app.world.calls)
        assert "Nothing was sent" in desk(*c)
        assert not [x for x in app.world.calls[n:] if is_change(x)]
        out = desk(*c, "--yes")
        assert "Nothing was sent" not in out and [x for x in app.world.calls[n:] if is_change(x)], out
    assert app.world.videos["short000004"]["snippet"]["title"] == "From the command"
    assert "ALREADY UPLOADED" in desk(*commands[-1])
    assert "already uploaded" in desk(*commands[-1], "--yes", ok=False)
    assert "No unfinished" in desk("resume")


def test_stops_when_idle_but_not_while_working(world, monkeypatch):
    monkeypatch.setattr(server, "IDLE", .2)
    monkeypatch.setattr(sync, "sync", lambda *a, **k: {})
    import threading
    db.save_setting("syncing", db.now())
    t = threading.Thread(target=server.serve, args=(0,), daemon=True)
    t.start()
    time.sleep(.8)
    assert t.is_alive() and (db.home() / "server.json").exists()
    db.save_setting("syncing", None)
    t.join(5)
    assert not t.is_alive() and not (db.home() / "server.json").exists()


def test_demo(world, tmp_path):
    """The real command, in its own program, with a stand-in browser that only prints the address it is given."""
    env = {**os.environ, "BROWSER": "echo %s", "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path), "DESK_IDLE": "60"}
    p = subprocess.Popen([sys.executable, "-m", "desk", "demo", "--tab"], stdout=subprocess.PIPE, text=True, env=env)
    try:
        address = next(line.strip() for line in p.stdout if line.startswith("http"))
        base, web = address.split("/open")[0], requests.Session()
        web.headers["X-Desk"] = "1"
        assert web.get(address).status_code == 200 and list(tmp_path.glob("desk-demo-*/desk.db"))
        state = web.get(base + "/api/state").json()
        assert state["demo"] and state["key"] and [c["title"] for c in state["channels"]] == ["Tiny Kitchen", "Slow Trains"]
        assert web.get(base + "/api/overview").json()["gaining"]["items"]
        for path in ("schedule", "comments", "jobs", "languages"):
            assert web.get(f"{base}/api/{path}").ok
        rows = web.get(base + "/api/videos").json()["rows"]
        for v in rows:
            assert web.get(f"{base}/api/videos/{v['id']}").ok and web.post(f"{base}/api/videos/{v['id']}/words").ok
        assert web.get(base + "/api/videos/demo0000002").json()["watching"]["said"]
        for path in ("sync", "key", "signin", "uploads", "videos/demo0000002", "comments/demo0/reply", "comments/demo0/hide",
                     f"channels/{state['channels'][0]['id']}/remove"):
            r = web.post(f"{base}/api/{path}", json={"title": "x", "text": "x"})
            assert r.status_code == 403 and r.json()["code"] == "demo", path
        assert web.put(base + "/api/files/video?name=a.mp4", data=VIDEO).json()["code"] == "demo"
        assert not world.calls and not db.rows("SELECT id FROM channels")  # neither YouTube nor the real Desk was touched
        if os.name == "nt":  # Windows has no Ctrl+C that can be sent to one program
            assert web.post(base + "/api/quit").ok
        else:
            p.send_signal(signal.SIGINT)
        assert p.wait(10) == 0 and not list(tmp_path.glob("desk-demo-*"))
    finally:
        p.kill()
        p.stdout.close()


def test_quit(app):
    app.post("/api/quit")
    for _ in range(100):
        try:
            requests.get(app.base + "/", timeout=.2)
        except requests.RequestException:
            break
        time.sleep(.02)
        app.server.server_close()


def test_first_start_from_several_places(world):
    """Two programs and many threads create the database at the same moment."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(12) as pool:
        programs = [pool.submit(desk, "channels", "--json") for _ in range(3)]
        for f in [pool.submit(db.save_setting, f"n{i}", i) for i in range(40)] + programs:
            f.result()
    assert db.one("SELECT count(*) AS n FROM settings WHERE name LIKE 'n%'")["n"] == 40


def test_skill(world, tmp_path):
    """The skill is installed, updated without losing changes, and every command it names exists."""
    import re
    from desk import cli
    desk("skill", "--folder", str(tmp_path))
    file = tmp_path / "desk" / "SKILL.md"
    text = file.read_text(encoding="utf-8")
    assert text.startswith("---\nname: desk\n")
    commands = next(a.choices for a in cli.parser()._actions if a.dest == "cmd")
    named = re.findall(r"`(?:desk )?([a-z]+)(?: [^`]*)?`", text)
    assert {"overview", "upload", "reply", "query"} <= set(named)
    assert all(n in commands for n in re.findall(r"`desk ([a-z]+)", text))
    file.write_text("my own words", encoding="utf-8")
    desk("skill", "--folder", str(tmp_path))
    assert file.read_text(encoding="utf-8") == text
    old = file.parent / "SKILL.old.md"
    assert old.read_text(encoding="utf-8") == "my own words"
    cli.drop_skill(tmp_path)
    assert not file.exists() and old.exists()
    file.write_text("changed", encoding="utf-8")
    cli.drop_skill(tmp_path)
    assert file.exists()


@pytest.mark.parametrize("claude", [True, False])
def test_install_adds_the_skill(tmp_path, monkeypatch, capsys, claude):
    from desk import cli, launcher
    monkeypatch.setattr(cli, "SKILLS", str(tmp_path / ".claude/skills"))
    monkeypatch.setattr(launcher, "install", lambda daily: ["The icon"])
    monkeypatch.setattr(launcher, "uninstall", lambda: None)
    if claude:
        (tmp_path / ".claude").mkdir()
    cli.do_install(cli.parser().parse_args(["install"]))
    assert "The icon" in capsys.readouterr().out
    assert (tmp_path / ".claude/skills/desk/SKILL.md").exists() == claude
    cli.do_uninstall(None)
    assert not (tmp_path / ".claude/skills/desk").exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="the Mac icon")
def test_mac_icon(world, tmp_path):
    from desk import launcher
    import plistlib
    for _ in range(2):
        launcher.install(tmp_path / "apps", tmp_path / "agents", start=False)
    assert plistlib.loads((tmp_path / "apps/Desk.app/Contents/Info.plist").read_bytes())
    job = plistlib.loads((tmp_path / "agents/app.desk.sync.plist").read_bytes())
    assert job["StartCalendarInterval"] == {"Hour": 9, "Minute": 7} and "sync" in job["ProgramArguments"]
    launcher.install(tmp_path / "apps", tmp_path / "agents", start=False, daily=False)
    assert (tmp_path / "apps/Desk.app").exists() and not (tmp_path / "agents/app.desk.sync.plist").exists()


def test_desk_opens_in_a_tab_or_a_window(app, monkeypatch):
    from desk import cli, launcher
    opened = []
    monkeypatch.setattr(launcher, "find", lambda: app.base)
    monkeypatch.setattr(launcher, "app_browser", lambda: ["chrome"])
    monkeypatch.setattr(launcher.webbrowser, "open", lambda address: opened.append("tab"))
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda command, **_: opened.append("window"))

    def open_with(*args):
        cli.do_open(cli.parser().parse_args(["open", *args]))
        return opened.pop()

    assert app.get("/api/state")["open_in"] == "tab"
    assert [open_with(), open_with("--tab"), open_with("--window")] == ["tab", "tab", "window"]
    app.post("/api/open-in", {"where": "window"})
    assert app.get("/api/state")["open_in"] == "window"
    assert [open_with(), open_with("--tab"), open_with("--window")] == ["window", "tab", "window"]
    assert app.web.post(app.base + "/api/open-in", json={"where": "moon"}).status_code == 400
    app.post("/api/open-in", {"where": "tab"})
    assert open_with() == "tab"
    monkeypatch.setattr(launcher, "app_browser", lambda: None)
    assert open_with("--window") == "tab"


def test_srt_reading():
    assert actions.cues(SRT.decode())[1] == (4.0, "World")
    with pytest.raises(DeskError):
        actions.read_srt(b"")


def test_every_route_is_tested():
    text = "".join(p.read_text(encoding="utf-8") for p in Path(__file__).parent.glob("test_*.py"))
    import re
    for method, pattern, f in server.ROUTES:
        part = re.split(r"[(\\]", pattern.pattern)[0]
        assert part in text, pattern.pattern
