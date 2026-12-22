#!/usr/bin/env python3
"""Daily work log from browser history, Claude Code / Cursor / Copilot sessions, Teams meetings and git commits.

Usage: daylog.py YYYY-MM-DD [--repos DIR ...] [--author "NAME,EMAIL,..."] [--me "Teams name"] [--full]
Everything is read from local files. No network, no API, no Claude tokens.
"""
import argparse, glob, io, json, os, re, subprocess, sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S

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
ap.add_argument("--no-chats", action="store_true", help="skip Cursor and Copilot chats")
ap.add_argument("--no-editor", action="store_true", help="skip Cursor/VS Code activity")
ap.add_argument("--no-shell", action="store_true", help="skip terminal history")
ap.add_argument("--no-teams", action="store_true", help="skip Teams meetings")
ap.add_argument("--merges", action="store_true", help="also list merge commits (default: hidden)")
ap.add_argument("--gui", action="store_true", help="tab-separated time table (used by the window)")
ap.add_argument("--full", action="store_true", help="show every page, not deduped by path")
ap.add_argument("--sites-json", action="store_true", help="print the day's sites as JSON (for the GUI) and exit")
ap.add_argument("--sessions-json", action="store_true", help="print the day's AI sessions as JSON (for the GUI) and exit")
ap.add_argument("--detail", help="print the websites, Claude work, commits etc. behind one time-table row (for the GUI) and exit")
a = ap.parse_args()
sys.stdout = io.StringIO()  # sections are printed in display order at the end

try:
    cfg = json.load(open(CFG))
except (OSError, ValueError):
    cfg = {}

day = datetime.strptime(a.date, "%Y-%m-%d").astimezone()  # local midnight, local tz
start, end = day, day + timedelta(days=1)
us = lambda d: int((d - EPOCH).total_seconds() * 1e6)

# ---------------- browser history (+ downloads) ----------------
rows, downloads = S.read_history(start, end)
vis = [(S.wk(t), title or "", url) for t, title, url in rows]  # same visits with real datetimes

def is_nonwork(url):
    d = S.domain(url)
    hit = lambda lst: any(d == x or d.endswith("." + x) for x in lst)
    if hit(cfg.get("work_domains", [])):
        return False
    return hit(cfg.get("nonwork_domains", [])) or bool(NONWORK.search(url))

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

utc_days = {x.astimezone(timezone.utc).strftime("%Y-%m-%d") for x in (start, end - timedelta(seconds=1))}
d1, d2 = (x.encode() for x in (sorted(utc_days) * 2 if len(utc_days) == 1 else sorted(utc_days)))
raw, found = [], []  # found dicts: id, tool, proj, title, first, last, active, prompts, stamps, task_at
if not a.no_claude:
    for f in glob.glob(os.path.expanduser("~/.claude/projects/*/*.jsonl")):
        if datetime.fromtimestamp(os.path.getmtime(f)).astimezone() < start:
            continue  # untouched since before that day
        stamps, prompts, title, branches = [], [], "", []
        for line in open(f, "rb"):
            if d1 not in line and d2 not in line and b'"ai-title"' not in line:
                continue  # cheap pre-filter: skip decoding/parsing lines from other days (stamps are UTC)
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
        sid = os.path.splitext(os.path.basename(f))[0]
        proj = os.path.basename(os.path.dirname(f)).replace("-var-www-html-", "").lstrip("-")
        raw.append({"id": sid, "tool": "Claude", "proj": proj, "title": title, "branch": ", ".join(branches),
                    "stamps": sorted(stamps), "prompts": prompts})
for reader in () if a.no_chats else (S.cursor_chats, S.copilot_chats):
    try:
        raw += reader(start, end)
    except Exception as e:  # locked database or changed format must not break the report
        print(f"=== AI CHATS ===\n(could not read {reader.__name__}: {e})\n")

for c in raw:  # every AI session, whatever the tool, gets its task the same way
    sid, proj, title, stamps, prompts = c["id"], c["proj"], c["title"], c["stamps"], c["prompts"]
    m = TICKET.search(title) or next((TICKET.search(p) for _, p in prompts if TICKET.search(p)), None) or (TICKET.search(c["branch"]) if c["tool"] != "Claude" else None)
    own = f"{c['tool']}: {proj}"  # fallback key when no ticket is mentioned
    base = "Non-work / personal" if NONWORK.search(proj) else m.group(1) if m else own
    mentions = [(t, TICKET.search(p).group(1)) for t, p in prompts if TICKET.search(p)]  # task follows the latest ticket you typed
    rules = parse_override((cfg.get("overrides") or {}).get(sid))

    def task_at(t, base=base, own=own, mentions=mentions, rules=rules):
        mins = t.hour * 60 + t.minute
        hit = [tk for m0, tk in rules if m0 <= mins]
        if hit:
            return hit[-1]
        if base not in (own, "Non-work / personal"):
            cur = base
            for mt, tk in mentions:
                if mt <= t:
                    cur = tk
            return cur
        return base

    act = sum((min(y - x, CAP) for x, y in zip(stamps, stamps[1:])), timedelta())
    found.append({**c, "first": stamps[0], "last": stamps[-1], "active": act, "task_at": task_at, "auto": base})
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

# ---------------- other local sources: editor saves, terminal history, PC power state ----------------
ed_ev = [] if a.no_editor else S.editor_events(start, end)
sh_ev = [] if a.no_shell else S.shell_events(start, end)
pc_on, pc_sleep = S.pc_state(start, end)
cover = lambda t0, t1, ivs: sum((max(timedelta(), min(t1, y) - max(t0, x)) for x, y, *_ in ivs), timedelta())

def trow(v, name, mxv, src="", title=""):  # one table row: tab-separated for the window, aligned text otherwise
    n = max(1, round(20 * v / mxv)) if mxv else 1
    if a.gui:
        print("\t".join((fmt(v), name if len(name) <= 32 else name[:31] + "…", str(n), src, title, name)))  # last field: full task key (name above may be cut)
    else:
        print(f"{fmt(v):>7}  {name:<24} {'█' * n:<20} {src:<44} {title}")

# ---------------- time per task: browser + Claude + meetings + editor + terminal on ONE timeline ----------------
# Each event owns the time until the next event (any source), capped at CAP, minus time you were in a
# meeting (counted as the meeting) or the PC was asleep. A ticket seen on a Jira/Bitbucket page is the
# "current task" for following browser pages until a >GAP idle break; editor saves and terminal commands
# join the task of the nearest earlier browser/Claude event. Events still without a ticket are given the
# ticket of a commit made within ANCHOR after them (Claude/editor: only in that commit's repo).
events = [[S.wk(t), "b", (title or "", url), None, ""] for t, title, url in rows]
for s in found:
    events += [[t, "c", s["task_at"](t), None, s["proj"], t2, s] for t, t2 in zip(s["stamps"], s["stamps"][1:] + [None])]  # [5] = next stamp of the same session, [6] = session
events += [[t, "e", path, None, S.project_of(path)] for t, path, _ in ed_ev]
events += [[t, "s", S.redact(cmd), None, ""] for t, cmd in sh_ev]
events.sort(key=lambda e: e[0])
names, cur, prev_b, carry, carry_t = {}, NOCTX, None, NOCTX, None
NW = "Non-work / personal"
for s in found:
    names.setdefault(s["auto"], s["title"][:55])
for e in events:
    now, kind, p = e[0], e[1], e[2]
    if kind == "c":
        e[3] = p
    elif kind in ("s", "e"):
        e[3] = carry if carry_t and now - carry_t <= GAP else NOCTX
    else:
        title, url = p
        if prev_b and now - prev_b > GAP:
            cur = NOCTX
        prev_b = now
        if is_nonwork(url):
            e[3] = NW
        else:
            e[3] = cur
            if re.search(r"atlassian\.net|bitbucket\.org", url):
                m = TICKET.search(url) or TICKET.search(title)
                if m:
                    e[3] = cur = m.group(1)
                    if "atlassian.net" in url or e[3] not in names:
                        names[e[3]] = re.sub(r"^\[[A-Z]+-\d+\]\s*", "", title)[:55]
    if kind in ("b", "c") and e[3] != NW:
        carry, carry_t = e[3], now
anchored = 0
for e in events:  # commit anchors
    if e[3] == NOCTX or e[3].startswith(("Claude: ", "Cursor: ", "Copilot: ")):
        for ct, ck, repo, _h, _s in commits:
            if e[0] < ct <= e[0] + ANCHOR and (e[1] in ("b", "s") or norm(repo) in norm(e[4]) or norm(e[4]) in norm(repo)):
                e[3] = ck
                anchored += 1
                break

def on_end(t):
    return next((y for x, y in pc_on if x <= t < y), None)

spent, site_t, site_n, site_gt, group_t, group_n = {}, {}, {}, {}, {}, {}
TMAP = (cfg.get("task_map") or {}).get(a.date, {})  # GUI right-click: count one ticket's time under another, per day
add = lambda task, kind, d: (lambda task: spent.setdefault(task, {k: timedelta() for k in "bcmse"}).__setitem__(kind, spent[task][kind] + d))(TMAP.get(task, task))
picked = []  # events behind the --detail row
# Sources add up independently: a Claude session owns its own active time (its next prompt/reply, capped),
# even while a meeting runs; web/editor/shell share one timeline and are reduced by Claude and meeting time.
def share(segs):  # [(start, end)] -> what each gets when time they overlap is split equally
    got = [timedelta() for _ in segs]
    live = [(i, x, y) for i, (x, y) in enumerate(segs) if y > x]
    on, prev = set(), None
    for t, k, i in sorted([(x, 1, i) for i, x, _ in live] + [(y, -1, i) for i, _, y in live]):
        if on and t > prev:
            d = (t - prev - cover(prev, t, pc_sleep)) / len(on)
            for j in on:
                got[j] += d
        prev = t
        on.add(i) if k > 0 else on.discard(i)
    return got

def meet_key(x, title):
    k = TICKET.search(title)
    return k.group(1) if k else f"Meeting: {title[:40]}" if title != "Teams call" else f"Meeting: unnamed call {x:%H:%M}"

actual = {}  # task -> Claude / meeting time before any splitting or scaling, shown next to the counted share
def note(task, kind, d):
    a_ = actual.setdefault(TMAP.get(task, task), {"c": timedelta(), "m": timedelta()})
    a_[kind] += d

c_ix = [j for j, e in enumerate(events) if e[1] == "c"]
c_seg, c_raw = [], {}
for j in c_ix:
    now, nxt = events[j][0], events[j][5]
    seg = min(nxt - now, CAP) if nxt else timedelta()
    lim = on_end(now)
    if lim:
        seg = min(seg, max(timedelta(), lim - now))  # nothing counts after the PC shut down
    c_seg.append((now, now + seg))
    c_raw[j] = max(timedelta(), seg - cover(now, now + seg, pc_sleep))
    note(events[j][3], "c", c_raw[j])
c_share = dict(zip(c_ix, share(c_seg)))  # sessions running at the same time split those minutes
cl = []  # union of Claude time, so web/editor/shell do not count it again
for x, y in sorted(c_seg):
    if cl and x <= cl[-1][1]:
        cl[-1] = (cl[-1][0], max(cl[-1][1], y))
    else:
        cl.append((x, y))
nxt_other, last_o = {}, None
for i in range(len(events) - 1, -1, -1):
    if events[i][1] != "c":
        nxt_other[i], last_o = last_o, events[i][0]
for i in range(len(events)):
    now, kind, _p, task, _pr, *rest = events[i]
    if kind == "c":
        d = c_share[i]
    else:
        nxt = nxt_other[i]
        seg = min(nxt - now, CAP) if nxt else timedelta()
        lim = on_end(now)
        if lim:
            seg = min(seg, max(timedelta(), lim - now))
        d = max(timedelta(), seg - cover(now, now + seg, merged) - cover(now, now + seg, cl) - cover(now, now + seg, pc_sleep))
    add(task, kind, d)
    if a.detail and TMAP.get(task, task) == a.detail:
        picked.append((now, kind, _p, c_raw[i] if kind == "c" else d, rest))
    if kind == "b":
        dom = S.domain(_p[1])
        site_t[dom] = site_t.get(dom, timedelta()) + d
        site_n[dom] = site_n.get(dom, 0) + 1
        g = NW if is_nonwork(_p[1]) else S.group(_p[1])
        site_gt[(dom, g)] = site_gt.get((dom, g), timedelta()) + d
        group_t[g] = group_t.get(g, timedelta()) + d
        group_n[g] = group_n.get(g, 0) + 1
for m, d in zip(meets, share([(m["start"], m["end"]) for m in meets])):  # overlapping meetings split the overlap
    add(meet_key(m["start"], m["title"]), "m", d)
    note(meet_key(m["start"], m["title"]), "m", m["end"] - m["start"])

if a.sites_json:
    sys.stdout = sys.__stdout__
    print(json.dumps([{"domain": d, "minutes": round(t.total_seconds() / 60, 1), "visits": site_n[d],
                       "nonwork": is_nonwork("https://" + d + "/"), "default_nonwork": bool(NONWORK.search(d))}
                      for d, t in sorted(site_t.items(), key=lambda kv: -kv[1]) if t >= timedelta(seconds=30)]))
    sys.exit(0)

if pc_on:  # quiet time is needed early: the day's total is capped at the time actively at the PC
    pts = sorted([e[0] for e in events] + [t for ms_, me_, _ in merged for t in (ms_, me_)])
    idle = []
    for x, y in zip(pts, pts[1:]):
        if y - x > GAP:
            idle.append((x, y))
    for x, y in pc_on:  # before the first / after the last activity while the PC was on
        ins = [p for p in pts if x <= p <= y]
        if ins and ins[0] - x > GAP: idle.append((x, ins[0]))
        if ins and y - ins[-1] > GAP: idle.append((ins[-1], y))
        if not ins and y - x > GAP: idle.append((x, y))
    idle_t, quiet = timedelta(), []
    for x, y in sorted(idle):
        dur = cover(x, y, pc_on) - cover(x, y, pc_sleep) - cover(x, y, merged)  # a long meeting is not quiet
        if dur > GAP:
            idle_t += dur
            quiet.append((x, y, dur))
    on_t, sl_t = sum((y - x for x, y in pc_on), timedelta()), cover(start, end, pc_sleep)
    active = max(timedelta(), on_t - sl_t - idle_t)

# full length of each row: whole Claude sessions and meetings, nothing split between parallel ones or scaled
length = {k: {**sp, **actual.get(k, {})} for k, sp in spent.items()}
tot = sum((sum(s.values(), timedelta()) for s in spent.values()), timedelta())
if pc_on and tot > active > timedelta():  # sources overlap (Claude + meetings), but you can't work more than you were at the PC
    mt = sum((sp["m"] for sp in spent.values()), timedelta())  # meetings are recorded facts: never shrunk
    keep = "m" if mt < active else ""
    f = (active - mt) / (tot - mt) if keep else active / tot
    for sp in spent.values():
        for k in sp:
            if k != keep:
                sp[k] = sp[k] * f
    capped, tot = True, active
else:
    capped = False

def mins(d):  # full length, like the main number of the row
    m = d.total_seconds() / 60
    return f"{m:.0f}m" if m >= 1 else "<1m"

if a.detail:
    sys.stdout = sys.__stdout__
    web, claude, files, cmds = {}, {}, {}, []
    for now, kind, p, d, rest in picked:
        if kind == "b":
            title, url = p
            site = web.setdefault(S.domain(url), {})
            page = title or re.sub(r"[?#].*", "", url)
            site[page] = site.get(page, timedelta()) + d
        elif kind == "c":
            t2, s = rest
            c = claude.setdefault(s["id"], [s, timedelta(), []])
            c[1] += d
            c[2] += [(t, x) for t, x in s["prompts"] if now <= t < (t2 or end)]
        elif kind == "e":
            files[p] = files.get(p, 0) + 1
        else:
            cmds.append((now, p))
    total = lambda pages: sum(pages.values(), timedelta())
    if web:
        print("=== WEBSITES ===")
        for dom, pages in sorted(web.items(), key=lambda kv: -total(kv[1])):
            print(f"{mins(total(pages)):>5}  {dom}")
            for page, d in sorted(pages.items(), key=lambda kv: -kv[1]):
                print(f"         {mins(d):>4}  {page[:100]}")
    if claude:
        print("\n=== AI SESSIONS ===")
        for s, d, prompts in sorted(claude.values(), key=lambda c: -c[1]):
            print(f"{mins(d):>5}  [{s['tool']} · {s['proj']}] {s['title'] or '(untitled session)'}")
            for t, x in sorted(set(prompts)):
                print(f"         {t:%H:%M}  {S.redact(x)[:100]}")
    mine = [c for c in commits if TMAP.get(c[1], c[1]) == a.detail]
    if mine:
        print("\n=== COMMITS ===")
        for t, _k, repo, h, subj in mine:
            print(f"{t:%H:%M}  {repo}  {h}  {subj}")
    meet = [(m["start"], m["end"], m["title"]) for m in meets
            if TMAP.get(meet_key(m["start"], m["title"]), meet_key(m["start"], m["title"])) == a.detail]
    if meet:
        print("\n=== MEETINGS ===")
        for x, y, t in meet:
            print(f"{x:%H:%M}-{y:%H:%M}  {t}")
    if files:
        print("\n=== EDITOR (saves) ===")
        for path, n in sorted(files.items(), key=lambda kv: -kv[1]):
            print(f"{n:>5}  {path}")
    if cmds:
        print("\n=== TERMINAL ===")
        for t, c in sorted(cmds):
            print(f"{t:%H:%M}  {c[:110]}")
    sys.exit(0)
total = lambda sp: sum(sp.values(), timedelta())
print(f"=== TIME BY TASK (browser, AI chats, meetings, editor, terminal; estimated) - full length {fmt(sum(map(total, length.values()), timedelta()))}, day share {fmt(tot)}{' (scaled down to time at the PC)' if capped else ''} ===")
mx = max(map(total, length.values()), default=timedelta(1))
LABEL = (("web", "b"), ("ai", "c"), ("meeting", "m"), ("editor", "e"), ("shell", "s"))
for k, s in sorted(length.items(), key=lambda kv: -total(kv[1])):
    v = total(s)
    if v < timedelta(minutes=1):
        continue
    src = f"share {fmt(total(spent[k]))} · " + " + ".join(f"{n} {fmt(s[x])}" for n, x in LABEL if s[x] >= timedelta(minutes=1))
    if ncommits.get(k):
        src += f" · {ncommits[k]} commit{'s' if ncommits[k] > 1 else ''}"
    trow(v, k, mx, src, names.get(k, ""))
print("(First column: full length, with whole AI sessions and meetings. These overlap, so rows add up to more than your day.\n"
      " share: what the row gets of the day, for a timesheet. Parallel AI sessions or meetings split shared minutes equally,\n"
      " meetings are not shrunk, and everything else is scaled so the shares never exceed time at the PC.\n"
      " Events with no ticket take the ticket of a nearby commit. Time asleep or shut down, and offline work, are not counted.)\n")

# ---------------- PC activity ----------------
print("=== PC ACTIVITY (boot and sleep from system logs) ===")
if not pc_on:
    print("(no boot information found)")
else:
    for x, y in pc_on:
        print(f"On      {x:%H:%M} -> {y:%H:%M}  ({fmt(y - x)})")
    for x, y in pc_sleep:
        print(f"Asleep  {x:%H:%M} -> {y:%H:%M}  ({fmt(y - x)})")
    for x, y, dur in quiet:
        print(f"Quiet   {x:%H:%M} -> {y:%H:%M}  ({fmt(dur)} with no browser, AI chat, editor, terminal or meeting activity)")
    print(f"Summary: on {fmt(on_t)}, asleep {fmt(sl_t)}, quiet {fmt(idle_t)}  ->  about {fmt(max(timedelta(), on_t - sl_t - idle_t))} actively at the PC")
    print("(Ubuntu does not log screen lock, so locked time shows up as quiet.)")
print()

# ---------------- meetings section ----------------
if not a.no_teams and meets:
    print(f"=== MEETINGS (from Teams data: Linux app and browser, {fmt(sum((e - s for s, e, _ in merged), timedelta()))}) ===")
    for m in meets:
        print(f"{m['start']:%H:%M}-{m['end']:%H:%M}  {fmt(m['end'] - m['start']):>7}  {m['title'][:60]}  ({m['people']} people)")
        if m.get("names"):
            print(f"              with: {', '.join(m['names'][:8])}{' +%d more' % (len(m['names']) - 8) if len(m['names']) > 8 else ''}")
    print()

if not a.no_teams and not meets:
    print("=== MEETINGS (from Teams data: Linux app and browser) ===")
    print("None found. A meeting appears only after it has ended and Teams has saved the call record,")
    print("and only if your name is in its participant list (name matched from the Author field or --me).\n")

# ---------------- editor activity ----------------
print("=== EDITOR ACTIVITY (Cursor / VS Code saved revisions) ===")
byp = {}
for t, path, _ed in ed_ev:
    byp.setdefault(S.project_of(path), []).append((t, path))
for proj, lst in sorted(byp.items(), key=lambda kv: -len(kv[1])):
    files = {}
    for _t, pth in lst:
        files[os.path.basename(pth)] = files.get(os.path.basename(pth), 0) + 1
    top = ", ".join(f"{n} x{c}" for n, c in sorted(files.items(), key=lambda kv: -kv[1])[:5])
    print(f"[{proj}]  {len(lst)} saves in {len(files)} files, {lst[0][0]:%H:%M}-{lst[-1][0]:%H:%M}")
    print(f"      {top}")
if not byp:
    print("(none)")

# ---------------- terminal activity ----------------
print("\n=== TERMINAL ACTIVITY (shell history; secrets masked) ===")
if not sh_ev:
    print("(none: no timestamped history for that day. zsh needs EXTENDED_HISTORY; bash needs HISTTIMEFORMAT)")
else:
    print(f"{len(sh_ev)} commands, {sh_ev[0][0]:%H:%M}-{sh_ev[-1][0]:%H:%M}")
    cnt = {}
    for _t, c in sh_ev:
        if not S.TRIVIAL.match(c):
            cnt[S.tool_key(c)] = cnt.get(S.tool_key(c), 0) + 1
    print("Tools: " + ", ".join(f"{k} x{v}" for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])[:12]))
    shown, lastc = [], None
    for t, c in sh_ev:
        if S.NOTABLE.match(c) and not S.TRIVIAL.match(c) and c != lastc:
            shown.append((t, S.redact(c)))
        lastc = c
    for t, c in shown[:20]:
        print(f"      {t:%H:%M}  {c[:110]}")
    if len(shown) > 20:
        print(f"      ... +{len(shown) - 20} more")

# ---------------- sites ----------------
print("\n=== SITES (browser time by group and by site) ===")
if not site_t:
    print("(none)")
else:
    mg = max(group_t.values(), default=timedelta(1))
    print("By group:")
    for g, t in sorted(group_t.items(), key=lambda kv: -kv[1]):
        if t >= timedelta(minutes=1):
            trow(t, g, mg, f"{group_n[g]} visits")
    print("Top sites:")
    top = sorted(site_t.items(), key=lambda kv: -kv[1])[:12]
    for dom, t in top:
        trow(t, dom, top[0][1], f"{site_n[dom]} visits", max((gt, g) for (dm, g), gt in site_gt.items() if dm == dom)[1])

# ---------------- activity highlights ----------------
print("\n=== ACTIVITY HIGHLIGHTS (what the pages say you did) ===")
hl = S.highlights(vis)
for label in [l for l, _ in S.PAGE_TYPES if l in hl]:
    items = hl[label]
    print(f"{label} ({len(items)})  {items[0][0]:%H:%M}-{items[-1][0]:%H:%M}")
    for t, title, _k in items[:4]:
        print(f"      {t:%H:%M}  {title[:95]}")
    if len(items) > 4:
        print(f"      ... +{len(items) - 4} more")
if not hl:
    print("(none)")

# ---------------- searches and downloads ----------------
print("\n=== SEARCHES & DOWNLOADS ===")
sr = S.searches(vis)
print(f"Searches ({len(sr)}):")
for t, q in sr[:25]:
    print(f"      {t:%H:%M}  {q[:100]}")
if len(sr) > 25:
    print(f"      ... +{len(sr) - 25} more")
print(f"Downloads ({len(downloads)}):")
for t, path, size, frm in downloads[:25]:
    print(f"      {t:%H:%M}  {os.path.basename(path)[:70]}  ({size / 1048576:.1f} MB)  {S.domain(frm) if frm else ''}")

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

if not (a.no_claude and a.no_chats):
    print("\n=== AI SESSIONS: Claude Code, Cursor, Copilot Chat (read from local files; uses no tokens) ===")
    for s in found:
        print(f"{s['first']:%H:%M}-{s['last']:%H:%M}  {fmt(s['active']):>7} active  [{s['tool']} · {s['proj']}{' @ ' + s['branch'] if s['branch'] else ''}]  {s['title'][:70]}")
        for t, p in s["prompts"][:5]:
            print(f"      {t:%H:%M}  {p[:110]}")
        if len(s["prompts"]) > 5:
            print(f"      ... +{len(s['prompts']) - 5} more prompts")
    if not found:
        print("(none)")

# ---------------- print sections in display order ----------------
text, sys.stdout = sys.stdout.getvalue(), sys.__stdout__
parts = re.split(r"(?m)^(?==== )", text)
ORDER = ["TIME BY TASK", "GIT COMMITS", "MEETINGS", "AI", "TICKETS", "BROWSER", "PC ACTIVITY", "EDITOR", "TERMINAL", "SITES", "ACTIVITY HIGHLIGHTS", "SEARCHES"]
rank = lambda p: next((i for i, k in enumerate(ORDER) if p.startswith("=== " + k)), 9)
print("\n".join(p.rstrip("\n") + "\n" for p in sorted((p for p in parts if p.strip()), key=rank)))
