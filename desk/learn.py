"""What a video's results say after 48 hours and after 7 days: did the opening, the middle or the topic hold it back?

Everything is compared with the same channel's other videos of the same kind, never with someone else's."""
import json
from datetime import timedelta
from statistics import median

from . import db, stats, work

WINDOWS = [(168, "7 days"), (48, "48 hours")]
FOLLOW = 60           # days that results stay on the screen
GOOD, POOR = 1.5, .7  # times the usual reach
CLEAR = .1            # a part is strong or weak when it is at least this far from the usual
RATIO, ENOUGH = 1.4, 8  # when two lengths differ this much, over this many videos, say so

SAYS = {
    "winner": ("Worked", "Make another one on this topic, with the same kind of opening."),
    "few": ("Many views, few followers", "The topic travels. Next time, give people a reason to come back, such as a series or a clear promise."),
    "hook": ("The opening lost people", "Keep the topic. Write a stronger first line and first picture."),
    "middle": ("The middle lost people", "Keep the opening. Cut or rewrite the part where people leave."),
    "both": ("Opening and middle lost people", "Change the format before you try this topic again."),
    "topic": ("The topic did not travel", "People who saw it stayed, but few were shown it. Try another topic or a clearer title."),
    "low": ("Fewer views than usual", "No single reason stands out yet."),
    "usual": ("About usual", "Nothing to change because of this one."),
}


def part(value, usual):
    """One number next to the channel's usual."""
    if value is None:
        return None
    level = None
    if usual:
        level = "strong" if value >= usual * (1 + CLEAR) else "weak" if value <= usual * (1 - CLEAR) else "usual"
    return {"value": value, "usual": usual, "level": level}


def judge(times, hook, middle, fans):
    weak = [name for name, x in (("hook", hook), ("middle", middle)) if x and x["level"] == "weak"]
    if times >= GOOD:
        return "few" if fans and fans["usual"] and fans["value"] < fans["usual"] / 2 else "winner"
    if times > POOR:
        return "usual"
    if len(weak) == 2:
        return "both"
    if weak:
        return weak[0]
    return "topic" if hook and middle and hook["level"] and middle["level"] else "low"


class Results:
    def __init__(self, pick=""):
        self.lib = lib = stats.Library(pick)
        self.rates = {v["id"]: lib.rates(v) for v in lib.out}

    def reached(self, v, age):
        """Views at an age. For Shorts only engaged views count, because plain views include people who swiped past."""
        n, r = self.lib.at(v["id"], age), self.rates[v["id"]]
        if n is None:
            return None
        if v["format"] == "S":
            return None if r["stayed"] is None else n * r["stayed"] / 100
        return n

    def fans(self, v):
        """New followers for every 1,000 views. Instagram does not tell this for a Reel."""
        r = self.rates[v["id"]]
        seen = v["counted"] if "reach" not in r else v["views"]
        return 1000 * r["subs"] / seen if seen and r["subs"] is not None else None

    def parts(self, v):
        r = self.rates[v["id"]]
        return {"hook": r["clicks"] if v["format"] == "L" else r["stayed"],
                "middle": r["average"] if v["format"] == "R" else r["watched"], "fans": self.fans(v)}

    def review(self, v):
        """The newest finished check of a video, or None while there is nothing fair to compare."""
        others = self.lib.like(v)[:50]
        for age, name in WINDOWS:
            mine = self.reached(v, age)
            if mine is None:
                continue
            had = [x for x in (self.reached(o, age) for o in others) if x is not None]
            if len(had) < stats.MIN_OTHERS or not median(had):
                continue
            own, rest = self.parts(v), [self.parts(o) for o in others]

            def usual(k):
                have = [x[k] for x in rest if x[k] is not None]
                return median(have) if len(have) >= stats.MIN_OTHERS else None
            p = {k: part(own[k], usual(k)) for k in own}
            times = mine / median(had)
            what = judge(times, p["hook"], p["middle"], p["fans"])
            return {"window": name, "times": times, "reach": round(mine), "others": len(had), "verdict": what,
                    "says": SAYS[what][0], "next": SAYS[what][1], **p}
        return None

    def list(self):
        """Newest first: finished checks, and the videos that are still waiting for theirs."""
        done, waiting = [], []
        for v in self.lib.out:
            age = stats.hours(v["published"], self.lib.now)
            if age > FOLLOW * 24 or v["format"] == "P":
                continue
            r = self.review(v)
            if r:
                done.append({**self.lib.card(v), **r})
            elif age < 9 * 24:
                late = 3 if self.lib.by_channel[v["channel"]]["site"] == "youtube" else 0  # YouTube finishes counting late
                waiting.append({**self.lib.card(v), "ready": (db.when(v["published"]) + timedelta(days=2 + late)).strftime("%Y-%m-%dT%H:%M:%SZ")})
        return done, waiting


def results(pick=""):
    r = Results(pick)
    done, waiting = r.list()
    ideas = {i["video"]: i["id"] for i in db.rows("SELECT id, video FROM ideas WHERE coalesce(video, '')<>'' AND stage<>'dropped'")}
    for v in done:
        v["idea"] = ideas.get(v["id"])
    return {"rows": done, "waiting": waiting}


def steps(rows):
    """What to make next, for the home screen: videos that worked first, then ones with a clear thing to fix. Newest first."""
    links = [i["link"] for i in db.rows("SELECT link FROM ideas WHERE coalesce(link, '')<>''")]
    new = [v for v in rows if stats.hours(v["published"], db.now()) < 30 * 24 and not any(v["id"] in x or x == v["link"] for x in links)]
    return [v for v in new if v["verdict"] == "winner"][:5] + [v for v in new if v["verdict"] in ("few", "hook", "middle", "both", "topic")][:5]


def home(pick=""):
    """The overview, and the next thing to do in each part of Desk."""
    o, rows = stats.overview(pick), results(pick)["rows"]
    ids = {c["id"] for c in o["channels"]}
    ideas = [i for i in db.rows("SELECT channel, stage FROM ideas WHERE stage IN ('idea','script','ready')") if i["channel"] in ids]
    asked = [s["channel"] for s in db.rows("SELECT channel FROM suggestions WHERE state='open' ORDER BY id DESC") if s["channel"] in ids]
    open_ = [c for c in db.rows("SELECT * FROM comments WHERE coalesce(reply, '')='' AND NOT coalesce(hidden, 0) ORDER BY at DESC") if c["channel"] in ids]
    replied = any(c["channel"] in ids for c in db.rows("SELECT DISTINCT channel FROM comments WHERE coalesce(reply, '')<>'' AND NOT coalesce(hidden, 0)"))
    last = open_ and {k: open_[0][k] for k in ("text", "author", "at")}
    if last:
        v = db.one("SELECT title FROM videos WHERE id=?", open_[0]["video"])
        last["video"] = v and stats.short_title(v["title"])
    return {**o, "steps": steps(rows), "stages": {s: sum(i["stage"] == s for i in ideas) for s in ("idea", "script", "ready")},
            "suggestions": {"count": len(asked), "channel": asked[0] if asked else None},
            "comments": {"count": len(open_), "last": last or None, "replied": replied}, "checked": rows[0] if rows else None}


def lengths(channel, r=None):
    """Do shorter or longer videos do better here? Only said when the difference is large and there are enough videos."""
    r, groups = r or Results(channel), {}
    for v in r.lib.out:
        found = r.review(v) if v["seconds"] and v["format"] in "SL" else None
        if found:
            groups.setdefault(v["format"], []).append((v["seconds"], found["times"], v["id"]))
    for kind, rows in groups.items():
        rows.sort()
        if len(rows) < ENOUGH:
            continue
        half = len(rows) // 2
        a, b = rows[:half], rows[-half:]
        if a[-1][0] == b[0][0]:
            continue  # nearly all have the same length
        x, y = median(t for _, t, _ in a), median(t for _, t, _ in b)
        best, other, high, low = (a, b, x, y) if x > y else (b, a, y, x)
        if high < RATIO * max(low, .01):
            continue
        return {"text": f"{'Shorts' if kind == 'S' else 'Long videos'}: aim for {best[0][0]} to {best[-1][0]} seconds.",
                "why": f"Over {len(rows)} videos, those of {best[0][0]} to {best[-1][0]} seconds reached {high:.1f} times the usual, and those of "
                       f"{other[0][0]} to {other[-1][0]} seconds {low:.1f} times. That is a pattern, not proof.",
                "videos": [v for _, t, v in sorted(best, key=lambda z: -z[1])[:5]]}
    return None


def tidy():
    """After a sync: connect uploads with their ideas, move finished ones on, and suggest what the numbers show."""
    work.link_uploads()
    for c in db.rows("SELECT id FROM channels"):
        r = Results(c["id"])
        known = {v["id"]: v for v in r.lib.out}
        for i in db.rows("SELECT id, video FROM ideas WHERE channel=? AND stage='published' AND coalesce(video, '')<>''", c["id"]):
            found = r.review(known[i["video"]]) if i["video"] in known else None
            if found and found["window"] == WINDOWS[0][1]:
                work.save_idea(i["id"], {"stage": "learned"}, "desk")
        recent = db.one("SELECT 1 AS x FROM suggestions WHERE channel=? AND who='desk' AND field='length' AND (state='open' OR created>?)",
                        c["id"], (db.when(r.lib.now) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        found = None if recent else lengths(c["id"], r)
        if found and found["text"] not in work.playbook(c["id"])["length"]:
            work.suggest(c["id"], "length", found["text"], found["why"], found["videos"], who="desk")


def summary(channel):
    """The reviewed videos as plain rows, for Claude."""
    return [{k: v[k] for k in ("id", "title", "window", "seconds", "says")} | {
        "times_usual_reach": round(v["times"], 2), **{k: v[k] and {"value": round(v[k]["value"], 1), "usual": v[k]["usual"] and round(v[k]["usual"], 1)}
                                                     for k in ("hook", "middle", "fans")}} for v in results(channel)["rows"]]


def to_json(x):
    return json.dumps(x, ensure_ascii=False, indent=1)
