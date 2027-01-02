"""Instagram, used through the real server against the stand-in one."""
import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest
from conftest import A, KEY
from fake_instagram import ME, TOKEN
from test_app import VIDEO, finish, later

from desk import actions, db, instagram, server, stats, sync, vault

HIT, FAN = "18000000000000001", "1790000000000001"


def reel(app, **more):
    app.meta.full = len(VIDEO)
    file = app.put("/api/files/video?name=film.mp4", VIDEO)["file"]
    return {"channel": ME, "description": "New reel\n#fun", "video": file, "when": "now", **more}


def ready(jid):
    return db.one("SELECT * FROM jobs WHERE id=?", jid)


# ---- connecting

def test_connect_without_google(insta):
    s = insta.get("/api/state")
    assert s["key"] is False and [(c["title"], c["site"], c["subs"], c["write"]) for c in s["channels"]] == [
        ("Asli Insta on Instagram", "instagram", 321, True)]
    raw = b"".join(p.read_bytes() for p in db.home().glob("desk.db*"))
    assert TOKEN.encode() not in raw and vault.load(ME)["token"] == TOKEN
    assert insta.web.get(insta.base + "/setup/instagram").ok and insta.web.get(insta.base + "/videos/" + HIT).ok


@pytest.mark.parametrize("text, words", [("", "Paste"), ("hello", "does not look"), ("IGAA" + "x" * 30, "Unified login"),
                                         ("EAA" + "x" * 30, "did not accept"), (5, "does not look")])
def test_bad_tokens(insta, text, words):
    assert words in insta.post("/api/instagram", {"token": text}, 400)["error"]


def test_remove(insta):
    insta.post(f"/api/channels/{ME}/remove")
    assert vault.load(ME) is None and not db.rows("SELECT * FROM videos") and not db.rows("SELECT * FROM post_numbers")


def test_removing_an_account_during_a_sync(insta, monkeypatch):
    real = instagram.pages

    def removed(*a):
        actions.remove_channel(ME)
        return real(*a)
    monkeypatch.setattr(instagram, "pages", removed)
    sync.sync()
    assert not db.rows("SELECT * FROM channels") and not db.rows("SELECT * FROM videos") and sync.sync_channel(ME) == []


def test_an_older_database_gets_the_new_columns(world):
    con = sqlite3.connect(db.home() / "desk.db")
    old = db.SCHEMA.replace(", site TEXT DEFAULT 'youtube'", "").replace(", link TEXT", "")
    con.executescript(old + "INSERT INTO channels(id, title) VALUES('UCold', 'Old');")
    con.close()
    assert db.one("SELECT site FROM channels")["site"] == "youtube" and db.rows("SELECT link FROM videos") == []


# ---- reading

def test_numbers(insta):
    d = insta.get("/api/videos")
    rows = {r["id"]: r for r in d["rows"]}
    assert len(rows) == 7
    r = rows[HIT]
    assert (r["format"], r["views"], r["reach"], r["stayed"], r["average"], r["saved"], r["shares"]) == ("R", 24000, 12000, 64.5, 8.5, 7, 9)
    assert r["usual"] > 5 and round(r["likes"], 1) == 5
    assert rows["18000000000000000"]["title"] == "Fresh reel"
    assert rows["18000000000000005"]["title"] == "Post without a caption" and rows["18000000000000005"]["format"] == "P"
    assert rows["18000000000000006"]["views"] is None  # from before the account was professional
    v = insta.get("/api/videos/" + HIT)
    assert v["link"].startswith("https://www.instagram.com/") and v["watching"] is None and v["usuals"]["reach"] > 0
    o = insta.get("/api/overview")
    assert o["channels"][0]["views"] == 5000 and o["channels"][0]["stayed"] is None and o["earning"] == [] and o["headline"] is None
    assert len(o["days"]) == 8 and o["days"][-1]["views"] == 5000
    assert insta.get("/api/schedule")["videos"]
    assert actions.video_of("https://www.instagram.com/reel/Ab_001/?igsh=x")["id"] == HIT


def test_gaining_and_deleted_posts(insta):
    db.run("UPDATE snapshots SET at=?, views=views/2", sync.ago(2.1))
    del insta.meta.posts["18000000000000004"]
    assert sync.sync(quick=True) == {"Asli Insta on Instagram": []}
    got = insta.get("/api/overview")["gaining"]["items"]
    assert got[0]["id"] == HIT and got[0]["gain"] == 24000  # it came out after the count that Desk compares with
    assert {g["id"]: g["gain"] for g in got}["18000000000000002"] == 500
    assert "18000000000000004" not in {r["id"] for r in insta.get("/api/videos")["rows"]}


def test_a_metric_that_is_gone_does_not_spoil_the_rest(insta, monkeypatch):
    monkeypatch.setattr(instagram, "REEL", instagram.REEL + ",gone")
    insta.meta.posts[HIT]["views"] = 25000
    sync.sync()
    r = insta.get("/api/videos/" + HIT)
    assert r["views"] == 25000 and r["stats"]["saved"] == 7 and r["stats"]["stayed"] is None


def test_both_sites_together(insta):
    insta.post("/api/key", KEY)
    insta.signin(A)
    assert sync.sync() == {"Asli Insta on Instagram": [], "Asli Test": []}
    o = insta.get("/api/overview")
    assert {c["site"] for c in o["channels"]} == {"youtube", "instagram"} and len(o["earning"]) == 1 and o["headline"]["channel"] == "Asli Test"
    assert insta.get("/api/languages")["rows"]
    # the sidebar: one platform or one channel at a time
    yt, ig = (next(c for c in o["channels"] if c["site"] == s) for s in ("youtube", "instagram"))
    for pick, chan in (("youtube", yt), (yt["id"], yt), ("instagram", ig), (ig["id"], ig)):
        p = insta.get("/api/overview?channel=" + pick)
        assert [c["id"] for c in p["channels"]] == [chan["id"]] and p["videos"] and p["latest"]
        assert {v["channel_id"] for v in p["latest"] + p["gaining"]["items"] + p["coming"]} == {chan["id"]}
        assert all(d["instagram"] == (d["views"] if chan is ig else 0) for d in p["days"]) and sum(d["views"] for d in p["days"])
        assert len(p["earning"]) == (chan is yt)
    assert o["videos"] == sum(insta.get("/api/overview?channel=" + s)["videos"] for s in ("youtube", "instagram"))
    assert {c["id"]: c["views28"] for c in insta.get("/api/state")["channels"]} == {c["id"]: c["views"] for c in o["channels"]}
    assert insta.get("/api/overview?channel=gone")["channels"] == []
    insta.post("/api/uploads", reel(insta, when="time", at=later(days=1)))
    assert not any(v.get("job") for v in insta.get("/api/overview?channel=" + yt["id"])["coming"])
    assert insta.get("/api/overview?channel=instagram")["coming"][0]["job"]


def test_ended_token(insta):
    insta.meta.token = "EAAanothertokenanothertoken"
    assert "token has ended" in sync.sync()["Asli Insta on Instagram"][0]
    assert insta.post("/api/uploads", reel(insta, when="time", at=later(days=1)), 401)["code"] == "signin"
    assert insta.get("/api/state")["channels"][0]["status"] == "signin"
    insta.post("/api/instagram", {"token": insta.meta.token})
    assert insta.get("/api/state")["channels"][0]["status"] == "ok"


@pytest.mark.parametrize("code, words", [(4, "slow down"), (10, "does not allow")])
def test_limits_and_permissions(insta, code, words):
    insta.meta.faults = [{"on": "insights", "code": code}]
    assert words in sync.sync()["Asli Insta on Instagram"][0]


# ---- comments

def test_comments(insta):
    rows = {c["id"]: c for c in insta.get("/api/comments")["rows"]}
    assert len(rows) == 2 and rows[FAN]["author"] == "@fan_one" and rows[FAN]["video"]["id"] == HIT  # not the account's own
    assert rows[FAN]["reply"] is None and rows["1790000000000002"]["reply"] == "Thanks!"
    insta.post(f"/api/comments/{FAN}/reply", {"text": "Soon"})
    assert insta.meta.comments[FAN]["replies"][0]["text"] == "Soon"
    insta.post(f"/api/comments/{FAN}/hide")
    assert insta.meta.comments[FAN]["hidden"]
    sync.sync()
    c = next(c for c in insta.get("/api/comments")["rows"] if c["id"] == FAN)
    assert c["hidden"] and c["reply"] == "Soon"
    insta.post(f"/api/comments/{FAN}/show")
    assert not insta.meta.comments[FAN]["hidden"]


def test_youtube_only_changes_are_refused(insta):
    assert insta.post("/api/videos/" + HIT, {"title": "x"}, 400)["code"] == "instagram"


# ---- posting

def test_post_now(insta):
    d = reel(insta, ai=True)
    p = insta.post("/api/uploads/check", d)
    assert p["site"] == "instagram" and p["caption"] == "New reel\n#fun" and not insta.meta.containers
    j = finish(insta, insta.post("/api/uploads", d)["job"])
    made = next(iter(insta.meta.containers.values()))
    assert made["file"] == VIDEO and made["caption"] == "New reel\n#fun" and made["is_ai_generated"] == "true"
    assert insta.meta.published == 1 and j["title"] == "New reel" and insta.get("/api/videos/" + j["video"])["title"] == "New reel"
    assert list(actions.uploads_folder().iterdir()) == []
    assert insta.post("/api/uploads", reel(insta), 409)["code"] == "duplicate"


def test_a_broken_upload_carries_on(insta):
    insta.meta.break_at = 1500
    finish(insta, insta.post("/api/uploads", reel(insta))["job"])
    assert [c["file"] for c in insta.meta.containers.values()] == [VIDEO] and insta.meta.published == 1


def test_a_lost_answer_never_posts_twice(insta):
    insta.meta.faults = [{"on": "media_publish", "code": 1, "after": True}]
    j = finish(insta, insta.post("/api/uploads", reel(insta))["job"])
    assert insta.meta.published == 1 and sum("media_publish" in c for c in insta.meta.calls) == 1 and j["note"] is None


def test_a_crash_while_publishing_never_posts_twice(insta):
    jid = actions.start({**reel(insta), "video": actions.uploads_folder() / reel(insta)["video"]})
    actions.work(jid)
    d = json.loads(ready(jid)["details"])
    assert d["publishing"]
    db.run("UPDATE jobs SET state='sending' WHERE id=?", jid)
    for c in insta.meta.containers.values():
        c["state"] = "FINISHED"  # Instagram does not say that it was posted
    assert actions.work(jid)["state"] == "failed" and "Look at your profile" in ready(jid)["note"]
    assert insta.meta.published == 1


def test_a_problem_after_a_lost_answer_says_to_look_first(insta):
    insta.meta.faults = [{"on": "media_publish", "code": 1, "after": True}]
    real = instagram.reel_state

    def limited(*a):
        if insta.meta.published:
            raise instagram.DeskError("Slow down. Try again in an hour.", "limit", 429)
        return real(*a)
    instagram.reel_state = limited
    try:
        jid = actions.start({**reel(insta), "video": actions.uploads_folder() / reel(insta)["video"]})
        assert actions.work(jid)["state"] == "failed" and "Look at your profile" in ready(jid)["note"]
    finally:
        instagram.reel_state = real


def test_a_planned_reel_is_not_posted_hours_late(insta):
    jid = actions.start({**reel(insta), "video": actions.uploads_folder() / reel(insta)["video"]})
    d = {**json.loads(ready(jid)["details"]), "when": "time", "at": "2026-01-01T10:00:00Z"}
    db.run("UPDATE jobs SET details=? WHERE id=?", json.dumps(d), jid)
    assert actions.work(jid)["state"] == "failed" and "nothing was posted" in ready(jid)["note"] and not insta.meta.published


def test_an_upload_that_is_not_counted_is_not_sent_forever(insta, monkeypatch):
    sent = []
    monkeypatch.setattr(instagram, "reel_state", lambda *a: ("IN_PROGRESS", 0, ""))
    monkeypatch.setattr(instagram, "send_reel", lambda *a: sent.append(1))
    jid = actions.start({**reel(insta), "video": actions.uploads_folder() / reel(insta)["video"]})
    assert actions.work(jid)["state"] == "sending" and "carry on" in ready(jid)["note"] and len(sent) < 8


def test_a_short_list_deletes_nothing(insta, monkeypatch):
    before = len(db.rows("SELECT id FROM videos"))
    monkeypatch.setattr(instagram, "pages", lambda *a: [])
    sync.sync(quick=True)
    assert before and len(db.rows("SELECT id FROM videos")) == before


def test_expired_upload_starts_again(insta):
    jid = actions.start({**reel(insta), "video": actions.uploads_folder() / reel(insta)["video"]})
    place = instagram.new_reel(ME, "x", False)
    insta.meta.containers[place["id"]]["state"] = "EXPIRED"
    db.run("UPDATE jobs SET session=? WHERE id=?", json.dumps(place), jid)
    assert actions.work(jid)["state"] == "done" and len(insta.meta.containers) == 2


def test_planned_reel(insta):
    j = insta.post("/api/uploads", reel(insta, when="time", at=later(days=1)))["job"]
    actions.release()
    assert ready(j)["state"] == "planned" and not insta.meta.containers
    card = insta.get("/api/overview")["coming"][0]
    assert card["job"] == j and card in insta.get("/api/schedule")["videos"]
    at = later(days=2)
    insta.post(f"/api/jobs/{j}/time", {"at": at})
    assert json.loads(ready(j)["details"])["at"] == at.replace(".000", "")
    insta.post(f"/api/jobs/{j}/time", {"at": "soon"}, 400)
    assert insta.post(f"/api/channels/{ME}/remove", status=409)["code"] == "job"
    for late, state in ((2, "failed"), (.1, "waiting")):
        d = {**json.loads(ready(j)["details"]), "at": (datetime.now(timezone.utc) - timedelta(hours=late)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        db.run("UPDATE jobs SET state='planned', details=? WHERE id=?", json.dumps(d), j)
        actions.release()
        assert ready(j)["state"] == state
    insta.post(f"/api/jobs/{j}/time", {"at": at}, 409)


def test_a_planned_reel_can_be_stopped(insta):
    j = insta.post("/api/uploads", reel(insta, when="time", at=later(days=1)))["job"]
    insta.post(f"/api/jobs/{j}/stop")
    actions.release()
    assert ready(j)["state"] == "cancelled" and list(actions.uploads_folder().iterdir()) == []


def test_desk_stays_open_for_a_planned_reel(insta, monkeypatch):
    monkeypatch.setattr(server, "IDLE", .05)
    j = insta.post("/api/uploads", reel(insta, when="time", at=later(days=1)))["job"]
    insta.server.begin(insta.server.look_after)
    time.sleep(.4)
    assert insta.get("/api/ping")["desk"]
    d = {**json.loads(ready(j)["details"]), "at": db.now()}
    db.run("UPDATE jobs SET details=? WHERE id=?", json.dumps(d), j)
    for _ in range(200):
        if ready(j)["state"] == "done":
            break
        time.sleep(.02)
    assert ready(j)["state"] == "done" and insta.meta.published == 1


@pytest.mark.parametrize("change, code", [({"when": "private"}, "when"), ({"description": "x" * 2201}, "description"),
                                          ({"description": "#a " * 31}, "description"), ({"tags": ["a"]}, "instagram")])
def test_bad_reels_are_stopped_here(insta, change, code):
    assert insta.post("/api/uploads/check", reel(insta, **change), 400)["code"] == code
    assert not insta.meta.containers


def test_daily_posting_limit(insta):
    insta.meta.faults = [{"on": "media_publish", "code": 9, "sub": 2207042}]
    jid = actions.start({**reel(insta), "video": actions.uploads_folder() / reel(insta)["video"]})
    assert actions.work(jid)["state"] == "failed" and "posting limit" in ready(jid)["note"]


def test_upload_address_is_checked():
    for url in ("https://evil.example/x", None, instagram.HOSTS["upload"].rstrip("/") + ".evil.example/"):
        with pytest.raises(Exception, match="unexpected address"):
            instagram.trusted(url)


def test_job_card_says_where(insta):
    j = insta.post("/api/uploads", reel(insta, when="time", at=later(days=1)))["job"]
    assert stats.job_card(ready(j))["site"] == "instagram"
