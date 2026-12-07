"""Extra local data sources for daylog. Stdlib only, read-only, no network."""
import glob, json, os, re, shutil, sqlite3, subprocess, tempfile
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlparse, parse_qs

EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
BROWSERS = ["~/.config/BraveSoftware/Brave-Browser", "~/.config/google-chrome", "~/.config/chromium"]
us = lambda d: int((d - EPOCH).total_seconds() * 1e6)
wk = lambda t: (EPOCH + timedelta(microseconds=t)).astimezone()


# ---------------- browser: visits + downloads ----------------
def read_history(start, end):
    """-> (visits [(webkit_us, title, url)], downloads [(datetime, path, bytes, from_url)])"""
    rows, dls = [], []
    tmp = tempfile.mkdtemp()
    for n, h in enumerate(h for b in BROWSERS for h in glob.glob(os.path.join(os.path.expanduser(b), "*", "History"))):
        cp = os.path.join(tmp, f"{n}.db")
        shutil.copy(h, cp)  # live DB is locked while the browser runs
        c = sqlite3.connect(cp)
        rows += c.execute("select v.visit_time,u.title,u.url from visits v join urls u on u.id=v.url "
                          "where v.visit_time between ? and ? order by v.visit_time", (us(start), us(end))).fetchall()
        try:
            dls += [(wk(t), p, b, u) for t, p, b, u in c.execute(
                "select start_time,target_path,total_bytes,coalesce(tab_url,'') from downloads "
                "where start_time between ? and ?", (us(start), us(end)))]
        except sqlite3.Error:
            pass
    shutil.rmtree(tmp)
    return sorted(rows), sorted(dls)


# ---------------- sites, groups, page types, searches ----------------
def domain(url):
    p = urlparse(url)
    if p.scheme == "file":
        return "local files"
    if p.scheme in ("chrome-extension", "chrome", "brave", "about"):
        return "browser internal"
    h = p.netloc.lower().split(":")[0]
    return h[4:] if h.startswith("www.") else h or url[:30]

GROUPS = [
    ("Admin panels", r"/(backend|adminprime|admin)(/|$)|adminer"),
    ("Jira", r"atlassian\.net"),
    ("Bitbucket / GitHub", r"bitbucket\.org|github\.com"),
    ("Docs & Drive", r"docs\.google|drive\.google|sharepoint\.com|office\.com|onedrive|office365"),
    ("Chat & mail", r"teams\.(microsoft|cloud|public)|slack\.com|basecamp\.com|mail\.google|outlook\.|ntfy"),
    ("Monitoring & infra", r"newrelic|onenr\.io|sentry|grafana|datadog|ngrok|kubernetes|^\d+\.\d+\.\d+\.\d+"),
    ("AI tools", r"chatgpt|chat\.com|claude\.ai|platform\.claude|gemini\.google|perplexity"),
    ("Sites under test", r"staging|\.local|\.test|localhost|app\.(ubw|adornus|premium)|primecabinetry\.com|blackwoodcabinets\.com|unitedbw|adornus|premiumchoicecabinetry|optimize\."),
]
GROUPS = [(n, re.compile(r, re.I)) for n, r in GROUPS]

def group(url):
    key = domain(url) + urlparse(url).path
    return next((n for n, r in GROUPS if r.search(key)), "Other")

PAGE_TYPES = [
    ("Test orders placed", r"/checkout/onepage/success"),
    ("Quote/order flow tested", r"/kcheckout/checkout/(cart|doorstyle|information)"),
    ("Admin config opened", r"system_config/edit"),
    ("Admin records edited", r"/(backend|adminprime)/(?!.*system_config).*/edit/"),
    ("Cache flushed / indexers", r"cache/flush|indexer/indexer"),
    ("Pull requests", r"bitbucket\.org/.*/pull-requests/(\d+|new)"),
    ("Jira tickets viewed", r"atlassian\.net/browse/[A-Z]+-\d+"),
    ("Login as customer", r"loginascustomer/login"),
    ("Logs / monitoring", r"webapi_logs|newrelic|onenr\.io|logfile"),
    ("Database (Adminer)", r"adminer"),
    ("Import / export", r"/(backend|adminprime)/.*(import|export)"),
    ("Docs & sheets opened", r"docs\.google\.com/(document|spreadsheets)|sharepoint\.com/.*\.(xlsx|docx)|drive\.google\.com/file"),
]
PAGE_TYPES = [(n, re.compile(r, re.I)) for n, r in PAGE_TYPES]

def highlights(visits):
    """visits: [(datetime, title, url)] -> {label: [(datetime, title, key)]} (distinct pages only)."""
    out, seen = {}, set()
    for t, title, url in visits:
        key = re.sub(r"[?#].*", "", url)
        key = re.sub(r"/key/[0-9a-f]{20,}/?", "/", key)  # Magento admin secret keys
        for label, rx in PAGE_TYPES:
            if rx.search(url):
                if (label, key) not in seen:
                    seen.add((label, key))
                    out.setdefault(label, []).append((t, title or key, key))
                break
    return out

SEARCH = [(r"google\.[a-z.]+/search", "q"), (r"bing\.com/search", "q"), (r"duckduckgo\.com/", "q"),
          (r"search\.brave\.com/search", "q"), (r"youtube\.com/results", "search_query"), (r"stackoverflow\.com/search", "q")]

def searches(visits):
    out, last = [], None
    for t, _title, url in visits:
        for rx, param in SEARCH:
            if re.search(rx, url):
                q = (parse_qs(urlparse(url).query).get(param) or [""])[0].strip()
                if q and q != last:
                    out.append((t, q))
                    last = q
                break
    return out


# ---------------- terminal history (zsh extended / bash with timestamps) ----------------
def redact(c):
    c = re.sub(r"(?i)((?:pass(?:word|wd)?|pwd|token|secret|api[_-]?key|authorization|bearer)\W{1,3})\S+", r"\1***", c)
    c = re.sub(r"(\s-p)\S{2,}", r"\1***", c)
    c = re.sub(r"(://[^/\s:@]+:)[^@\s]+@", r"\1***@", c)
    return re.sub(r"[A-Za-z0-9+_=\-]{32,}", lambda m: m.group(0) if re.fullmatch(r"[0-9a-f]{32,64}", m.group(0)) else "***", c)

def shell_events(start, end):
    ev = []
    t0, t1 = start.timestamp(), end.timestamp()
    p = os.path.expanduser("~/.zsh_history")
    if os.path.exists(p):
        cur = None
        for line in open(p, errors="ignore"):
            m = re.match(r": (\d+):\d+;(.*)", line)
            if m:
                if cur:
                    ev.append(cur)
                cur = [int(m.group(1)), m.group(2).rstrip("\n")]
            elif cur:
                cur[1] += " " + line.strip()
        if cur:
            ev.append(cur)
    p = os.path.expanduser("~/.bash_history")
    if os.path.exists(p):
        ts = None
        for line in open(p, errors="ignore"):
            if re.fullmatch(r"#\d{9,}\n?", line):
                ts = int(line.strip()[1:])
            elif ts:
                ev.append([ts, line.rstrip("\n")])
                ts = None
    return sorted((datetime.fromtimestamp(t).astimezone(), c.strip()) for t, c in ev if t0 <= t < t1 and c.strip())

TRIVIAL = re.compile(r"^(ls|cd|clear|pwd|cat|echo|exit|history|top|htop|nano|vim|vi|less|more|tail|head|grep|which|man)(\s|$)")
NOTABLE = re.compile(r"^(sudo\s+)?(git\s+(commit|push|pull|checkout|switch|merge|rebase|cherry-pick|stash|clone|fetch|reset)|php\s|composer|docker|kubectl|mysql|mysqldump|npm|yarn|ssh|scp|rsync|screen|wget|curl|\./|bash|sh\s|python3?|bin/magento|prodUpload)")

def tool_key(cmd):
    toks = [t for t in cmd.split() if not re.match(r"\w+=", t) and t != "sudo"]
    if not toks:
        return "?"
    if toks[0] == "git" and len(toks) > 1:
        return "git " + toks[1]
    if toks[0] == "php" and len(toks) > 1 and "magento" in toks[1]:
        return "php bin/magento"
    return os.path.basename(toks[0])


# ---------------- Cursor / VS Code local history (one entry per saved revision) ----------------
def editor_events(start, end):
    ev = []
    t0, t1 = start.timestamp() * 1000, end.timestamp() * 1000
    for ed in ("Cursor", "Code"):
        for f in glob.glob(os.path.expanduser(f"~/.config/{ed}/User/History/*/entries.json")):
            try:
                j = json.load(open(f))
            except (OSError, ValueError):
                continue
            path = unquote(urlparse(j.get("resource", "")).path)
            for e in j.get("entries", []):
                if t0 <= e.get("timestamp", 0) < t1:
                    ev.append((datetime.fromtimestamp(e["timestamp"] / 1000).astimezone(), path, ed))
    return sorted(ev)

def project_of(path):
    m = re.match(r"/var/www/html/([^/]+)/", path)
    return m.group(1) if m else (os.path.basename(os.path.dirname(path)) or "?")


# ---------------- PC power state (boot / shutdown / sleep) ----------------
def pc_state(start, end):
    """-> (on [(s,e)], sleep [(s,e)]) clipped to the day. Ubuntu does not log screen lock."""
    now = datetime.now().astimezone()
    on, sleep = [], []
    env = {**os.environ, "LC_ALL": "C"}
    try:
        txt = subprocess.run(["last", "-x", "-F", "reboot"], capture_output=True, text=True, env=env).stdout
        dt = re.compile(r"[A-Z][a-z]{2} [A-Z][a-z]{2} +\d+ \d\d:\d\d:\d\d \d{4}")
        for line in txt.splitlines():
            if not line.startswith("reboot"):
                continue
            ds = [datetime.strptime(re.sub(r" +", " ", d), "%a %b %d %H:%M:%S %Y").astimezone() for d in dt.findall(line)]
            if not ds:
                continue
            s, e = ds[0], (ds[1] if len(ds) > 1 else now)
            s, e = max(s, start), min(e, end, now)
            if e > s:
                on.append((s, e))
    except Exception:
        pass
    try:
        out = subprocess.run(["journalctl", "-k", "--no-pager", "-o", "short-iso", f"--since={start:%Y-%m-%d %H:%M:%S}",
                              f"--until={end:%Y-%m-%d %H:%M:%S}"], capture_output=True, text=True).stdout
        t_in = None
        for line in out.splitlines():
            m = re.match(r"(\S+)\s+\S+\s+kernel: PM: suspend (entry|exit)", line)
            if m:
                t = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S%z")
                if m.group(2) == "entry":
                    t_in = t
                elif t_in:
                    sleep.append((t_in, t))
                    t_in = None
    except Exception:
        pass
    return sorted(on), sorted(sleep)
