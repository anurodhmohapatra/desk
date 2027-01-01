<img src="docs/logo.png" width="96" height="96" alt="Desk logo">

# Desk

A completely free dashboard for your channels. It runs on your own computer, and works with YouTube and Instagram.

Free as in no plans, no trial, no "Pro", and no email in three days asking if everything is okay.

**The catch:** you have to set it up yourself. You will make your own Google key, click through some Google pages and copy a
few links. If you are a developer, you have survived worse. You have probably configured webpack.

**If you want no burden at all,** this is not for you, and that is fine. Many good paid apps will take that burden, along
with some money, every month, until you remember to cancel. No hard feelings.

Still here? Good.

## How it looks

![A 30 second tour of Desk, with made-up channels](docs/demo.gif)

[See all the screens](https://anurodhmohapatra.github.io/desk/). The channels in them are made up.

## Try it first

No Google key, no sign-in, nothing to install except [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git:

```bash
uvx --from git+https://github.com/anurodhmohapatra/desk desk demo
```

It opens the real Desk with two made-up channels. Click anything: nothing goes to YouTube, and the
made-up numbers are thrown away when it stops. Already installed? Run `desk demo`.

## What you get

- All your channels in one place: views, what is growing now, and the moment people leave your video
- Upload, schedule and edit videos, with thumbnails and SRT subtitles
- Read, answer and hide comments. Even that one person who writes the same word eleven times
- Instagram beside them: Reels and posts with their numbers, comments, and posting Reels
- A playbook for each channel: how it sounds, what works, what to never do. You can edit it and undo anything
- An ideas board, from first thought to script to finished video to what you learned
- Research: other channels' videos that did far better than usual, which usually means the idea was good
- Results after 48 hours and 7 days: was it the opening, the middle or the topic?
- A private backup on your own GitHub, one file a day
- A database of your numbers that you, or your AI tool, can ask anything
- Dark mode, because we know who you are

There is no Desk server and no Desk account. Your data goes between Google or Meta and your computer, and to your own private
GitHub repository if you turn the backup on. Once a day Desk looks at one public file on GitHub to see if there is a newer version.
We could not sell your data even if we had a business model.

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git. Then:

```bash
uv tool install git+https://github.com/anurodhmohapatra/desk
```

```bash
desk install
```

If your terminal says it can't find `desk`, run `uv tool update-shell` and open a new terminal.

`desk install` adds the Desk icon, a sync every morning, and the Claude skill if you have Claude Code.

### Or let Claude do it

You don't need to know the terminal for this. If you have Claude Code, which also comes in the Claude desktop app, paste this:

```text
Install Desk on this computer from https://github.com/anurodhmohapatra/desk. Read its README first.
Check that Git and uv are here, and ask me before you install either one.
Ask me if I want the morning sync. If I don't, use: desk install --no-daily
Then run desk open and tell me what to do next. I will do the Google key and the sign-in myself.
```

Claude runs the commands and asks for your OK when it needs one. The Google steps stay yours, because they are about your
account. They happen on web pages, and Desk walks you through them.

### Open it like any other app

Once Desk is installed, you don't need the terminal to open it:

- **Mac:** press Cmd+Space, type "Desk.app" and press Return. Or open it from the Applications folder inside your home folder.
  You can drag it to the Dock from there.
- **Windows:** press the Windows key, type "Desk", and choose the app called Desk. Or find Desk in the list of apps in the Start menu.
- **Linux:** there is no icon yet, so run `desk open`.

### Do I need the morning sync?

No. Desk also syncs when you open it, and every hour while it is open. YouTube keeps your past numbers, so a few missed days
fill themselves in. The morning sync only means fresh numbers are already waiting, and that "Gaining views now" is more exact.

To leave it out, or take it away later:

```bash
desk install --no-daily
```

Without it, open Desk at least once a month. YouTube does not keep the click rate files forever, and Desk has to drop comments
it has not refreshed for 30 days.

### Good to know

Desk opens in a normal browser tab. It stops by itself 30 minutes after you close it, but never during an upload. Then the
old address stops working too, so open Desk from its icon and not from a bookmark.

**Want a separate window?** With Chrome or Edge, Desk can open in a window of its own, without tabs or an address bar. In the
settings menu, top right, press "Add or remove channels", then under "Open Desk in" choose "Separate window". The icon and `desk open`
follow your choice from the next time. Choose "Browser tab" there to go back. Without Chrome or Edge, you always get a tab.

To pick only for one time, use `desk open --window` or `desk open --tab`.

When there is a newer Desk, "Backup and health" in the settings menu has a button for it. To do it yourself, run `uv tool upgrade desk`, then `desk install` again (with `--no-daily` if you left the morning sync out).

## Setup, also known as the price

Open Desk and it walks you through each step, with a button to the right Google page every time.

1. **Get a free key from Google.** One channel is 3 steps. Several channels are 8, because Google wants your personal
   dashboard to have a home page, a privacy policy and terms of service. Desk hands you all three pages, already written.
2. **Sign in to each channel.** Google may warn you that the developer is not verified. The developer is you. Check that the
   page shows your own email, then decide whether you trust yourself.

You do this once. Then it is over, and you can tell people you "configured OAuth".

### Instagram

Press "Connect Instagram" on the channels page. It needs no Google key, so it also works on its own. You need:

- A Business or Creator account on Instagram. Switching is free.
- A Meta business portfolio, also free. You do not need a Facebook Page.
- A small Meta app of your own, which gives you a token to paste into Desk. Desk shows every step.

What is different from YouTube:

- **Planned Reels wait in Desk, not at Instagram.** Desk must be open and the computer awake at that time. If Desk wakes up
  more than an hour late, it posts nothing and tells you.
- Instagram does not show other apps where people stop watching. You get Stayed (past 3 seconds) and the average watch time.
- Captions can only be changed in the Instagram app. Desk posts Reels, not pictures or stories.
- The token can end. Desk tells you, and you make a new one.

## Growing a channel

The loop is: research, idea, script, video, result, better playbook. Desk keeps every step, and Claude does the thinking.

1. **Playbook.** Choose a channel and open Playbook. Copy the request there into Claude Code. It reads your best and newest videos
   and drafts how your channel works. You check it, change it and save it. YouTube and Instagram have separate ones. If they are the same brand,
   link them: each part then has a switch for shared or only here.
2. **Research.** Follow a few channels on your subject. Desk looks once a day for videos with many more views than that creator
   usually gets. Save the good ones as ideas.
3. **Ideas.** Ask Claude for ideas or a script from any idea. It writes in your channel's voice, and you choose the opening first.
4. **Make the video.** Desk does not do this part. When the file is ready, press "Upload this" on the idea.
5. **Results.** After 48 hours and 7 days Desk says what held the video back, compared with your own usual. Claude can suggest
   changes to the playbook. Nothing changes until you accept.

The scores in Research are Desk's own estimate, not YouTube's or Instagram's. Nobody can promise views, including us.

Every save of a playbook, idea or script is kept, so you can always go back.

## Backup

Open "Backup and health" in the settings menu and press "Turn on backup". Desk makes a private repository called `desk-backup` in your own
GitHub account and saves one file there each day, for the last 30 days. If you use GitHub's `gh` program, there is nothing to type.
Otherwise Desk shows you how to make a token.

- In it: numbers, playbooks, ideas, scripts, upload history and comments. Not in it: your sign-ins.
- Desk checks that the repository is still private every time. If it is not, it sends nothing.
- **New computer?** Install Desk, open "Bring back your backup" on the first page, turn it on with the same name, and choose a day.
  Then sign in to each channel again. What was there before is kept once, so this can be undone too.

## Use it from Claude Code

Nothing to copy, nothing to clone. `desk install` already put the skill in `~/.claude/skills`, so it works in every session, in
any folder. Start a new session and ask normal questions:

- "How are my channels doing?"
- "Where do people leave my last Short, and what was I saying?"
- "What should I make next for @you?"
- "Write the script for idea 12"
- "Upload film.mp4 to @you, public on Sunday at 10"

Claude can read freely. For anything that changes your channel, the skill tells it to show you the details and wait for your
yes.

Added Claude Code later? Run `desk skill`. For another AI tool that uses skills, run `desk skill --folder` with the place it
keeps them.

## Commands

`desk --help` lists everything. Reading works at once:

```bash
desk overview
```

Anything that changes YouTube or Instagram first shows what it would do, then stops. Add `--yes` when you mean it:

```bash
desk upload film.mp4 --channel @you --title "My film" --kids no --at 2027-01-03T10:00
```

For a Reel, the description is the caption:

```bash
desk upload reel.mp4 --channel "Your Name on Instagram" --description "My caption" --now
```

## FAQ

**Is it really free?**
Yes. You pay with one setup and a small piece of your patience.

**What is the business model?**
There isn't one. Please don't tell any investors.

**Why do I have to make my own Google key? Other apps don't ask.**
Other apps use their key, their server and your trust. Here the key is yours, so nobody else sits in the middle, and nobody
can switch it off because their startup "is entering an exciting new chapter".

**I am not a developer. Can I use it?**
Yes, if you can follow steps. You don't need to know the terminal either: if you have Claude Code, [let Claude install
it](#or-let-claude-do-it). You still do the Google steps yourself, but those are web pages and buttons.

**Can Desk delete my videos?**
No. Google's permission page says it could, because Google sells that permission as a bundle. Desk has no delete button and no
delete command. You will have to regret your old videos in YouTube Studio.

**Will it upload the same video twice?**
Not by accident. It recognises the exact file and stops you. If you insist, it lets you. It is a dashboard, not your mother.

**My internet died in the middle of an upload.**
It carries on from where it stopped. Open Desk again, or run `desk resume`.

**Why are my numbers two days old?**
YouTube takes two to three days to finish counting. Views are live. Refreshing faster does not help. We tried.

**Will it make my channel grow?**
It can't promise that, and neither can anyone else. It shows you where people got bored, what works for others, and helps you
write the next one. Making it is still up to you.

**Does it do LinkedIn?**
Not yet. It does [Instagram](#instagram). The name is "Desk" and not "YouTube Something" so we could keep that option open without an awkward rebrand.

**Does it work on Windows?**
The code is written, but nobody has tried it on a real Windows computer yet. You could be the first. Think of the glory.

**Something broke.**
Open an issue and say what you did, what you expected and what happened. "It doesn't work" is a feeling, not a bug report.

## The serious part

| What | Where it is kept |
|---|---|
| Key, sign-ins and Instagram token | Keychain on Mac, Credential Manager on Windows, the system keyring on Linux |
| Numbers, comments, upload history, playbooks, ideas | `~/Library/Application Support/Desk` on Mac, `%LOCALAPPDATA%\Desk` on Windows |

- Desk answers only to your own computer. Other websites and other devices can't use it.
- `desk uninstall` takes away the icon, the daily sync and the skill. Removing a channel in Desk deletes its data and sign-in, but keeps the
  playbook and ideas you wrote. Backups on GitHub keep the old data for up to 30 days.
- YouTube allows 100 uploads and 10,000 units of other work a day for each key. A sync uses few of them. Adding or replacing
  subtitles uses about 450.

## Working on Desk

```bash
git clone https://github.com/anurodhmohapatra/desk
```

```bash
cd desk
```

```bash
uv run pytest -n auto
```

The tests use a stand-in YouTube, Instagram and GitHub on your computer (`tests/fake_*.py`), so no real channel is harmed.

Desk uses YouTube API Services. It is not made or endorsed by YouTube, Google, Instagram or Meta. Parts of the writing guides come from [youtube-agent-skill](desk/guides/CREDITS.md). [MIT license](LICENSE): do what you like
with it, and if it breaks, you may keep both pieces.
