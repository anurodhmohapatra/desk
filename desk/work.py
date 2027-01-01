"""The user's own work: a playbook for each channel, ideas with their scripts, and every earlier version of both.

None of this is deleted with a channel, and every save keeps the version before it, so anything can be undone."""
import difflib
import json

from . import DeskError, actions, db, stats

LONGEST = 60_000
# key, name, what belongs in it
FIELDS = [
    ("niche", "What it is about", "The subject, and what makes this channel different from others on it."),
    ("audience", "Who it is for", "Who watches, and what they already know."),
    ("language", "Language", "Spoken and on-screen language, such as: Hinglish voice, English text on screen."),
    ("voice", "How it sounds", "Tone, sentence length, favourite words, and a few lines that sound right."),
    ("avoid", "Never say or do", "Words, topics and habits that do not belong on this channel."),
    ("hooks", "Openings that work", "First lines or kinds of opening that kept people watching."),
    ("structure", "Script template", "The parts of a script in order, with what each part must do."),
    ("length", "How long", "Running time, number of words and speaking speed."),
    ("titles", "Titles, captions and hashtags", "Patterns that work, and the hashtags to use."),
    ("facts", "Facts and sources", "How claims are checked, and which sources count."),
    ("lessons", "What we have learned", "Lessons from your own results. Suggestions you accept can be added here."),
]
NAMES = {k: name for k, name, _ in FIELDS}
RULES = {"goal": "reach", "times": 3.0, "days": 14, "formats": "S", "topics": ""}
# Parts that channels of one brand share when they are linked. Every part except `formats` can be switched either way.
SHARED = ("niche", "audience", "language", "voice", "avoid", "hooks", "structure", "facts")
CAN_SHARE = [k for k in (*NAMES, *RULES) if k != "formats"]
STAGES = [("idea", "Idea"), ("script", "Script"), ("ready", "Ready to make"), ("published", "Published"), ("learned", "Learned")]
IDEA = ("title", "stage", "note", "script", "caption", "link", "video")


# ---- versions

def _keep(con, kind, item, who, body):
    text = json.dumps(body, ensure_ascii=False, sort_keys=True)
    last = con.execute("SELECT id, body FROM history WHERE kind=? AND item=? ORDER BY id DESC LIMIT 1", (kind, str(item))).fetchone()
    if last and last["body"] == text:
        return last["id"]
    return con.execute("INSERT INTO history(kind, item, at, who, body) VALUES(?,?,?,?,?)",
                       (kind, str(item), db.now(), who, text)).lastrowid


def version(kind, item, con=None):
    sql = "SELECT max(id) AS id FROM history WHERE kind=? AND item=?"
    row = con.execute(sql, (kind, str(item))).fetchone() if con else db.one(sql, kind, str(item))
    return row["id"] or 0


def _same(con, kind, item, seen):
    """A page that was opened before Claude or another window saved something must not wipe that out."""
    if seen is not None and seen != version(kind, item, con):
        raise DeskError("This was changed somewhere else since you opened it, perhaps by Claude. Copy your text, then open it again.",
                        "changed", 409)


def _lines(before, after):
    """What changed between two texts: [sign, line], with unchanged lines left out except beside a change."""
    out = []
    for group in difflib.SequenceMatcher(None, a := before.splitlines(), b := after.splitlines(), autojunk=False).get_grouped_opcodes(1):
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                out += [[" ", x] for x in a[i1:i2]]
            else:
                out += [["-", x] for x in a[i1:i2]] + [["+", x] for x in b[j1:j2]]
    return out


def history(kind, item, limit=50):
    """Newest first. Each version says what it changed."""
    rows = db.rows("SELECT * FROM history WHERE kind=? AND item=? ORDER BY id DESC LIMIT ?", kind, str(item), limit + 1)
    names, out = {**NAMES, "title": "Title", "stage": "Stage", "note": "Notes", "script": "Script", "caption": "Description or caption",
                  "link": "Link", "video": "Video", "goal": "Main goal", "times": "Times the usual", "days": "Newest days",
                  "formats": "Kind of video", "topics": "Search topics"}, []
    for i, r in enumerate(rows[:limit]):
        new = json.loads(r["body"])
        old = json.loads(rows[i + 1]["body"]) if i + 1 < len(rows) else {}
        changes = [{"name": names.get(k, k), "lines": _lines(str(old.get(k) or ""), str(new.get(k) or ""))}
                   for k in [*names] if (old.get(k) or "") != (new.get(k) or "")]
        out.append({"id": r["id"], "at": r["at"], "who": r["who"], "now": i == 0, "changes": changes})
    return out


def restore(hid):
    """Go back to an earlier version. The version in use now stays in the history, so this can be undone too."""
    r = db.one("SELECT * FROM history WHERE id=?", hid)
    if not r:
        raise DeskError("Desk does not have that version.", "version", 404)
    body = json.loads(r["body"])
    if r["kind"] == "playbook":
        with db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            _put_playbook(con, r["item"], {**_body(con, r["item"]), **body}, "you")
    else:
        idea(int(r["item"]))
        with db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            db.put(con, "ideas", {"id": int(r["item"]), "channel": body["channel"], "updated": db.now(), **{k: body.get(k) for k in IDEA}})
            _keep(con, "idea", r["item"], "you", body)
    return {"kind": r["kind"], "item": r["item"]}


# ---- playbooks

def _clean(fields):
    """Only known fields, in the right form."""
    if not isinstance(fields, dict):
        raise DeskError("A playbook is a list of named fields.", "playbook")
    out = {}
    for k, v in fields.items():
        if k in NAMES:
            if not isinstance(v, str) or len(v) > LONGEST:
                raise DeskError(f"“{NAMES[k]}” must be text of at most {LONGEST:,} characters.", "playbook")
            out[k] = v.strip()
        elif k == "goal":
            if v not in ("reach", "followers"):
                raise DeskError("The main goal is reach or followers.", "playbook")
            out[k] = v
        elif k == "formats":
            if v not in ("S", "L", "SL"):
                raise DeskError("Choose Shorts, long videos or both.", "playbook")
            out[k] = v
        elif k == "topics":
            if not isinstance(v, str) or len(v) > 500:
                raise DeskError("The search topics are too long.", "playbook")
            out[k] = ", ".join(t.strip() for t in v.split(",") if t.strip())
        elif k in ("times", "days"):
            low, high = (1.2, 100) if k == "times" else (1, 365)
            try:
                v = float(v) if k == "times" else int(v)
            except (TypeError, ValueError):
                v = None
            if v is None or not low <= v <= high:
                raise DeskError("“Times the usual” goes from 1.2 to 100." if k == "times" else "“Newest days” goes from 1 to 365.", "playbook")
            out[k] = v
        else:
            raise DeskError(f"A playbook has no field called {k}. It has: {', '.join([*NAMES, *RULES])}.", "playbook")
    return out


def playbook(channel):
    row = db.one("SELECT * FROM playbooks WHERE channel=?", channel)
    body = json.loads(row["body"]) if row else {}
    return {**dict.fromkeys(NAMES, ""), **RULES, **body}


def has_playbook(channel):
    return any(playbook(channel)[k] for k in NAMES)


def _body(con, channel):
    row = con.execute("SELECT body FROM playbooks WHERE channel=?", (channel,)).fetchone()
    return {**dict.fromkeys(NAMES, ""), **RULES, **(json.loads(row["body"]) if row else {})}


def _put_playbook(con, channel, body, who):
    """Save a playbook, and its shared parts in the linked ones too. Each channel keeps a history of its own."""
    for other, parts in _partners(con, channel).items():
        old = _body(con, other)
        new = {**old, **{k: body[k] for k in parts}}
        if new != old:
            _put_one(con, other, new, who)
    return _put_one(con, channel, body, who)


def _put_one(con, channel, body, who):
    db.put(con, "playbooks", {"channel": channel, "updated": db.now(), "body": json.dumps(body, ensure_ascii=False)})
    return _keep(con, "playbook", channel, who, body)


def save_playbook(channel, fields, who="you", seen=None):
    fields = _clean(fields)
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        _same(con, "playbook", channel, seen)
        return _put_playbook(con, channel, {**_body(con, channel), **fields}, who)


def copy_playbook(source, target):
    """Start from another channel's playbook. Its lessons stay behind, because they came from that channel's own results."""
    if not has_playbook(source):
        raise DeskError("That channel has no playbook yet.", "playbook")
    body = {k: v for k, v in playbook(source).items() if k != "lessons"}
    return save_playbook(target, body)


def basics(c):
    """A plain starting point that suits the site. The user changes it, or Claude drafts a better one from real videos."""
    if c["site"] == "instagram":
        length, titles = "15 to 45 seconds.", "First line of the caption says what the Reel is about. 3 to 5 hashtags that fit the topic."
    else:
        length, titles = "Shorts: 25 to 45 seconds. Long videos: as long as the story needs.", \
            "Say the subject in the first 40 characters. One clear promise. At most 3 words on a thumbnail, and not the title's words."
    return {"length": length, "titles": titles,
            "hooks": "Start with the result, the strange fact or the problem.\nNo greeting, no channel name, no “in this video”.",
            "structure": "1. Opening (first 3 seconds): one line that makes people need the answer.\n2. The situation: who, what and why it "
                         "matters, in concrete words.\n3. The turn: something the viewer did not expect.\n4. The answer: pay off the "
                         "opening in plain words.\n5. The end: one question or one request, not both.",
            "facts": "Every number and claim needs a source. Mark anything unchecked with (verify)."}


# ---- linked playbooks: channels of one brand share some parts, and each part can be switched

def _link(con, channel):
    """(brand, parts that this channel shares), or (None, set())"""
    row = con.execute("SELECT brand, shared FROM links WHERE channel=?", (channel,)).fetchone()
    return (row["brand"], set(json.loads(row["shared"]))) if row else (None, set())


def _members(con, channel):
    brand, _ = _link(con, channel)
    return [r["channel"] for r in con.execute("SELECT channel FROM links WHERE brand=? AND channel<>? ORDER BY rowid", (brand, channel))]


def _partners(con, channel):
    """{linked channel: the parts both of them share}"""
    mine = _link(con, channel)[1]
    return {o: both for o in _members(con, channel) if (both := mine & _link(con, o)[1])}


def _set_shared(con, channel, parts):
    con.execute("UPDATE links SET shared=? WHERE channel=?", (json.dumps(sorted(parts)), channel))


def link(channel, other):
    """Nothing is overwritten: where both have a different text, that part stays separate until the user picks one."""
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if channel == other or _link(con, channel)[0]:
            raise DeskError("This playbook is already linked. Unlink it first.", "link")
        brand, theirs = _link(con, other)
        if not brand:
            brand, theirs = other, set(SHARED)
            con.execute("INSERT INTO links(channel, brand, shared) VALUES(?,?,?)", (other, brand, "[]"))
        a, b = _body(con, channel), _body(con, other)
        parts = {k for k in theirs if not a[k] or not b[k] or a[k] == b[k]}
        con.execute("INSERT INTO links(channel, brand, shared) VALUES(?,?,?)", (channel, brand, json.dumps(sorted(parts))))
        if len(_members(con, channel)) == 1:
            _set_shared(con, other, parts)
        full = {**a, **{k: a[k] or b[k] for k in parts}}
        if any(full[k] for k in NAMES):
            _put_playbook(con, channel, full, "you")


def unlink(channel):
    """Both keep the text they have now."""
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        left = _members(con, channel)
        con.execute("DELETE FROM links WHERE channel=?", (channel,))
        if len(left) == 1:
            con.execute("DELETE FROM links WHERE channel=?", (left[0],))


def _separate(con, channel, part):
    for c in (channel, *_members(con, channel)):
        if c == channel or len([o for o, both in _partners(con, c).items() if part in both]) == 0:
            _set_shared(con, c, _link(con, c)[1] - {part})


def switch(channel, part, shared, text=None, seen=None):
    """Share one part, with the text the user picked, or make it this channel's own."""
    if part not in CAN_SHARE:
        raise DeskError("That part cannot be shared.", "link")
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if not _members(con, channel):
            raise DeskError("Link this playbook with another one first.", "link")
        if not shared:
            return _separate(con, channel, part)
        _same(con, "playbook", channel, seen)
        value = _clean({part: text})[part]
        others = _members(con, channel)
        group = [o for o in others if part in _link(con, o)[1]] or others
        for c in (channel, *group):
            _set_shared(con, c, _link(con, c)[1] | {part})
        return _put_playbook(con, channel, {**_body(con, channel), part: value}, "you")


def _plain(title):
    return title.removesuffix(" on Instagram").strip().lower()


def links(channel):
    """What the Playbook page shows about linking. Channels that were removed from Desk are left out."""
    known = {c["id"]: c for c in db.rows("SELECT id, title, site, handle FROM channels ORDER BY added")}
    card = lambda c: {"id": c["id"], "title": c["title"], "site": c["site"]}
    me = known[channel]
    with db.connect() as con:
        members = [o for o in _members(con, channel) if o in known]
        partners = _partners(con, channel)
        free = [] if _link(con, channel)[0] else [c for c in known.values() if c["id"] != channel]
        bodies = {o: _body(con, o) for o in members}

    def alike(c):
        a, b = sorted((_plain(me["title"]), _plain(c["title"])), key=len)
        return bool(me["handle"] and me["handle"].lower() == (c["handle"] or "").lower()) or a == b or len(a) >= 6 and b.startswith(a)
    return {"with": [card(known[o]) for o in members], "can": [{**card(c), "alike": alike(c)} for c in free], "parts": CAN_SHARE,
            "shared": {k: [o for o in members if k in partners.get(o, ())] for k in CAN_SHARE},
            "theirs": {k: bodies[members[0]][k] for k in CAN_SHARE} if members else {}}


# ---- suggestions: a playbook is only changed by its owner

def suggest(channel, field, text, why, videos=(), instead="", who="claude"):
    text, why, instead = (str(x or "").strip() for x in (text, why, instead))
    if field not in NAMES:
        raise DeskError(f"Choose one of these fields: {', '.join(NAMES)}", "playbook")
    if not text or not why:
        raise DeskError("A suggestion needs the new text and the reason for it.", "suggestion")
    if len(text) > 4000 or len(why) > 2000:
        raise DeskError("That suggestion is too long.", "suggestion")
    if instead and instead not in playbook(channel)[field]:
        raise DeskError("The text to replace is not in the playbook.", "suggestion")
    for v in videos:
        if actions.video_of(v)["channel"] != channel:
            raise DeskError("The videos behind a suggestion must be from the same channel.", "suggestion")
    same = db.one("SELECT id FROM suggestions WHERE channel=? AND field=? AND text=? AND state='open'", channel, field, text)
    if same:
        return same["id"]
    with db.connect() as con:
        return con.execute("INSERT INTO suggestions(channel, created, who, field, text, instead, why, videos) VALUES(?,?,?,?,?,?,?,?)",
                           (channel, db.now(), who, field, text, instead, why,
                            json.dumps([actions.video_of(v)["id"] for v in videos]))).lastrowid


def suggestions(channel=None):
    rows = db.rows("SELECT * FROM suggestions WHERE state='open' ORDER BY id DESC")
    names = {c["id"]: c["title"] for c in db.rows("SELECT id, title FROM channels")}
    with db.connect() as con:
        partners = {c: _partners(con, c) for c in {r["channel"] for r in rows}}
    titles = {r["id"]: stats.short_title(r["title"]) for r in db.rows("SELECT id, title FROM videos")}
    return [{**{k: r[k] for k in ("id", "channel", "created", "who", "field", "text", "instead", "why")}, "name": NAMES[r["field"]],
             "shared": [names[o] for o, parts in partners[r["channel"]].items() if r["field"] in parts and o in names],
             "videos": [{"id": v, "title": titles[v]} for v in json.loads(r["videos"] or "[]") if v in titles]}
            for r in rows if channel in (None, r["channel"])]


def decide(sid, accept, here=False):
    """A shared part changes in every linked channel, or, with `here`, becomes this channel's own first."""
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        r = con.execute("SELECT * FROM suggestions WHERE id=? AND state='open'", (sid,)).fetchone()
        if not r:
            raise DeskError("That suggestion is already settled.", "suggestion", 404)
        if accept:
            if here:
                _separate(con, r["channel"], r["field"])
            body = _body(con, r["channel"])
            now = body[r["field"]]
            if r["instead"]:
                if r["instead"] not in now:
                    raise DeskError("The playbook has changed since this was suggested, so the text to replace is gone.", "changed", 409)
                body[r["field"]] = now.replace(r["instead"], r["text"], 1)
            else:
                body[r["field"]] = (now + "\n" + r["text"]).strip()
            _put_playbook(con, r["channel"], body, "suggestion")
        con.execute("UPDATE suggestions SET state=? WHERE id=?", ("accepted" if accept else "dismissed", sid))


# ---- ideas and scripts

def idea(iid):
    row = db.one("SELECT * FROM ideas WHERE id=?", iid)
    if not row:
        raise DeskError("Desk does not know this idea.", "idea", 404)
    return row


def _check_idea(fields, channel):
    out = {}
    for k, v in fields.items():
        if k not in IDEA:
            raise DeskError(f"An idea has no field called {k}.", "idea")
        v = v if v is not None else ""
        if not isinstance(v, str) or len(v) > LONGEST:
            raise DeskError("That text is too long for an idea.", "idea")
        out[k] = v.strip()
    if "title" in out and not out["title"]:
        raise DeskError("Give the idea a short title.", "idea")
    if "stage" in out and out["stage"] not in [s for s, _ in STAGES] + ["dropped"]:
        raise DeskError("That is not a stage.", "idea")
    if out.get("link") and not out["link"].startswith("https://"):
        raise DeskError("A link starts with https://", "idea")
    if out.get("video"):
        v = actions.video_of(out["video"])
        if v["channel"] != channel:
            raise DeskError("That video is on another channel.", "idea")
        out["video"] = v["id"]
    return out


def add_idea(channel, fields, who="you"):
    actions.channel_of(channel)
    fields = _check_idea({"title": "", "stage": "idea", **fields}, channel)
    with db.connect() as con:
        row = {**dict.fromkeys(IDEA, ""), **fields, "channel": channel}
        iid = con.execute(f"INSERT INTO ideas({', '.join(row)}, created, updated) VALUES({', '.join('?' * (len(row) + 2))})",
                          (*row.values(), db.now(), db.now())).lastrowid
        _keep(con, "idea", iid, who, row)
    return iid


def save_idea(iid, fields, who="you", seen=None):
    old = idea(iid)
    fields = _check_idea(fields, old["channel"])
    if fields.get("script") and old["stage"] == "idea" and "stage" not in fields:
        fields["stage"] = "script"
    if fields.get("video") and fields["video"] != old["video"] and "stage" not in fields:
        fields["stage"] = "published"
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        _same(con, "idea", iid, seen)
        old = dict(con.execute("SELECT * FROM ideas WHERE id=?", (iid,)).fetchone())
        row = {k: (old[k] or "") for k in (*IDEA, "channel")} | fields
        con.execute(f"UPDATE ideas SET updated=?, {', '.join(k + '=?' for k in fields)} WHERE id=?" if fields else
                    "UPDATE ideas SET updated=? WHERE id=?", (db.now(), *fields.values(), iid))
        return _keep(con, "idea", iid, who, row)


def link_uploads():
    """An idea that was uploaded from Desk finds its video by itself."""
    for r in db.rows("SELECT i.id, j.video, j.id AS job FROM ideas i JOIN jobs j ON json_extract(j.details, '$.idea')=i.id JOIN videos v ON v.id=j.video "
                     "WHERE j.state='done' AND coalesce(i.video, '')='' AND i.stage<>'dropped' AND v.channel=i.channel ORDER BY j.id"):
        if not idea(r["id"])["video"]:
            save_idea(r["id"], {"video": r["video"]}, "desk")
        db.run("UPDATE jobs SET details=json_remove(details, '$.idea') WHERE id=?", r["job"])  # once, so the user can unlink it
