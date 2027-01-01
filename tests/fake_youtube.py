"""A stand-in for Google and YouTube, on this computer. It follows the documented rules, also the awkward ones."""
import json
import re
import secrets
import sys
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo

NOW = datetime.now(timezone.utc)
PT = ZoneInfo("America/Los_Angeles")
UPTO = datetime.now(PT).date() - timedelta(days=3)
iso = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
SCOPE = "https://www.googleapis.com/auth/"


class World:
    def __init__(self):
        self.channels, self.videos, self.captions, self.threads = {}, {}, {}, []
        self.codes, self.access, self.refresh, self.sessions = {}, {}, {}, {}
        self.next_channel, self.leave_out, self.deny = None, (), False
        self.faults, self.calls, self.jobs, self.revoked = [], [], {}, []
        self.lock = threading.RLock()

    def channel(self, cid, title, handle, subs):
        self.channels[cid] = {"id": cid, "snippet": {"title": title, "customUrl": handle}, "statistics": {
            "subscriberCount": str(subs), "hiddenSubscriberCount": False},
            "contentDetails": {"relatedPlaylists": {"uploads": "UU" + cid[2:]}}}
        self.next_channel = self.next_channel or cid

    def video(self, vid, cid, title, age_hours, views, seconds=60, tall=True, privacy="public", **more):
        self.videos[vid] = {
            "id": vid, "channel": cid, "perday": max(1, views // max(1, int(age_hours / 24))), "retention": more.pop("retention", 0),
            "snippet": {"title": title, "description": "About " + title, "tags": ["one", "two words"], "categoryId": "24",
                        "publishedAt": iso(NOW - timedelta(hours=age_hours)), "defaultAudioLanguage": "hi",
                        "thumbnails": {"medium": {"url": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"}}},
            "contentDetails": {"duration": f"PT{seconds // 60}M{seconds % 60}S"},
            "status": {"privacyStatus": privacy, "embeddable": True, "license": "youtube", "publicStatsViewable": True,
                       "selfDeclaredMadeForKids": False, "uploadStatus": "processed", **more.pop("status", {})},
            "statistics": {"viewCount": str(views), "likeCount": str(views // 50), "commentCount": "2"},
            "topicDetails": {"topicCategories": ["https://en.wikipedia.org/wiki/" + t for t in more.pop("topics", ["Cricket"])]},
            "player": {"embedWidth": "562" if tall else "1000", "embedHeight": "1000" if tall else "562"}, "looks": 0}

    def comment(self, cid, vid, tid, who, text, hours, reply=None, extra=0):
        def one(i, author, words, name):
            return {"id": i, "snippet": {"textDisplay": words, "authorDisplayName": name, "videoId": vid,
                                         "authorChannelId": {"value": author}, "publishedAt": iso(NOW - timedelta(hours=hours))}}
        replies = [one(f"{tid}.x{i}", "UCother", f"me too {i}", "@fan") for i in range(extra)]
        if reply:
            replies.append(one(tid + ".mine", cid, reply, "@owner"))
        self.threads.append({"id": tid, "channel": cid, "status": "published", "all": replies,
                             "top": one(tid, "UC" + who, text, "@" + who), "vid": vid})


def example():
    w = World()
    w.channel("UCaaaaaaaaaaaaaaaaaaaaaa", "Asli Test", "@aslitest", 62)
    w.channel("UCbbbbbbbbbbbbbbbbbbbbbb", "Pothi <b>Test</b>", "@pothitest", 7)
    a, b = "UCaaaaaaaaaaaaaaaaaaaaaa", "UCbbbbbbbbbbbbbbbbbbbbbb"
    for i, (title, age, views, topics) in enumerate([
            ("Fresh one #Shorts", 5, 900, ["Cricket"]), ("Two days old", 50, 1900, ["Cricket"]),
            ("The big hit #Shorts #Cricket", 98, 24000, ["Cricket", "Entertainment"]), ("Good one", 122, 9000, ["Entertainment"]),
            ("Usual 1", 146, 1500, ["Knowledge"]), ("Usual 2", 170, 1400, ["Knowledge"]), ("Usual 3", 194, 1300, ["Knowledge", "Lifestyle_(sociology)"]),
            ("<img src=x onerror=alert(1)> \"quoted\" & 'odd'", 218, 1200, ["Entertainment"])]):
        w.video(f"short{i:06d}", a, title, age, views, 62, topics=topics, retention=i)
    w.video("longvideo01", a, "A long film", 300, 4000, 1080, tall=False)
    w.video("waiting0001", a, "Goes out later", 3, 0, 61, privacy="private",
            status={"publishAt": iso(NOW + timedelta(days=2))})
    w.video("private0001", a, "Just private", 30, 0, 61, privacy="private")
    w.video("longvideo02", b, "Pothi film", 20, 196, 1080, tall=False)
    w.video("waiting0002", b, "राधाकुण्ड कहाँ है?", 3, 0, 900, tall=False, privacy="private",
            status={"publishAt": iso(NOW + timedelta(days=6))})
    srt = "1\n00:00:01,000 --> 00:00:10,000\nशुरुआत\n\n2\n00:00:10,000 --> 00:00:50,000\nबीच की कहानी\n\n3\n00:00:50,000 --> 00:01:02,000\nआपको क्या लगता है?\n"
    w.captions["cap1"] = {"video": "short000002", "language": "hi", "name": "", "kind": "standard", "srt": srt}
    w.captions["cap2"] = {"video": "short000003", "language": "hi", "name": "", "kind": "asr", "srt": srt}
    w.comment(a, "short000002", "Ugw1", "viewer1", "Bhai <script>alert(1)</script> next part?", 2)
    w.comment(a, "short000002", "Ugw2", "viewer2", "Answered already", 30, reply="Thank you!")
    w.comment(a, "short000003", "Ugw3", "viewer3", "Busy thread", 40, reply="Late reply", extra=7)
    w.comment(b, "longvideo02", "Ugw4", "viewer4", "Jai ho", 6)
    w.comment(a, "short000003", "Ugw5", "x", "my own", 4)
    w.threads[-1]["top"]["snippet"]["authorChannelId"]["value"] = a
    return w


class Refuse(Exception):
    def __init__(self, status, reason, message=""):
        self.status, self.reason, self.message = status, reason, message or reason


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    @property
    def w(self):
        return self.server.world

    def send(self, status, body=None, headers=None, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(data)), **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def go(self):
        url = urlsplit(self.path)
        self.q = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        name = self.command + " " + url.path
        with self.w.lock:
            self.w.calls.append(name)
            fault = next((f for f in self.w.faults if re.search(f["on"], name) and f.get("skip", 0) <= 0), None)
            for f in self.w.faults:
                if re.search(f["on"], name):
                    f["skip"] = f.get("skip", 0) - 1
            if fault:
                fault["times"] = fault.get("times", 1) - 1
                if fault["times"] <= 0:
                    self.w.faults.remove(fault)
        try:
            if fault and not fault.get("after"):
                if fault["do"] == "drop":
                    self.close_connection = True
                    return self.connection.shutdown(2)
                raise Refuse(fault["do"], fault.get("reason", "backendError"))
            self.after = fault
            with self.w.lock:
                self.answer(url.path)
        except Refuse as e:
            self.send(e.status, {"error": {"code": e.status, "message": e.message, "errors": [{"reason": e.reason}]}})
        except (BrokenPipeError, ConnectionResetError):
            pass

    do_GET = do_POST = do_PUT = do_DELETE = go

    def who(self, *scopes):
        t = self.w.access.get(self.headers.get("Authorization", "")[7:])
        if not t:
            raise Refuse(401, "authError")
        if scopes and not any(SCOPE + s in t["scopes"] for s in scopes):
            raise Refuse(403, "insufficientPermissions")
        return t["channel"]

    def answer(self, path):
        w = self.w
        if path == "/auth":
            if w.deny:
                back = {"error": "access_denied", "state": self.q["state"]}
            else:
                assert self.q["code_challenge_method"] == "S256" and self.q["access_type"] == "offline"
                code = secrets.token_hex(8)
                w.codes[code] = {"channel": w.next_channel, "challenge": self.q["code_challenge"], "redirect": self.q["redirect_uri"],
                                 "scopes": [s for s in self.q["scope"].split() if s.rsplit("/", 1)[1] not in w.leave_out]}
                back = {"code": code, "state": self.q["state"]}
            return self.send(302, headers={"Location": self.q["redirect_uri"] + "?" + urlencode(back)})
        if path == "/token":
            import base64
            import hashlib
            f = {k: v[0] for k, v in parse_qs(self.raw.decode()).items()}
            if f.get("client_secret") != "test-secret":
                return self.send(401, {"error": "invalid_client", "error_description": "The OAuth client was not found."})
            if f["grant_type"] == "authorization_code":
                c = w.codes.pop(f["code"], None)
                good = c and base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode() == c["challenge"]
                if not good or c["redirect"] != f["redirect_uri"]:
                    return self.send(400, {"error": "invalid_grant"})
                r = secrets.token_hex(8)
                w.refresh[r] = c
            else:
                r = f["refresh_token"]
                c = w.refresh.get(r)
                if not c:
                    return self.send(400, {"error": "invalid_grant"})
            t = secrets.token_hex(8)
            w.access[t] = c
            return self.send(200, {"access_token": t, "refresh_token": r, "expires_in": 3600, "scope": " ".join(c["scopes"])})
        if path == "/revoke":
            r = parse_qs(self.raw.decode())["token"][0]
            w.revoked.append(r)
            w.refresh.pop(r, None)
            return self.send(200, {})
        m = re.fullmatch(r"/session/(\w+)", path)
        if m:
            return self.session(m[1])
        kind, rest = path[1:].split("/", 1)
        getattr(self, kind)(rest)

    def mine(self, vid, me):
        v = self.w.videos.get(vid)
        if not v:
            raise Refuse(404, "videoNotFound")
        if v["channel"] != me:
            raise Refuse(403, "forbidden")
        return v

    # ---- Data API
    def data(self, path):
        w, q, verb = self.w, self.q, self.command
        body = json.loads(self.raw) if self.raw else {}
        if path == "channels":
            me = self.who("youtube.readonly", "youtube.force-ssl")
            if "mine" not in q:  # other people's channels
                want = [c for c in w.channels.values() if c["id"] in q.get("id", "").split(",") or c["snippet"]["customUrl"] == q.get("forHandle", "-").lower()]
                return self.send(200, {"items": want} if want else {})
            return self.send(200, {"items": [w.channels[me]] if me else []})
        if path == "search":
            self.who("youtube.readonly", "youtube.force-ssl")
            assert q["type"] == "video" and q["publishedAfter"]
            hits = [v for v in w.videos.values() if q["q"].lower() in v["snippet"]["title"].lower() and v["status"]["privacyStatus"] == "public"]
            return self.send(200, {"items": [{"id": {"videoId": v["id"]}, "snippet": {"channelId": v["channel"]}} for v in hits]})
        if path == "playlistItems":
            me = self.who("youtube.readonly")
            if q["playlistId"] != "UU" + me[2:]:
                owner = "UC" + q["playlistId"][2:]
                found = [v["id"] for v in w.videos.values() if v["channel"] == owner and v["status"]["privacyStatus"] == "public"]
                if not found:
                    raise Refuse(404, "playlistNotFound")
                return self.send(200, {"items": [{"contentDetails": {"videoId": i}} for i in found[:int(q["maxResults"])]]})
            ids = [v["id"] for v in w.videos.values() if v["channel"] == me and not v.get("unlisted_yet")]
            start = int(q.get("pageToken", 0))
            part = ids[start:start + 5]  # small pages, so paging is really used
            out = {"items": [{"contentDetails": {"videoId": i}} for i in part]}
            if start + 5 < len(ids):
                out["nextPageToken"] = str(start + 5)
            return self.send(200, out)
        if path == "videos" and verb == "GET":
            me = self.who("youtube.readonly", "youtube.force-ssl")
            ids = q["id"].split(",")
            assert len(ids) <= 50
            out = []
            for i in ids:
                v = w.videos.get(i)
                if v:
                    v["looks"] += "processingDetails" in q["part"]
                    if v.get("stale"):  # the real YouTube shows the old details for up to half a minute after a change
                        v["stale"] -= 1
                        v = {**v, **v["old"]}
                    x = {k: v[k] for k in q["part"].split(",") if k in v}
                    x["processingDetails"] = {"processingStatus": "succeeded" if v["looks"] > 1 else "processing"}
                    x["status"] = {k: s for k, s in v["status"].items() if k != "containsSyntheticMedia"}
                    out.append({"id": i, **x})
            return self.send(200, {"items": out})
        if path == "videos" and verb == "PUT":
            me = self.who("youtube.force-ssl")
            v = self.mine(body["id"], me)
            old = {k: v[k] for k in ("snippet", "status")}
            if "snippet" in q["part"]:
                s = body["snippet"]
                if s.get("defaultAudioLanguage") in ("", "und"):
                    raise Refuse(400, "invalidVideoMetadata", "The request metadata is invalid.")
                if not s.get("title") or not s.get("categoryId"):
                    raise Refuse(400, "invalidTitle" if not s.get("title") else "invalidCategoryId")
                keep = {k: v["snippet"][k] for k in ("publishedAt", "thumbnails")}
                # what the caller leaves out is wiped, as on the real YouTube
                v["snippet"] = {**keep, "title": s["title"], "description": s.get("description", ""), "categoryId": s["categoryId"],
                                "defaultAudioLanguage": s.get("defaultAudioLanguage", "en-US"), **({"tags": s["tags"]} if s.get("tags") else {}),
                                **{k: x for k, x in (("defaultLanguage", s.get("defaultLanguage") or v["snippet"].get("defaultLanguage")),) if x}}
            if "status" in q["part"]:
                self.set_status(v, body["status"])
            v.update(old=old, stale=5)
            out = {k: dict(v[k]) for k in q["part"].split(",")}
            if "status" in out and "publishAt" in old["status"]:  # the real answer still has a time that was taken away
                out["status"].setdefault("publishAt", old["status"]["publishAt"])
            return self.send(200, {"id": v["id"], **out})
        if path == "commentThreads":
            me = self.who("youtube.force-ssl")
            assert q["allThreadsRelatedToChannelId"] == me
            out = [{"id": t["id"], "snippet": {"topLevelComment": t["top"], "totalReplyCount": len(t["all"]), "videoId": t["vid"]},
                    "replies": {"comments": t["all"][:5]}} for t in w.threads if t["channel"] == me and t["status"] == "published"]
            return self.send(200, {"items": out})
        if path == "comments" and verb == "GET":
            self.who("youtube.force-ssl")
            return self.send(200, {"items": next(t["all"] for t in w.threads if t["id"] == q["parentId"])})
        if path == "comments" and verb == "POST":
            me = self.who("youtube.force-ssl")
            t = next((t for t in w.threads if t["id"] == body["snippet"]["parentId"]), None)
            if not t:
                raise Refuse(404, "parentCommentNotFound", "The parent comment was not found.")
            t["all"].append({"id": t["id"] + ".r" + str(len(t["all"])), "snippet": {
                "textDisplay": body["snippet"]["textOriginal"], "authorChannelId": {"value": me}, "publishedAt": iso(NOW)}})
            return self.send(200, {"id": "new"}) if not self.after else self.drop()
        if path == "comments/setModerationStatus":
            me = self.who("youtube.force-ssl")
            next(t for t in w.threads if t["id"] == q["id"] and t["channel"] == me)["status"] = q["moderationStatus"]
            return self.send(204)
        if path == "i18nLanguages":
            self.who()
            return self.send(200, {"items": [{"snippet": {"hl": c, "name": n}} for c, n in (("hi", "Hindi"), ("en", "English"), ("es", "Spanish"))]})
        if path == "captions":
            me = self.who("youtube.force-ssl")
            self.mine(q["videoId"], me)
            return self.send(200, {"items": [{"id": i, "snippet": {"language": c["language"], "name": c["name"], "trackKind": c["kind"]}}
                                             for i, c in w.captions.items() if c["video"] == q["videoId"]]})
        m = re.fullmatch(r"captions/(\w+)", path)
        if m:
            self.who("youtube.force-ssl")
            assert q["tfmt"] == "srt"
            return self.send(200, w.captions[m[1]]["srt"].encode(), kind="application/octet-stream")
        raise Refuse(404, "notFound", path)

    def drop(self):
        self.close_connection = True
        self.connection.shutdown(2)

    def set_status(self, v, s):
        if s.get("publishAt"):
            if s.get("privacyStatus") != "private" or v["status"]["privacyStatus"] == "public":
                raise Refuse(400, "invalidPublishAt")
        new = {k: v["status"][k] for k in ("containsSyntheticMedia", "uploadStatus", "selfDeclaredMadeForKids") if k in v["status"]}
        v["status"] = {**new, "embeddable": False, "publicStatsViewable": False, "license": "youtube", **s}

    # ---- uploads
    def upload(self, path):
        w, q = self.w, self.q
        if path == "videos":
            me = self.who("youtube.upload", "youtube.force-ssl")
            assert q["uploadType"] == "resumable"
            sid = secrets.token_hex(6)
            w.sessions[sid] = {"channel": me, "meta": json.loads(self.raw), "size": int(self.headers["X-Upload-Content-Length"]), "got": b"", "video": None}
            return self.send(200, headers={"Location": f"http://127.0.0.1:{self.server.server_address[1]}/session/{sid}"})
        me = self.who("youtube.force-ssl", "youtube.upload")
        if path == "thumbnails/set":
            v = self.mine(q["videoId"], me)
            if v.get("fresh") and v["looks"] < 2:
                raise Refuse(400, "processing", "The video is still processing.")
            if not self.raw:
                raise Refuse(400, "mediaBodyRequired")
            v["thumbnail"] = self.raw
            return self.send(200, {})
        if path == "captions":
            line = re.search(r"boundary=(\w+)", self.headers["Content-Type"])[1]
            parts = self.raw.decode().split("--" + line)
            meta, text = json.loads(parts[1].split("\r\n\r\n", 1)[1]), parts[2].split("\r\n\r\n", 1)[1][:-2]
            if self.command == "PUT":
                w.captions[meta["id"]]["srt"] = text
            else:
                s = meta["snippet"]
                self.mine(s["videoId"], me)
                if any(c["video"] == s["videoId"] and c["language"] == s["language"] and c["name"] == s["name"] and c["kind"] != "asr" for c in w.captions.values()):
                    raise Refuse(409, "captionExists")
                w.captions["cap" + secrets.token_hex(4)] = {"video": s["videoId"], "language": s["language"], "name": s["name"], "kind": "standard", "srt": text}
            return self.send(200, {})
        raise Refuse(404, "notFound")

    def session(self, sid):
        w, s = self.w, self.w.sessions.get(sid)
        if not s:
            raise Refuse(404, "notFound")
        if self.command == "DELETE":
            del w.sessions[sid]
            return self.send(204)
        self.who()
        span = self.headers["Content-Range"]
        if not span.startswith("bytes */"):
            a, b = map(int, re.match(r"bytes (\d+)-(\d+)/", span).groups())
            if a != len(s["got"]) or b - a + 1 != len(self.raw):
                raise Refuse(400, "badRequest", "Wrong range")
            s["got"] += self.raw
        if len(s["got"]) == s["size"]:
            if not s["video"]:
                vid = "new" + secrets.token_hex(4)
                m = s["meta"]
                w.video(vid, s["channel"], m["snippet"]["title"], 0, 0, 61)
                v = w.videos[vid]
                v["snippet"].update(description=m["snippet"].get("description", ""), tags=m["snippet"].get("tags", []))
                v.update(fresh=True, file=s["got"], unlisted_yet=True)
                v["status"].update(m["status"])
                s["video"] = vid
            if self.after:
                return self.drop()
            return self.send(200, {"id": s["video"]})
        self.send(308, headers={"Range": f"bytes=0-{len(s['got']) - 1}"} if s["got"] else {})

    # ---- Analytics
    def analytics(self, path):
        me, q = self.who("yt-analytics.readonly"), self.q
        assert q["ids"] == "channel==MINE"
        start, end = (datetime.fromisoformat(q[k]).date() for k in ("startDate", "endDate"))
        only = q["filters"].split("==")[1].split(",") if "filters" in q else None
        vids = [v for v in self.w.videos.values() if v["channel"] == me and v["status"]["privacyStatus"] != "private" and (not only or v["id"] in only)]

        def views(v, day):
            born = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00")).astimezone(PT).date()
            return v["perday"] if born <= day <= UPTO else 0
        days = [start + timedelta(days=i) for i in range((min(end, UPTO) - start).days + 1)]
        total = {v["id"]: sum(views(v, d) for d in days) for v in vids}
        dim, names = q.get("dimensions"), q["metrics"].split(",")

        def cells(n):
            return [{"views": n, "engagedViews": n * 6 // 10, "estimatedMinutesWatched": n // 2, "averageViewPercentage": 71.5, "subscribersGained": n // 1000,
                     "subscribersLost": 0, "likes": n // 50}[m] for m in names]
        if dim == "day":
            rows = [[str(d)] + cells(sum(views(v, d) for v in vids)) for d in days if any(views(v, d) for v in vids)]
        elif dim == "video":
            assert int(q["maxResults"]) <= 200 and q["sort"].startswith("-")
            rows = [[v["id"]] + cells(total[v["id"]]) for v in vids if total[v["id"]]]
        elif dim == "creatorContentType":
            kind = lambda v: "shorts" if v["player"]["embedWidth"] == "562" else "videoOnDemand"
            rows = [[k] + cells(sum(total[v["id"]] for v in vids if kind(v) == k)) for k in {kind(v) for v in vids if total[v["id"]]}]
        elif dim == "elapsedVideoTimeRatio":
            r = vids[0]["retention"] if vids else 0
            rows = [[(i + 1) / 100, max(.05, 1.1 - i * .004 - r * .02 - (max(0, i - 80) * .02))] for i in range(100)] if vids and total[vids[0]["id"]] else []
        elif dim == "insightTrafficSourceType":
            n = sum(total.values())
            rows = [["SHORTS", n * 9 // 10], ["YT_SEARCH", n // 10], ["NEW_THING", 1]] if n else []
        else:
            rows = [cells(sum(total.values()))] if sum(total.values()) else []
        self.send(200, {"columnHeaders": [{"name": x} for x in ([dim] if dim else []) + names], "rows": rows})

    # ---- Reporting
    def reporting(self, path):
        me = self.who("yt-analytics.readonly")
        here = f"http://127.0.0.1:{self.server.server_address[1]}/reporting/"
        if path == "jobs" and self.command == "POST":
            self.w.jobs[me] = {"id": "job" + me[2:5], "reportTypeId": json.loads(self.raw)["reportTypeId"]}
            return self.send(200, self.w.jobs[me])
        if path == "jobs":
            return self.send(200, {"jobs": [self.w.jobs[me]] if me in self.w.jobs else []})
        if path.endswith("/reports"):
            day = f"{UPTO}T00:00:00Z"
            return self.send(200, {"reports": [
                {"id": "r1", "startTime": day, "createTime": "2026-01-01T00:00:00Z", "downloadUrl": here + "file/old"},
                {"id": "r2", "startTime": day, "createTime": "2026-01-02T00:00:00Z", "downloadUrl": here + "file/new"}]})
        n, vid = 999 if path.endswith("old") else 1000, "longvideo01" if me[2] == "a" else "longvideo02"
        self.send(200, ("date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
                        f"20260101,{me},{vid},{n},0.05\n20260101,{me},{vid},1000,0.03\n").encode(), kind="text/csv")


def start(port=0, world=None):
    server = ThreadingHTTPServer(("127.0.0.1", port), Fake)
    server.daemon_threads = True
    server.world = world or example()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    s = start(int(sys.argv[1]) if len(sys.argv) > 1 else 8791)
    print("stand-in YouTube on", s.server_address[1], flush=True)
    threading.Event().wait()
