"""A stand-in for Meta's Graph API and upload server, on this computer. It follows the documented rules."""
import json
import re
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

TOKEN = "EAAtesttokentesttokentest"
ME = "17841400000000001"
NOW = datetime.now(timezone.utc)
iso = lambda hours: (NOW - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S+0000")


class Refuse(Exception):
    def __init__(self, status, code, message, sub=None):
        self.status, self.body = status, {"error": {"message": message, "type": "OAuthException", "code": code, "error_subcode": sub}}


class World:
    def __init__(self):
        self.posts, self.comments, self.containers, self.others = {}, {}, {}, {}
        self.calls, self.faults, self.token, self.published = [], [], TOKEN, 0
        self.break_at, self.looks = None, 1  # where an upload breaks once, and how long the video is prepared
        self.full = 1  # how many bytes make the whole video
        self.lock = threading.RLock()
        for i, (caption, hours, kind, views) in enumerate([
                ("Fresh reel\nwith a second line #one", 5, "REELS", 900), ("Hit <b>reel</b>", 30, "REELS", 24000),
                ("Third", 60, "REELS", 1000), ("Fourth", 90, "REELS", 1200), ("Fifth", 94, "REELS", 1100),
                (None, 40, "FEED", 300), ("Before I went professional", 9000, "FEED", None)]):
            self.post(f"1800000000000000{i}", caption, hours, kind, views)
        self.posts["18000000000000001"]["comments_count"] = 3
        for cid, who, text, reply, hidden in [("1790000000000001", "fan_one", "Next <script>part</script>?", None, False),
                                              ("1790000000000002", "fan_two", "Done", "Thanks!", False),
                                              ("1790000000000003", "asli.insta", "My own", None, False)]:
            self.comments[cid] = {"id": cid, "media": "18000000000000001", "username": who, "text": text, "hidden": hidden,
                                  "timestamp": iso(3), "replies": []}
            if reply:
                self.comments[cid]["replies"].append({"id": cid + "9", "username": "asli.insta", "text": reply, "timestamp": iso(2)})

    def post(self, pid, caption, hours, kind, views):
        self.posts[pid] = {"id": pid, "media_type": "VIDEO" if kind == "REELS" else "IMAGE", "media_product_type": kind,
                           "permalink": f"https://www.instagram.com/reel/Ab_{pid[-3:]}/", "timestamp": iso(hours),
                           "like_count": (views or 0) // 20, "comments_count": 0, "views": views,
                           "thumbnail_url" if kind == "REELS" else "media_url": "https://x.cdninstagram.com/a.jpg",
                           **({"caption": caption} if caption else {})}


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def go(self):
        w, url = self.server.world, urlsplit(self.path)
        self.q = {k: v[0] for k, v in parse_qs(url.query).items()}
        name = f"{self.command} {url.path}"
        w.calls.append(name)
        assert "token" not in url.query
        fault = next((f for f in w.faults if re.search(f["on"], name)), None)
        if fault:
            w.faults.remove(fault)
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if url.path.startswith("/upload/"):
                return self.upload(w, url.path.rsplit("/", 1)[1], size)
            self.q.update({k: v[0] for k, v in parse_qs(self.rfile.read(size).decode()).items()})
            if fault and not fault.get("after"):
                raise Refuse(fault.get("status", 400), fault["code"], "Made-up problem", fault.get("sub"))
            if self.headers.get("Authorization") != "Bearer " + w.token:
                raise Refuse(400, 190, "Session has expired")
            with w.lock:
                body = self.answer(w, url.path.split("/")[3:])
            if fault:  # it was done, but the answer is lost
                self.close_connection = True
                return self.connection.shutdown(2)
            self.send(200, body)
        except Refuse as e:
            self.send(e.status, e.body)

    do_GET = do_POST = go

    def upload(self, w, cid, size):
        c = w.containers[cid]
        assert self.headers["Authorization"] == "OAuth " + w.token and int(self.headers["offset"]) == len(c["file"])
        if w.break_at:
            part, w.break_at = self.rfile.read(w.break_at), None
            c["file"] += part
            self.close_connection = True
            return self.connection.shutdown(2)
        c["file"] += self.rfile.read(size)
        assert len(c["file"]) == int(self.headers["file_size"])
        self.send(200, {"success": True, "message": "Upload successful."})

    def answer(self, w, path):
        q, post = self.q, self.command == "POST"
        if path == ["me", "assigned_instagram_accounts"]:
            return {"data": [{"id": ME, "username": "asli.insta"}]}
        if path == [ME] and q["fields"].startswith("business_discovery"):
            name = re.match(r"business_discovery\.username\(([\w.]+)\)", q["fields"])[1]
            if name not in w.others:
                raise Refuse(400, 110, "Invalid user id")
            return {"business_discovery": {"id": "1784" + name, "username": name, "name": name.title(), "followers_count": 5000,
                                           "media": {"data": w.others[name]}}}
        if path == [ME]:
            return {"id": ME, "username": "asli.insta", "name": "Asli Insta", "followers_count": 321}
        if path == [ME, "media"] and post:
            assert q["upload_type"] == "resumable" and q["media_type"] == "REELS"
            cid = f"1750000000000{len(w.containers):04d}"
            w.containers[cid] = {"file": b"", "state": "IN_PROGRESS", "looks": w.looks, **q}
            return {"id": cid, "uri": f"http://127.0.0.1:{self.server.server_address[1]}/upload/ig-api-upload/v27.0/{cid}"}
        if path == [ME, "media"]:  # two pages
            every = sorted(w.posts.values(), key=lambda p: p["timestamp"], reverse=True)
            part = every[4:] if q.get("after") else every[:4]
            return {"data": [{k: v for k, v in p.items() if k != "views"} for p in part],
                    "paging": {"cursors": {"after": "x"}, **({} if q.get("after") else {"next": "https://evil.example/"})}}
        if path == [ME, "media_publish"]:
            c = w.containers[q["creation_id"]]
            if c["state"] != "FINISHED":
                raise Refuse(400, 9007, "Not ready", 2207027)
            c["state"], w.published = "PUBLISHED", w.published + 1
            w.post(f"1810000000000000{w.published}", c.get("caption"), 0, "REELS", 0)
            return {"id": f"1810000000000000{w.published}"}
        if path == [ME, "insights"]:
            assert q["metric_type"] == "total_value" and int(q["until"]) - int(q["since"]) <= 30 * 86400 + 3600
            return {"data": [{"name": m, "period": "day", "total_value": {"value": 5000}} for m in q["metric"].split(",")]}
        if len(path) == 2 and path[1] == "insights":
            p, asked = w.posts[path[0]], q["metric"].split(",")
            if p["views"] is None:
                raise Refuse(400, 100, "Media posted before business account conversion", 2108006)
            have = {"views": p["views"], "reach": p["views"] // 2, "saved": 7, "shares": 9}
            have.update({"ig_reels_avg_watch_time": 8500, "reels_skip_rate": 35.5} if p["media_product_type"] == "REELS" else {"follows": 2})
            if set(asked) - set(have):
                raise Refuse(400, 100, "Metric not supported")
            return {"data": [{"name": m, "period": "lifetime", "values": [{"value": have[m]}]} for m in asked]}
        if len(path) == 2 and path[1] == "comments":
            return {"data": [{**{k: v for k, v in c.items() if k not in ("media", "replies")},
                              **({"replies": {"data": c["replies"]}} if c["replies"] else {})}
                             for c in w.comments.values() if c["media"] == path[0]]}
        if len(path) == 2 and path[1] == "replies" and post:
            w.comments[path[0]]["replies"].append({"id": "1", "username": "asli.insta", "text": q["message"], "timestamp": iso(0)})
            return {"id": "1"}
        if path[0] in w.comments and post:
            w.comments[path[0]]["hidden"] = q["hide"] == "true"
            return {"success": True}
        if path[0] in w.containers:
            c = w.containers[path[0]]
            if c["state"] == "IN_PROGRESS" and len(c["file"]) >= w.full:
                c["looks"] -= 1
                if c["looks"] <= 0:
                    c["state"] = "FINISHED"
            return {"id": path[0], "status_code": c["state"], "status": c["state"],
                    "video_status": {"uploading_phase": {"bytes_transferred": len(c["file"])}}}
        if path[0] in w.posts:
            return {k: v for k, v in w.posts[path[0]].items() if k != "views"}
        raise Refuse(400, 100, "Unknown path " + "/".join(path))


def start():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    server.daemon_threads, server.world = True, World()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
