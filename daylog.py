#!/usr/bin/env python3
"""Daily work log from browser history + git commits.

Usage: daylog.py YYYY-MM-DD [--repos DIR ...] [--author "NAME,EMAIL,..."] [--full]
"""
import argparse, glob, os, re, shutil, sqlite3, subprocess, tempfile
from datetime import datetime, timedelta, timezone

BROWSERS = ["~/.config/BraveSoftware/Brave-Browser", "~/.config/google-chrome", "~/.config/chromium"]
EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
TICKET = re.compile(r"\b([A-Z]{2,6}-\d+)\b")
NOISE = re.compile(r"google\.com/search|media-cdn|^blob:|/key/[0-9a-f]{20,}$")

ap = argparse.ArgumentParser()
ap.add_argument("date")
ap.add_argument("--repos", nargs="*", default=["."])
ap.add_argument("--author", default=None, help="git author(s), comma-separated names/emails; * = everyone (default: git config user.name)")
ap.add_argument("--no-claude", action="store_true", help="skip Claude Code sessions")
ap.add_argument("--full", action="store_true", help="show every page, not deduped by path")
a = ap.parse_args()

day = datetime.strptime(a.date, "%Y-%m-%d").astimezone()  # local midnight, local tz
start, end = day, day + timedelta(days=1)
us = lambda d: int((d - EPOCH).total_seconds() * 1e6)

# ---- browser history ----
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

# ---- Claude Code sessions (local ~/.claude/projects/*/*.jsonl only: no network, no API, no tokens) ----
CAP, GAP = timedelta(minutes=10), timedelta(minutes=45)
NONWORK = re.compile(r"youtube\.com|irctc|linkedin\.com|vysetv|netflix|instagram|facebook\.com|whatsapp", re.I)
import json
found = []  # (first, last, active, project, title, prompts, task)
if not a.no_claude:
    for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")):
        if datetime.fromtimestamp(os.path.getmtime(f)).astimezone() < start:
            continue  # untouched since before that day
        stamps, prompts, title = [], [], ""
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
            c = (o.get("message") or {}).get("content")
            if o["type"] == "user" and not o.get("isMeta") and isinstance(c, str) and not c.lstrip().startswith(("<", "This session is being continued")):
                prompts.append((t, " ".join(c.split())))
        if stamps:
            stamps.sort()
            act = sum((min(y - x, CAP) for x, y in zip(stamps, stamps[1:])), timedelta())
            proj = os.path.basename(os.path.dirname(f)).replace("-var-www-html-", "").lstrip("-")
            m = TICKET.search(title) or TICKET.search(" ".join(p for _, p in prompts))
            task = "Non-work / personal" if NONWORK.search(proj) else m.group(1) if m else f"Claude: {proj}"
            found.append((stamps[0], stamps[-1], act, proj, title, prompts, task, stamps))
found.sort(key=lambda x: x[0])

# ---- estimated time per task: browser visits + Claude messages on ONE timeline ----
# Each event owns the time until the next event (of either kind), capped at CAP, so time
# when you used both at once is counted once. A ticket seen on a Jira/Bitbucket page is the
# "current task" for following browser pages until a >GAP idle break. Teams/meetings are not
# in either source, so they show as gaps.
events = [(EPOCH + timedelta(microseconds=t), "b", (title or "", url)) for t, title, url in rows]
events += [(t, "c", fl[6]) for fl in found for t in fl[7]]
events.sort(key=lambda e: e[0])
spent, names, cur, prev_b = {}, {}, "No ticket context", None
for fl in found:
    names.setdefault(fl[6], fl[4][:55])
for i, (now, kind, p) in enumerate(events):
    if kind == "c":
        task = p
    else:
        title, url = p
        if prev_b and now - prev_b > GAP:
            cur = "No ticket context"
        prev_b = now
        if NONWORK.search(url):
            task = "Non-work / personal"
        else:
            task = cur
            if re.search(r"atlassian\.net|bitbucket\.org", url):
                m = TICKET.search(url) or TICKET.search(title)
                if m:
                    task = cur = m.group(1)
                    if "atlassian.net" in url or task not in names:
                        names[task] = re.sub(r"^\[[A-Z]+-\d+\]\s*", "", title)[:55]
    nxt = events[i + 1][0] if i + 1 < len(events) else now
    s = spent.setdefault(task, {"b": timedelta(), "c": timedelta()})
    s[kind] += min(nxt - now, CAP)
tot = sum((s["b"] + s["c"] for s in spent.values()), timedelta())
fmt = lambda d: f"{int(d.total_seconds() // 3600)}h {int(d.total_seconds() % 3600 // 60):02d}m"
print(f"=== TIME BY TASK (browser + Claude, estimated) - total {fmt(tot)} ===")
mx = max((s["b"] + s["c"] for s in spent.values()), default=timedelta(1))
for k, s in sorted(spent.items(), key=lambda kv: -(kv[1]["b"] + kv[1]["c"])):
    v = s["b"] + s["c"]
    if v >= timedelta(minutes=1):
        bar = "█" * max(1, round(20 * v / mx))
        src = f"web {fmt(s['b'])} + claude {fmt(s['c'])}" if s["c"] and s["b"] else ("claude" if s["c"] else "web")
        print(f"{fmt(v):>7}  {k:<24} {bar:<20} {src:<28} {names.get(k, '')}")
print("(Teams meetings and offline work are in neither source, so they show as gaps.)\n")

print(f"=== BROWSER {a.date} ({len(rows)} visits) ===")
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
    for first, lastt, act, proj, title, prompts, task, _ in found:
        print(f"{first:%H:%M}-{lastt:%H:%M}  {fmt(act):>7} active  [{proj}]  {title[:70]}")
        for t, p in prompts[:5]:
            print(f"      {t:%H:%M}  {p[:110]}")
        if len(prompts) > 5:
            print(f"      ... +{len(prompts) - 5} more prompts")
    if not found:
        print("(none)")

# ---- git commits ----
# --author may hold several names/emails, comma-separated (any match counts); "*" = everyone.
def git(r, *args):
    return subprocess.run(["git", "-C", r, *args], capture_output=True, text=True)
authors = [x.strip() for x in (a.author or git(".", "config", "user.name").stdout.strip()).split(",") if x.strip()]
everyone = "*" in authors or not authors
print(f"\n=== GIT COMMITS (author: {'everyone' if everyone else ', '.join(authors)}) ===")
if not a.repos:
    print("No repo selected. Tick one or more repos in the list.")
when = [f"--since={start:%Y-%m-%d %H:%M:%S}", f"--until={end:%Y-%m-%d %H:%M:%S}"]
for r in a.repos:
    print(f"[{r}]")
    if git(r, "rev-parse", "--git-dir").returncode:
        print("  not a git repo (or git is not installed)")
        continue
    flt = [] if everyone else [f"--author={x}" for x in authors]  # repeated --author = OR
    out = git(r, "log", "--all", "-i", *when, *flt, "--format=%ad %h %s", "--date=format:%H:%M").stdout.strip()
    if out:
        print(out)
        continue
    print("  (none)")
    seen = git(r, "log", "--all", *when, "--format=%an <%ae>").stdout.split("\n")
    seen = sorted({x for x in seen if x})
    if seen:  # commits exist that day, just by someone else: say who
        print("  commits that day exist from: " + "; ".join(seen))
        print("  -> put one of these names or emails in the Author field")
