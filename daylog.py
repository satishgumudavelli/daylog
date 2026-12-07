#!/usr/bin/env python3
"""Daily work log from browser history, Claude Code sessions, Teams meetings and git commits.

Usage: daylog.py YYYY-MM-DD [--repos DIR ...] [--author "NAME,EMAIL,..."] [--me "Teams name"] [--full]
Everything is read from local files. No network, no API, no Claude tokens.
"""
import argparse, glob, io, json, os, re, shutil, sqlite3, subprocess, sys, tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

BROWSERS = ["~/.config/BraveSoftware/Brave-Browser", "~/.config/google-chrome", "~/.config/chromium"]
EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
TICKET = re.compile(r"\b([A-Z]{2,6}-\d+)\b")
NOISE = re.compile(r"google\.com/search|media-cdn|^blob:|/key/[0-9a-f]{20,}$")
CFG = os.environ.get("DAYLOG_CFG") or os.path.expanduser("~/.config/daylog.json")
CAP, GAP, ANCHOR = timedelta(minutes=10), timedelta(minutes=45), timedelta(minutes=90)
NONWORK = re.compile(r"youtube\.com|irctc|linkedin\.com|vysetv|netflix|instagram|facebook\.com|whatsapp", re.I)
NOCTX = "No ticket context"
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
fmt = lambda d: f"{int(d.total_seconds() // 3600)}h {int(d.total_seconds() % 3600 // 60):02d}m"

ap = argparse.ArgumentParser()
ap.add_argument("date")
ap.add_argument("--repos", nargs="*", default=["."])
ap.add_argument("--author", default=None, help="git author(s), comma-separated names/emails; * = everyone (default: git config user.name)")
ap.add_argument("--me", default=None, help="your name as shown in Teams, to find your meetings (default: derived from author)")
ap.add_argument("--no-claude", action="store_true", help="skip Claude Code sessions")
ap.add_argument("--no-teams", action="store_true", help="skip Teams meetings")
ap.add_argument("--merges", action="store_true", help="also list merge commits (default: hidden)")
ap.add_argument("--gui", action="store_true", help="tab-separated time table (used by the window)")
ap.add_argument("--full", action="store_true", help="show every page, not deduped by path")
ap.add_argument("--sessions-json", action="store_true", help="print the day's Claude sessions as JSON (for the GUI) and exit")
a = ap.parse_args()
sys.stdout = io.StringIO()  # sections are printed in display order at the end

try:
    cfg = json.load(open(CFG))
except (OSError, ValueError):
    cfg = {}

day = datetime.strptime(a.date, "%Y-%m-%d").astimezone()  # local midnight, local tz
start, end = day, day + timedelta(days=1)
us = lambda d: int((d - EPOCH).total_seconds() * 1e6)

# ---------------- browser history ----------------
rows = []
tmp = tempfile.mkdtemp()
for b in BROWSERS:
    for h in glob.glob(os.path.join(os.path.expanduser(b), "*", "History")):
        cp = os.path.join(tmp, str(len(rows)) + ".db")
        shutil.copy(h, cp)  # live DB is locked while browser runs
        c = sqlite3.connect(cp)
        rows += c.execute(
            "select v.visit_time,u.title,u.url from visits v join urls u on u.id=v.url "
            "where v.visit_time between ? and ? order by v.visit_time", (us(start), us(end))).fetchall()
shutil.rmtree(tmp)
rows.sort()

# ---------------- git commits (collected now: they also anchor tasks in time) ----------------
def git(r, *args):
    return subprocess.run(["git", "-C", r, *args], capture_output=True, text=True)

authors = [x.strip() for x in (a.author or git(".", "config", "user.name").stdout.strip()).split(",") if x.strip()]
everyone = "*" in authors or not authors
when = [f"--since={start:%Y-%m-%d %H:%M:%S}", f"--until={end:%Y-%m-%d %H:%M:%S}"]
git_out, commits, seen_hash = [], [], set()  # commits: (time, ticket, repo-name, hash, subject)
for r in a.repos:
    git_out.append(f"[{r}]")
    if git(r, "rev-parse", "--git-dir").returncode:
        git_out.append("  not a git repo (or git is not installed)")
        continue
    flt = [] if everyone else [f"--author={x}" for x in authors]  # repeated --author = OR
    log = git(r, "log", "--all", "-i", *([] if a.merges else ["--no-merges"]), *when, *flt, "--format=%aI\t%h\t%s").stdout.strip()
    if log:
        for line in log.splitlines():
            ts, h, subj = line.split("\t", 2)
            t = datetime.fromisoformat(ts).astimezone()
            git_out.append(f"{t:%H:%M} {h} {subj}")
            m = TICKET.search(subj)
            if m and h not in seen_hash:
                seen_hash.add(h)
                commits.append((t, m.group(1), os.path.basename(os.path.abspath(r)), h, subj))
        continue
    git_out.append("  (none)")
    who = sorted({x for x in git(r, "log", "--all", "--no-merges", *when, "--format=%an <%ae>").stdout.split("\n") if x})
    if who:  # commits exist that day, just by someone else: say who
        git_out.append("  commits that day exist from: " + "; ".join(who))
        git_out.append("  -> put one of these names or emails in the Author field")
commits.sort()
ncommits = {}
for _, k, *_ in commits:
    ncommits[k] = ncommits.get(k, 0) + 1

# ---------------- Claude Code sessions (local ~/.claude/projects/*/*.jsonl only) ----------------
def parse_override(text):
    """'AD-32' or '09:20 AD-32, 14:00 PRIM-5841' -> [(minutes-from-midnight, task)] sorted."""
    rules = []
    for item in (text or "").split(","):
        m = re.match(r"\s*(?:(\d{1,2}):(\d{2})\s+)?(\S.*?)\s*$", item)
        if m:
            rules.append((int(m.group(1) or 0) * 60 + int(m.group(2) or 0), m.group(3)))
    return sorted(rules)

found = []  # dicts: id, proj, title, first, last, active, prompts, stamps, task_at
if not a.no_claude:
    for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")):
        if datetime.fromtimestamp(os.path.getmtime(f)).astimezone() < start:
            continue  # untouched since before that day
        stamps, prompts, title, branches = [], [], "", []
        for line in open(f, errors="ignore"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get("type") == "ai-title":
                title = o.get("aiTitle") or o.get("title") or title
            ts = o.get("timestamp")
            if not ts or o.get("type") not in ("user", "assistant"):
                continue
            t = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
            if not start <= t < end:
                continue
            stamps.append(t)
            b = o.get("gitBranch")
            if b and b != "HEAD" and b not in branches:
                branches.append(b)
            c = (o.get("message") or {}).get("content")
            if o["type"] == "user" and not o.get("isMeta") and isinstance(c, str) and not c.lstrip().startswith(("<", "This session is being continued")):
                prompts.append((t, " ".join(c.split())))
        if not stamps:
            continue
        stamps.sort()
        sid = os.path.splitext(os.path.basename(f))[0]
        proj = os.path.basename(os.path.dirname(f)).replace("-var-www-html-", "").lstrip("-")
        m = TICKET.search(title) or next((TICKET.search(p) for _, p in prompts if TICKET.search(p)), None)
        base = "Non-work / personal" if NONWORK.search(proj) else m.group(1) if m else f"Claude: {proj}"
        mentions = [(t, TICKET.search(p).group(1)) for t, p in prompts if TICKET.search(p)]  # task follows the latest ticket you typed
        rules = parse_override((cfg.get("overrides") or {}).get(sid))

        def task_at(t, base=base, mentions=mentions, rules=rules):
            mins = t.hour * 60 + t.minute
            hit = [tk for m0, tk in rules if m0 <= mins]
            if hit:
                return hit[-1]
            if not base.startswith("Claude:") and base != "Non-work / personal":
                cur = base
                for mt, tk in mentions:
                    if mt <= t:
                        cur = tk
                return cur
            return base

        act = sum((min(y - x, CAP) for x, y in zip(stamps, stamps[1:])), timedelta())
        found.append({"id": sid, "proj": proj, "title": title, "first": stamps[0], "last": stamps[-1], "active": act,
                      "prompts": prompts, "stamps": stamps, "branch": ", ".join(branches), "task_at": task_at, "auto": base})
found.sort(key=lambda s: s["first"])

if a.sessions_json:
    sys.stdout = sys.__stdout__
    print(json.dumps([{"id": s["id"], "proj": s["proj"], "title": s["title"], "first": f"{s['first']:%H:%M}",
                       "last": f"{s['last']:%H:%M}", "auto": s["auto"], "branch": s["branch"],
                       "override": (cfg.get("overrides") or {}).get(s["id"], "")} for s in found]))
    sys.exit(0)

# ---------------- Teams meetings (Teams for Linux data, read-only) ----------------
meets = []
if not a.no_teams:
    me = a.me or next((x for x in authors if x != "*"), "") or git(".", "config", "user.name").stdout.strip()
    tokens = [x for x in re.split(r"[ ._\-]+", me.split("@")[0].lower()) if len(x) >= 3]
    try:
        import teams_calendar
        meets = teams_calendar.meetings(start, end, tokens)
    except Exception as e:  # missing Teams data or format change must not break the report
        print(f"=== MEETINGS (Teams for Linux) ===\n(could not read Teams data: {e})\n")
merged = []  # meetings you attended, overlaps removed so time is not counted twice
for m in meets:
    s0 = max(m["start"], merged[-1][1]) if merged else m["start"]
    if m["end"] > s0:
        merged.append((s0, m["end"], m["title"]))

# ---------------- time per task: browser + Claude + meetings on ONE timeline ----------------
# Each event owns the time until the next event (browser or Claude), capped at CAP, minus time
# you were in a meeting (counted as the meeting). A ticket seen on a Jira/Bitbucket page is the
# "current task" for following browser pages until a >GAP idle break. Events with no ticket are
# given the ticket of a commit made within ANCHOR after them (Claude: only in that commit's repo).
events = [[EPOCH + timedelta(microseconds=t), "b", (title or "", url), None, ""] for t, title, url in rows]
for s in found:
    events += [[t, "c", s["task_at"](t), None, s["proj"]] for t in s["stamps"]]
events.sort(key=lambda e: e[0])
names, cur, prev_b = {}, NOCTX, None
for s in found:
    names.setdefault(s["auto"], s["title"][:55])
for e in events:
    now, kind, p = e[0], e[1], e[2]
    if kind == "c":
        e[3] = p
        continue
    title, url = p
    if prev_b and now - prev_b > GAP:
        cur = NOCTX
    prev_b = now
    if NONWORK.search(url):
        e[3] = "Non-work / personal"
        continue
    e[3] = cur
    if re.search(r"atlassian\.net|bitbucket\.org", url):
        m = TICKET.search(url) or TICKET.search(title)
        if m:
            e[3] = cur = m.group(1)
            if "atlassian.net" in url or e[3] not in names:
                names[e[3]] = re.sub(r"^\[[A-Z]+-\d+\]\s*", "", title)[:55]
anchored = 0
for e in events:  # commit anchors
    if e[3] == NOCTX or e[3].startswith("Claude: "):
        for ct, ck, repo, _h, _s in commits:
            if e[0] < ct <= e[0] + ANCHOR and (e[1] == "b" or norm(repo) in norm(e[4]) or norm(e[4]) in norm(repo)):
                e[3] = ck
                anchored += 1
                break

def in_meeting(t0, t1):
    return sum((max(timedelta(), min(t1, me_) - max(t0, ms_)) for ms_, me_, _ in merged), timedelta())

spent = {}
add = lambda task, kind, d: spent.setdefault(task, {"b": timedelta(), "c": timedelta(), "m": timedelta()}).__setitem__(kind, spent[task][kind] + d)
for i, (now, kind, _p, task, _pr) in enumerate(events):
    nxt = events[i + 1][0] if i + 1 < len(events) else now
    seg = min(nxt - now, CAP)
    add(task, kind, max(timedelta(), seg - in_meeting(now, now + seg)))
for ms_, me_, title in merged:
    k = TICKET.search(title)
    add(k.group(1) if k else f"Meeting: {title[:40]}" if title != "Teams call" else f"Meeting: unnamed call {ms_:%H:%M}", "m", me_ - ms_)
tot = sum((sum(s.values(), timedelta()) for s in spent.values()), timedelta())
print(f"=== TIME BY TASK (browser + Claude + meetings, estimated) - total {fmt(tot)} ===")
mx = max((sum(s.values(), timedelta()) for s in spent.values()), default=timedelta(1))
for k, s in sorted(spent.items(), key=lambda kv: -sum(kv[1].values(), timedelta())):
    v = sum(s.values(), timedelta())
    if v < timedelta(minutes=1):
        continue
    bar = "█" * max(1, round(20 * v / mx))
    src = " + ".join(f"{n} {fmt(s[x])}" for n, x in (("web", "b"), ("claude", "c"), ("meeting", "m")) if s[x] >= timedelta(minutes=1))
    if ncommits.get(k):
        src += f" · {ncommits[k]} commit{'s' if ncommits[k] > 1 else ''}"
    if a.gui:
        print("\t".join((fmt(v), (k if len(k) <= 32 else k[:31] + "…"), str(len(bar)), src, names.get(k, ""))))
    else:
        print(f"{fmt(v):>7}  {k:<24} {bar:<20} {src:<44} {names.get(k, '')}")
print("(Meetings come from Teams call records. Events with no ticket take the ticket of a nearby commit when one exists. Offline work is not counted.)\n")

# ---------------- meetings section ----------------
if not a.no_teams and meets:
    print(f"=== MEETINGS (from Teams for Linux data, {fmt(sum((e - s for s, e, _ in merged), timedelta()))}) ===")
    for m in meets:
        print(f"{m['start']:%H:%M}-{m['end']:%H:%M}  {fmt(m['end'] - m['start']):>7}  {m['title'][:60]}  ({m['people']} people)")
    print()

# ---------------- git section ----------------
print(f"=== GIT COMMITS (author: {'everyone' if everyone else ', '.join(authors)}) ===")
if not a.repos:
    print("No repo selected. Tick one or more repos in the list.")
print("\n".join(git_out))

# ---------------- browser + tickets ----------------
print(f"\n=== BROWSER {a.date} ({len(rows)} visits) ===")
seen, tickets, last = set(), {}, None
for t, title, url in rows:
    key = url if a.full else re.sub(r"[?#].*", "", url)
    if re.search(r"atlassian\.net|bitbucket\.org", url):  # avoids false hits like UTF-8, RTA-2
        for k in TICKET.findall((title or "") + " " + url):
            tickets.setdefault(k, (title or "")[:60])
    if key in seen or NOISE.search(key):
        continue
    seen.add(key)
    ts = (EPOCH + timedelta(microseconds=t)).astimezone()
    if last and ts - last > timedelta(minutes=45):
        print(f"      ---- gap {last:%H:%M} -> {ts:%H:%M} ----")
    last = ts
    print(f"{ts:%H:%M} {(title or '')[:45]:45} | {key[:90]}")

print("\n=== TICKETS TOUCHED ===")
for k in sorted(tickets, key=lambda x: (x.split('-')[0], int(x.split('-')[1]))):
    print(f"{k}  {tickets[k]}")

if not a.no_claude:
    print("\n=== CLAUDE CODE SESSIONS (read from local files; uses no tokens) ===")
    for s in found:
        print(f"{s['first']:%H:%M}-{s['last']:%H:%M}  {fmt(s['active']):>7} active  [{s['proj']}{' @ ' + s['branch'] if s['branch'] else ''}]  {s['title'][:70]}")
        for t, p in s["prompts"][:5]:
            print(f"      {t:%H:%M}  {p[:110]}")
        if len(s["prompts"]) > 5:
            print(f"      ... +{len(s['prompts']) - 5} more prompts")
    if not found:
        print("(none)")

# ---------------- print sections in display order ----------------
text, sys.stdout = sys.stdout.getvalue(), sys.__stdout__
parts = re.split(r"(?m)^(?==== )", text)
ORDER = ["TIME BY TASK", "GIT COMMITS", "MEETINGS", "TICKETS", "CLAUDE", "BROWSER"]
rank = lambda p: next((i for i, k in enumerate(ORDER) if p.startswith("=== " + k)), 9)
print("\n".join(p.rstrip("\n") + "\n" for p in sorted((p for p in parts if p.strip()), key=rank)))
