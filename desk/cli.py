"""Desk's commands. Reading needs no permission. Anything that changes YouTube or Instagram shows what it would do and stops,
unless --yes is given."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from . import DeskError, __version__, actions, backup, brief, db, health, learn, research, stats, sync, work


def clock(s):
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def local(text):
    return db.when(text).astimezone().strftime("%a %d %b %Y, %H:%M") if text else "-"


def table(rows, names):
    if not rows:
        print("Nothing here yet.")
        return
    cells = [[title for title, _ in names]] + [[str(f(r)) for _, f in names] for r in rows]
    wide = [max(len(r[i]) for r in cells) for i in range(len(names))]
    for r in cells:
        print("  ".join(c.ljust(w) for c, w in zip(r, wide)).rstrip())


def num(v, form="{:,.0f}"):
    return "-" if v is None else form.format(v)


def show(args, data, text):
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        text(data)


def ask(args, lines, no="Nothing was sent."):
    """The safety stop for every change."""
    print("\n".join(lines))
    if args.yes:
        return True
    print(f"\n{no} Run the same command with --yes to do it.")
    return False


def about(v):
    c = db.one("SELECT title FROM channels WHERE id=?", v["channel"])
    return [f"Channel: {c['title']}", f"Video:   {v['title']} ({v['id']})"]


# ---- reading

def do_channels(a):
    show(a, [stats.channel_card(c) for c in db.rows("SELECT * FROM channels ORDER BY added")], lambda d: table(d, [
        ("Channel", lambda r: r["title"]), ("Handle", lambda r: r["handle"] or "-"), ("Subs", lambda r: num(r["subs"])),
        ("Sign-in", lambda r: "sign in again" if r["status"] != "ok" else "full" if r["write"] else "read only"),
        ("Last problem", lambda r: r["note"] or "")]))


def do_overview(a):
    def text(d):
        if d["headline"]:
            h = d["headline"]
            print(f"{h['n']} of {h['of']} videos brought {h['share']}% of {h['channel']}'s views in 28 days.\n")
        table(d["channels"], [("Channel", lambda r: r["title"]), ("Subs", lambda r: num(r["subs"])),
                              ("Views, 28 days", lambda r: num(r["views"])), ("Stayed", lambda r: num(r["stayed"], "{:.0f}%")),
                              ("Watched", lambda r: num(r["watched"], "{:.0f}%"))])
        print(f"Counted up to {d['upto'] or '-'}\n\nGaining views now, since {local(d['gaining']['since'])}")
        table(d["gaining"]["items"], [("Gain", lambda r: f"+{r['gain']:,}"), ("Channel", lambda r: r["channel"]),
                                      ("Video", lambda r: r["title"])])
        print("\nComing up")
        table(d["coming"], [("When", lambda r: local(r["publish_at"])), ("Channel", lambda r: r["channel"]),
                            ("Video", lambda r: r["title"])])
    show(a, stats.overview(), text)


def do_videos(a):
    d = stats.video_list()
    want = actions.channel_of(a.channel)["id"] if a.channel else None
    rows = [r for r in d["rows"] if (not want or r["channel_id"] == want) and
            (not a.format or r["format"] == {"shorts": "S", "long": "L", "reels": "R", "posts": "P"}[a.format])][:a.limit]
    show(a, rows, lambda rows: table(rows, [
        ("ID", lambda r: r["id"]), ("Published", lambda r: r["published"][:10] if r["privacy"] != "private" else "private"),
        ("Views", lambda r: num(r["views"])), ("Usual", lambda r: num(r["usual"], "{:.1f}x")),
        ("Stayed", lambda r: num(r["stayed"], "{:.0f}%")), ("Watched", lambda r: num(r["watched"], "{:.0f}%")),
        ("Subs", lambda r: num(r["subs"])), ("Title", lambda r: r["title"])]))


def do_video(a):
    v = actions.video_of(a.video)
    try:
        actions.fetch_subtitles(v["id"])
    except DeskError as e:
        print(f"Subtitles: {e}", file=sys.stderr)

    def text(d):
        s, w = d["stats"], d["watching"]
        if d["site"] == "instagram":
            return print(f"{d['description'] or d['full_title']}\n{d['channel']}, {local(d['published'])}, {d['link'] or ''}\n"
                         f"Views {num(d['views'])}, {num(d['usual'], '{:.1f}x')} the usual. Reach {num(s['reach'])}, stayed past "
                         f"3 seconds {num(s['stayed'], '{:.0f}%')}, average watch {num(s['average'], '{:.1f} s')}, likes per 100 "
                         f"{num(s['likes'], '{:.1f}')}, saved {num(s['saved'])}, shared {num(s['shares'])}")
        print(f"{d['full_title']}\n{d['channel']}, {clock(d['seconds'])}, {d['privacy']}, {local(d['published'])}\n"
              f"Views {d['views']:,}, {num(d['usual'], '{:.1f}x')} the usual. Stayed {num(s['stayed'], '{:.0f}%')}, watched "
              f"{num(s['watched'], '{:.0f}%')}, likes per 100 {num(s['likes'], '{:.1f}')}, subs {num(s['subs'])}")
        if w and w["drop"]:
            x = w["drop"]
            print(f"Biggest drop: {clock(x['from'])} to {clock(x['to'])}, from {x['before']:.0f}% to {x['after']:.0f}%")
        for line in w["said"] if w else []:
            print(f"  {clock(int(line['at']))}  {line['left']:.0f} in 100 left  {line['words']}")
        for x in d["sources"]:
            print(f"  {x['share']:.1f}%  {x['name']}")
    show(a, stats.video(v["id"]), text)


def do_schedule(a):
    lib = stats.Library()
    show(a, stats.coming_cards(lib), lambda d: table(d, [
        ("When", lambda r: local(r["publish_at"])), ("ID", lambda r: r["id"]), ("Channel", lambda r: r["channel"]),
        ("Video", lambda r: r["title"])]))


def do_comments(a):
    rows = [r for r in stats.comment_list()["rows"] if a.all or not (r["reply"] or r["hidden"])]
    show(a, rows[:a.limit], lambda d: table(d, [
        ("ID", lambda r: r["id"]), ("When", lambda r: local(r["at"])), ("Channel", lambda r: r["channel"]),
        ("From", lambda r: r["author"]), ("Comment", lambda r: r["text"].replace("\n", " "))]))


def do_uploads(a):
    rows = [stats.job_card(j) for j in db.rows("SELECT * FROM jobs ORDER BY id DESC LIMIT 20")]
    show(a, rows, lambda d: table(d, [
        ("No.", lambda r: r["id"]), ("State", lambda r: r["state"]), ("Sent", lambda r: f"{100 * r['sent'] // r['size']}%"),
        ("Channel", lambda r: r["channel"]), ("Title", lambda r: r["title"]), ("Video", lambda r: r["video"] or "-"),
        ("Note", lambda r: r["note"] or "")]))


def do_query(a):
    import sqlite3
    try:
        rows = db.look(a.sql)
    except sqlite3.Error as e:
        raise DeskError(f"The database said: {e}") from None
    show(a, rows, lambda d: table(d, [(k, lambda r, k=k: r[k]) for k in (d[0] if d else {})]))


def do_sync(a):
    result = health.full_sync(a.quick)
    if result is None:
        print("A sync is already running.")
        return
    if not a.quiet or any(result.values()):
        for title, notes in result.items():
            print(f"{datetime.now():%Y-%m-%d %H:%M} {title}: {'; '.join(notes) or 'up to date'}")
    trouble = db.setting("trouble") or {}
    for name, text in trouble.items():
        print(f"{datetime.now():%Y-%m-%d %H:%M} {name}: {text}")
    if any(result.values()) or trouble:
        sys.exit(1)


# ---- the user's own work. It stays in Desk, and every version is kept

def of(a):
    return actions.channel_of(a.channel)


def read_text(path):
    return Path(path).expanduser().read_text(encoding="utf-8") if path else None


def do_playbook(a):
    c = of(a)

    def text(d):
        for k, name, _ in work.FIELDS:
            print(f"{name} [{k}]\n  " + (d[k].replace("\n", "\n  ") or "-"))
        print("Research rules\n  " + ", ".join(f"{k}: {d[k] or '-'}" for k in work.RULES))
    show(a, work.playbook(c["id"]), text)


def do_playbook_save(a):
    c = of(a)
    try:
        new = work._clean(json.loads(read_text(a.file)))
    except ValueError:
        raise DeskError("That file is not JSON. It should look like {\"niche\": \"...\", \"voice\": \"...\"}") from None
    old = work.playbook(c["id"])
    change = {k: v for k, v in new.items() if old[k] != v}
    if not change:
        print("The playbook says this already.")
        return
    lines, shared = [f"Channel: {c['title']}"], work.links(c["id"])
    for o in shared["with"]:
        both = [work.NAMES.get(k, k) for k in change if o["id"] in shared["shared"].get(k, [])]
        lines += [f"Also changes {o['title']}, which shares: {', '.join(both)}"] if both else []
    for k, v in change.items():
        lines += [f"{work.NAMES.get(k, k)}:"] + [f"  {sign} {line}" for sign, line in work._lines(str(old[k]), str(v)) if sign != " "]
    if ask(a, lines, "Nothing was saved."):
        work.save_playbook(c["id"], change, "claude")
        print("Saved in Desk. The version before it is in the playbook's history.")


def do_ideas(a):
    want = of(a)["id"] if a.channel else None
    names = {c["id"]: c["title"] for c in db.rows("SELECT id, title FROM channels")}
    rows = [{**i, "channel_title": names[i["channel"]]} for i in db.rows("SELECT * FROM ideas WHERE stage<>'dropped' ORDER BY updated DESC")
            if i["channel"] in names and want in (None, i["channel"])]
    show(a, rows, lambda d: table(d, [("No.", lambda r: r["id"]), ("Stage", lambda r: dict(work.STAGES)[r["stage"]]),
                                      ("Channel", lambda r: r["channel_title"]), ("Idea", lambda r: r["title"])]))


def do_idea(a):
    def text(i):
        print(f"{i['title']}\n{dict(work.STAGES).get(i['stage'], 'Put away')}, {actions.channel_of(i['channel'])['title']}")
        for k in ("note", "link", "script", "caption", "video"):
            if i[k]:
                print(f"\n{k.capitalize()}\n{i[k]}")
    show(a, work.idea(a.idea), text)


def do_idea_add(a):
    iid = work.add_idea(of(a)["id"], {"title": a.title, "note": a.note or "", "link": a.link or ""}, "claude")
    print(f"Saved in Desk as idea {iid}.")


def do_idea_save(a):
    fields = {"title": a.title, "stage": a.stage, "note": a.note, "link": a.link, "video": a.video,
              "script": read_text(a.script_file), "caption": read_text(a.caption_file)}
    fields = {k: v for k, v in fields.items() if v is not None}
    if not fields:
        raise DeskError("Say what to save, such as --script-file FILE")
    work.save_idea(a.idea, fields, "claude")
    print(f"Saved in idea {a.idea}. The version before it is in its history.")


def do_suggest(a):
    work.suggest(of(a)["id"], a.field, a.text, a.why, a.videos or [], a.instead or "")
    print("Waiting for an answer in Desk, on the Playbook page. Nothing was changed yet.")


def do_brief(a):
    print(brief.make(a.kind, a.target))


def do_rivals(a):
    show(a, db.rows("SELECT id, site, title, handle, subs, checked, note FROM rivals WHERE channel=? ORDER BY title", of(a)["id"]), lambda d: table(d, [
        ("No.", lambda r: r["id"]), ("Site", lambda r: r["site"]), ("Channel", lambda r: r["title"]), ("Handle", lambda r: r["handle"] or "-"),
        ("Followers", lambda r: num(r["subs"])), ("Note", lambda r: r["note"] or "")]))


def do_follow(a):
    for who in a.who:
        research.add_rival(of(a)["id"], who)
        print(f"Following {who}.")


def do_unfollow(a):
    research.remove_rival(a.number)
    print("Not followed any more.")


def do_research(a):
    c = of(a)
    if a.search:
        research.search(c["id"], a.search)
    elif a.check:
        research.check(c["id"])
    show(a, research.finds(c["id"]), lambda d: table(d, [
        ("Times usual", lambda r: f"{r['times']:.1f}x" + ("" if r["sure"] else "?")), ("Views", lambda r: num(r["views"])), ("Creator", lambda r: r["creator"]),
        ("Published", lambda r: r["published"][:10]), ("Title", lambda r: r["title"][:70]), ("Link", lambda r: r["link"] or "-")]))


def do_results(a):
    d = learn.results(of(a)["id"] if a.channel else "")
    show(a, d, lambda d: table(d["rows"], [("ID", lambda r: r["id"]), ("After", lambda r: r["window"]), ("Times usual", lambda r: f"{r['times']:.1f}x"),
                                           ("Result", lambda r: r["says"]), ("Title", lambda r: r["title"][:60])]))


def do_backup(a):
    if a.days:
        return table(backup.days(), [("Day", lambda r: r["day"]), ("Size", lambda r: f"{(r['size'] or 0) / 1e6:.1f} MB")])
    if a.restore:
        if ask(a, [f"Backup:  {a.restore}", "Replaces everything in Desk on this computer. What is there now is kept once, as: --restore before"],
               "Nothing was changed."):
            backup.restore(a.restore)
            print("Done. Open Desk and sign in again to any channel that asks for it.")
        return
    print(f"Saved on GitHub, {backup.now()['size'] / 1e6:.1f} MB.")


def do_doctor(a):
    d = health.checks()
    show(a, d, lambda d: table(d["checks"], [("", lambda r: "ok" if r["ok"] else "LOOK"), ("What", lambda r: r["name"]), ("", lambda r: r["text"])]))


def do_update(a):
    print(health.update() or "Desk is up to date.")
    print("If Desk is open, close it and open it again from its icon.")


# ---- changing

def do_upload(a):
    subs = []
    for s in a.subtitles or []:
        file, _, language = s.rpartition(":")
        if not file or len(language) < 2:
            raise DeskError("Write subtitles as FILE:LANGUAGE, such as words.srt:hi")
        subs.append({"file": str(Path(file).expanduser().resolve()), "language": language})
    details = {"channel": a.channel, "video": str(Path(a.file).expanduser()), "title": a.title,
               "description": Path(a.description_file).read_text(encoding="utf-8") if a.description_file else a.description,
               "tags": [t.strip() for t in (a.tags or "").split(",") if t.strip()],
               "thumbnail": str(Path(a.thumbnail).expanduser().resolve()) if a.thumbnail else None, "subtitles": subs,
               "when": "time" if a.at else "now" if a.now else "private", "at": a.at, "kids": a.kids and a.kids == "yes",
               "ai": a.ai, "again": a.again, "idea": a.idea}
    p = actions.plan(details)
    d = p["details"]
    out = {"now": "PUBLIC AS SOON AS IT IS UPLOADED", "private": "Private"}.get(d["when"]) or f"Public on {local(d['at'])}"
    reel = p["site"] == "instagram"
    if reel and d["when"] == "now":
        out = "POSTED FOR EVERYONE AS SOON AS IT IS UPLOADED"
    lines = [f"Channel: {p['channel_title']}", f"Title:   {d['title']}", f"File:    {p['file']}, {p['size'] / 1e6:.1f} MB",
             f"When:    {out}", f"Kids:    {'yes' if d['kids'] else 'no'}", f"AI:      {'yes' if d['ai'] else 'no'}",
             f"Extras:  {len(subs)} subtitle files, {'a' if d['thumbnail'] else 'no'} thumbnail"]
    if reel:
        lines = [lines[0], f"Caption: {d['description'] or '(none)'}", *lines[2:4], lines[5]]
        if d["when"] == "time":
            lines.append("Note:    Instagram cannot hold it, so Desk must be open and this computer awake at that time.")
    if p["before"]:
        lines.append(f"ALREADY UPLOADED to this channel on {local(p['before']['at'])}. Add --again to upload it twice.")
    if not ask(a, lines):
        return
    jid = actions.start(details)
    if actions.job(jid)["state"] == "planned":
        print("Planned. Keep Desk open and this computer awake at that time.")
        return
    j = actions.work(jid)
    print({"done": "Done: posted on Instagram" if reel else f"Done: https://youtu.be/{j['video']}", "failed": "It did not work."}.get(j["state"], f"State: {j['state']}"))
    if j["note"]:
        print(j["note"])
    if j["state"] != "done":
        sys.exit(1)


def do_resume(a):
    todo = db.rows("SELECT id FROM jobs WHERE state IN ('waiting','sending','finishing')")
    for t in todo:
        j = actions.work(t["id"])
        print(f"{j['id']}: {j['state']} {j['note'] or ''}")
    if not todo:
        print("No unfinished uploads.")


def do_edit(a):
    v = actions.video_of(a.video)
    tags = [t.strip() for t in a.tags.split(",") if t.strip()] if a.tags is not None else None
    new = [("title", a.title), ("description", a.description), ("tags", a.tags), ("who can see it", a.privacy)]
    if all(x is None for _, x in new):
        raise DeskError("Say what to change: --title, --description, --tags or --privacy")
    actions.check_text(a.title, a.description, tags)
    if ask(a, about(v) + [f"New {k}: {x}" for k, x in new if x is not None]):
        actions.edit(v["id"], a.title, a.description, tags, a.privacy)
        print("Saved on YouTube.")


def do_time(a):
    v = actions.video_of(a.video)
    at = None if a.at == "never" else a.at
    lines = [f"Goes public: {local(actions.moment(at))}" if at else "Stays private"]
    if ask(a, about(v) + lines):
        actions.set_time(v["id"], at)
        print("Saved on YouTube.")


def do_thumbnail(a):
    import mimetypes
    v = actions.video_of(a.video)
    if ask(a, about(v) + [f"New thumbnail: {a.file}"]):
        actions.set_thumbnail(v["id"], Path(a.file).expanduser().read_bytes(), mimetypes.guess_type(a.file)[0])
        print("Saved on YouTube.")


def do_subtitles(a):
    v = actions.video_of(a.video)
    data = Path(a.file).expanduser().read_bytes()
    n = len(actions.cues(actions.read_srt(data)))
    if ask(a, about(v) + [f"Subtitles: {a.file}, {n} lines, language {a.language}. Replaces a file in that language."]):
        actions.set_subtitles(v["id"], data, a.language)
        print("Saved on YouTube.")


def comment_lines(c):
    title = db.one("SELECT title FROM channels WHERE id=?", c["channel"])["title"]
    return [f"Channel: {title}", f"Comment: {c['author']}: {c['text']}"]


def do_reply(a):
    c = actions.comment_of(a.comment)
    if ask(a, comment_lines(c) + [f"Reply:   {a.text}"]):
        actions.reply(c["id"], a.text)
        print("Reply sent.")


def do_hide(a):
    c = actions.comment_of(a.comment)
    if ask(a, comment_lines(c) + ["It will be hidden from the video." if a.cmd == "hide" else "It will be shown again."]):
        actions.hide(c["id"], a.cmd == "hide")
        print("Done.")


# ---- the app itself

def do_open(a):
    from . import launcher
    launcher.open_desk(a.window)


def do_demo(a):
    from . import demo
    demo.run(a.window)


def do_serve(a):
    from . import server
    server.serve(a.port)


SKILLS = "~/.claude/skills"


def skill_text():
    return (Path(__file__).parent / "skill" / "SKILL.md").read_text(encoding="utf-8")


def add_skill(folder):
    """Put the skill where Claude Code finds it in every session. A changed one is kept beside it."""
    file, lines = Path(folder).expanduser() / "desk" / "SKILL.md", []
    file.parent.mkdir(parents=True, exist_ok=True)
    if file.exists() and file.read_text(encoding="utf-8") != skill_text():
        old = file.with_name("SKILL.old.md")
        file.replace(old)
        lines.append(f"There was a different skill, kept as {old}")
    file.write_text(skill_text(), encoding="utf-8")
    if folder == SKILLS:
        db.save_setting("skill", health._hash(skill_text()))  # so that Desk can renew its own skill after an update
    return [f"The Claude skill, for every session: {file}"] + lines


def drop_skill(folder):
    """Take the skill away, unless someone has changed it."""
    file = Path(folder).expanduser() / "desk" / "SKILL.md"
    if file.exists() and file.read_text(encoding="utf-8") == skill_text():
        file.unlink()
        if not any(file.parent.iterdir()):
            file.parent.rmdir()


def do_install(a):
    from . import launcher
    lines = launcher.install(daily=not a.no_daily)
    if Path(SKILLS).expanduser().parent.is_dir():
        lines += add_skill(SKILLS)
    else:
        lines.append("No Claude skill, because Claude Code is not on this computer. Run desk skill if you add it later")
    print("Added:\n" + "\n".join("  " + x for x in lines))


def do_skill(a):
    print("\n".join(add_skill(a.folder)))


def do_uninstall(a):
    from . import launcher
    launcher.uninstall()
    drop_skill(SKILLS)
    print(f"The icon, the daily sync and the Claude skill are gone. Your numbers are still in {db.home()}")


def parser():
    p = argparse.ArgumentParser(prog="desk", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    def add(name, fn, text, change=False, read=False):
        c = sub.add_parser(name, help=text, description=text)
        c.set_defaults(fn=fn)
        if read:
            c.add_argument("--json", action="store_true", help="print it as JSON")
        if change:
            c.add_argument("--yes", action="store_true", help="really do it")
        return c

    def opening(c):
        g = c.add_mutually_exclusive_group()
        g.add_argument("--window", action="store_true", default=None, help="this time, use a separate window (Chrome or Edge)")
        g.add_argument("--tab", dest="window", action="store_false", help="this time, use a normal browser tab")

    c = add("open", do_open, "open Desk in your browser")
    opening(c)
    c = add("demo", do_demo, "look around with made-up channels, no Google key needed")
    opening(c)
    c = add("serve", do_serve, "run the local server in this terminal")
    c.add_argument("--port", type=int, default=8757)
    c = add("install", do_install, "add the Desk icon, a sync every morning and the Claude skill")
    c.add_argument("--no-daily", action="store_true", help="leave out the morning sync, or take it away again")
    c = add("skill", do_skill, "add only the Claude skill, or add it for another AI tool")
    c.add_argument("--folder", default=SKILLS, help="where your AI tool keeps its skills")
    add("uninstall", do_uninstall, "take away the icon, the daily sync and the Claude skill")
    c = add("sync", do_sync, "fetch the newest numbers and comments")
    c.add_argument("--quick", action="store_true", help="only views and comments")
    c.add_argument("--quiet", action="store_true", help="print only problems")

    add("channels", do_channels, "your connected channels", read=True)
    add("overview", do_overview, "the overview screen", read=True)
    c = add("videos", do_videos, "all videos with their numbers", read=True)
    c.add_argument("--channel")
    c.add_argument("--format", choices=["shorts", "long", "reels", "posts"])
    c.add_argument("--limit", type=int, default=50)
    add("video", do_video, "one video: numbers, drops, sources", read=True).add_argument("video", help="ID or link")
    add("schedule", do_schedule, "what is waiting to go out", read=True)
    c = add("comments", do_comments, "comments that need a reply", read=True)
    c.add_argument("--all", action="store_true", help="also replied and hidden ones")
    c.add_argument("--limit", type=int, default=50)
    add("uploads", do_uploads, "recent uploads and their state", read=True)
    add("query", do_query, "ask the database anything in SQL (it cannot change it)", read=True).add_argument("sql")

    def channel(c, text="@handle, name or ID"):
        c.add_argument("channel", help=text)
        return c

    c = add("brief", do_brief, "everything needed for one task: draft a playbook, find ideas, write a script, or learn from results")
    c.add_argument("kind", choices=["playbook", "ideas", "script", "lessons"])
    c.add_argument("target", help="the channel, or the number of the idea for a script")
    channel(add("playbook", do_playbook, "a channel's playbook", read=True))
    c = channel(add("playbook-save", do_playbook_save, "change fields of a playbook from a JSON file", change=True))
    c.add_argument("file")
    c = add("ideas", do_ideas, "ideas and how far they are", read=True)
    c.add_argument("--channel")
    add("idea", do_idea, "one idea with its script", read=True).add_argument("idea", type=int)
    c = channel(add("idea-add", do_idea_add, "save a new idea in Desk"))
    c.add_argument("--title", required=True)
    c.add_argument("--note")
    c.add_argument("--link", help="the video that showed it works")
    c = add("idea-save", do_idea_save, "save a script or other details of an idea in Desk")
    c.add_argument("idea", type=int)
    for name in ("title", "note", "link"):
        c.add_argument("--" + name)
    c.add_argument("--script-file")
    c.add_argument("--caption-file", help="the description, or the caption on Instagram")
    c.add_argument("--stage", choices=[k for k, _ in work.STAGES])
    c.add_argument("--video", help="ID or link of the finished video")
    c = channel(add("suggest", do_suggest, "suggest a change to a playbook. The user accepts or dismisses it in Desk"))
    c.add_argument("field", choices=list(work.NAMES))
    c.add_argument("--text", required=True)
    c.add_argument("--why", required=True)
    c.add_argument("--instead", help="the line it replaces. Without this, it is added")
    c.add_argument("--videos", nargs="*", help="IDs of the videos that show it")
    channel(add("rivals", do_rivals, "the channels followed for research", read=True))
    c = channel(add("follow", do_follow, "follow other channels for research"))
    c.add_argument("who", nargs="+", help="@handle or link")
    add("unfollow", do_unfollow, "stop following a channel").add_argument("number", type=int, help="its number in: desk rivals")
    c = channel(add("research", do_research, "videos that beat their creator's usual views", read=True))
    g = c.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="look at the followed channels now")
    g.add_argument("--search", metavar="TOPIC", help="search YouTube for a topic. About 100 searches a day are allowed")
    c = add("results", do_results, "what the results say after 48 hours and 7 days", read=True)
    c.add_argument("--channel")
    c = add("backup", do_backup, "save a backup on GitHub now", change=True)
    g = c.add_mutually_exclusive_group()
    g.add_argument("--days", action="store_true", help="list the backups")
    g.add_argument("--restore", metavar="DAY", help="bring one back, such as 2027-01-03")
    add("doctor", do_doctor, "check that everything still works", read=True)
    add("update", do_update, "update Desk. Your own data is not touched")

    c = add("upload", do_upload, "upload a video to YouTube, or post a Reel on Instagram", change=True)
    c.add_argument("file")
    c.add_argument("--channel", required=True, help="@handle or name")
    c.add_argument("--title", default="", help="needed for YouTube. Instagram has only a caption")
    c.add_argument("--description", default="", help="on Instagram this is the caption")
    c.add_argument("--description-file", help="read the description from a text file")
    c.add_argument("--tags", help="separated by commas")
    c.add_argument("--thumbnail")
    c.add_argument("--subtitles", action="append", metavar="FILE:LANGUAGE", help="can be given several times")
    c.add_argument("--kids", choices=["yes", "no"], help="is it made for kids. YouTube needs this")
    c.add_argument("--ai", action="store_true", help="it shows realistic scenes made or changed with AI")
    c.add_argument("--idea", type=int, help="the number of the idea it was made from")
    c.add_argument("--again", action="store_true", help="upload it even though it was uploaded before")
    g = c.add_mutually_exclusive_group()
    g.add_argument("--at", help="go public at this local time, such as 2027-01-03T10:00")
    g.add_argument("--now", action="store_true", help="go public at once. Without --at or --now it stays private")
    add("resume", do_resume, "carry on uploads that were interrupted")
    c = add("edit", do_edit, "change a video's details", change=True)
    c.add_argument("video")
    for name in ("title", "description", "tags"):
        c.add_argument("--" + name)
    c.add_argument("--privacy", choices=["public", "unlisted", "private"])
    c = add("time", do_time, "change when a waiting video goes out", change=True)
    c.add_argument("video")
    c.add_argument("at", help="local time such as 2027-01-03T10:00, or never to keep it private")
    c = add("thumbnail", do_thumbnail, "replace a thumbnail", change=True)
    c.add_argument("video")
    c.add_argument("file")
    c = add("subtitles", do_subtitles, "upload an SRT file", change=True)
    c.add_argument("video")
    c.add_argument("file")
    c.add_argument("language", help="such as hi, en or hi-Latn")
    c = add("reply", do_reply, "reply to a comment", change=True)
    c.add_argument("comment")
    c.add_argument("text")
    add("hide", do_hide, "hide a comment from the video", change=True).add_argument("comment")
    add("show", do_hide, "show a hidden comment again", change=True).add_argument("comment")
    return p


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        args.fn(args)
    except DeskError as e:
        sys.exit(str(e))
    except OSError as e:
        sys.exit(f"{e.strerror or e}: {e.filename or ''}".rstrip(": "))
