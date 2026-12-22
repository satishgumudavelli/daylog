"""Minimal read-only LevelDB table (.ldb) + log (.log) reader with Snappy. Stdlib only."""
import json, struct, glob, os

def varint(b, i):
    r = s = 0
    while True:
        x = b[i]; i += 1
        r |= (x & 0x7F) << s; s += 7
        if x < 0x80: return r, i

def snappy(b):
    n, i = varint(b, 0); out = bytearray()
    while i < len(b):
        t = b[i]; i += 1; k = t & 3
        if k == 0:
            l = t >> 2
            if l >= 60:
                nb = l - 59; l = int.from_bytes(b[i:i+nb], 'little'); i += nb
            l += 1; out += b[i:i+l]; i += l
        else:
            if k == 1: l = ((t >> 2) & 7) + 4; o = ((t >> 5) << 8) | b[i]; i += 1
            elif k == 2: l = (t >> 2) + 1; o = int.from_bytes(b[i:i+2], 'little'); i += 2
            else: l = (t >> 2) + 1; o = int.from_bytes(b[i:i+4], 'little'); i += 4
            for _ in range(l): out.append(out[-o])
    return bytes(out)

def block_entries(blk):
    nrest = struct.unpack('<I', blk[-4:])[0]
    end = len(blk) - 4 - 4 * nrest; i = 0; key = b''
    while i < end:
        sh, i = varint(blk, i); ns, i = varint(blk, i); vl, i = varint(blk, i)
        key = key[:sh] + blk[i:i+ns]; i += ns
        yield key, blk[i:i+vl]; i += vl

def read_block(data, off, size):
    blk = data[off:off+size]; typ = data[off+size]
    return snappy(blk) if typ == 1 else blk

def table_values(path):
    data = open(path, 'rb').read()
    foot = data[-48:]
    _, p = varint(foot, 0); _, p = varint(foot, p)          # metaindex handle
    io, p = varint(foot, p); isz, p = varint(foot, p)       # index handle
    for _, h in block_entries(read_block(data, io, isz)):
        o, q = varint(h, 0); s, _ = varint(h, q)
        try: yield from block_entries(read_block(data, o, s))
        except Exception: continue

def log_values(path):
    """leveldb write-ahead log: raw, uncompressed records (batches of puts)."""
    data = open(path, 'rb').read(); i = 0; rec = b''
    while i + 7 <= len(data):
        ln, typ = struct.unpack('<HB', data[i+4:i+7]); chunk = data[i+7:i+7+ln]; i += 7 + ln
        rec += chunk
        if typ in (1, 4):                                    # FULL or LAST
            yield b'', rec; rec = b''
        elif typ == 0 and not ln: i = (i + 32767) // 32768 * 32768

def all_values(d):
    for f in sorted(glob.glob(os.path.join(d, '*.ldb'))): 
        for k, v in table_values(f): yield f, k, v
    for f in sorted(glob.glob(os.path.join(d, '*.log'))):
        for k, v in log_values(f): yield f, k, v


# ---------------- Teams meetings from the Teams for Linux profile (read-only) ----------------
import re, html
from datetime import datetime, timedelta, timezone

from sources import BROWSERS

ROOTS = [os.path.expanduser(p + "/teams-for-linux/Partitions") for p in (
    "~/.config",  # deb / AppImage
    "~/snap/teams-for-linux/current/.config",  # snap keeps its own home folder
    "~/.var/app/com.github.IsmaelMartinez.teams_for_linux/config")]  # Flatpak


CACHE = os.path.expanduser("~/.cache/daylog/teams.json")


def _str(v, key, frm=0):
    """Value of the V8-serialized string field `key` found after offset frm -> (text, end offset)."""
    m = re.compile(rb'"?' + key + rb'"').search(v, frm)
    if not m or m.end() >= len(v):
        return "", frm
    n = v[m.end()]
    return v[m.end() + 1:m.end() + 1 + n].decode("utf8", "ignore"), m.end() + 1 + n


def _scan_call(v, calls, names):
    """Call-history record (1:1 and group calls, incl. ones that are not meetings)."""
    ts = [re.search(k + rb'"[^\d]{0,3}(\d{4}-\d\d-\d\dT[\d:.]+Z)', v) for k in (b"connectTime", b"endTime")]
    cid, _ = _str(v, rb"callId")
    if not cid or not all(ts):
        return
    o = v.find(b"originatorParticipant")
    oid = re.search(rb"(8:orgid:[0-9a-f-]{36})", v[o:o + 200]) if o >= 0 else None
    oname, p = _str(v, rb"displayName", o)
    tgt = v.find(b"targetParticipant", p)
    tid = re.search(rb"(8:orgid:[0-9a-f-]{36})", v[tgt:tgt + 200]) if tgt >= 0 else None
    tname, _ = _str(v, rb"displayName", tgt)
    for i, n in ((oid, oname), (tid, tname)):
        if i and n:
            names[i.group(1).decode()] = n
    calls[cid] = {"start": ts[0].group(1).decode(), "end": ts[1].group(1).decode(),
                  "dir": _str(v, rb"callDirection")[0], "type": _str(v, rb"callType")[0], "state": _str(v, rb"callState")[0],
                  "from": oid.group(1).decode() if oid else "", "to": tid.group(1).decode() if tid else ""}


def _scan_msg(v, msgs):
    """Typed chat message in a call/meeting thread -> msgs[conv][ms] = [sender, text, tickets]."""
    if b"RichText/Html" not in v and b'"\x04Text' not in v:
        return
    cv = re.search(rb"(19:[A-Za-z0-9_\-.:@]+?@thread\.[a-z0-9]+)", v)
    i = re.search(rb'\x02id"\x0d(\d{13})', v) or re.search(rb'"id"[^\d]{0,3}(\d{13})"', v)
    c = re.search(rb'content"[\x00-\x1f\x80-\xff]{0,4}(.{3,1500}?)(?:"\x0bcontentHash|\x00)', v, re.S)
    if not (cv and i and c):
        return
    raw = c.group(1).decode("utf8", "ignore")
    lt = raw.find("<")
    if 0 < lt <= 4:  # drop leftover length-prefix bytes
        raw = raw[lt:]
    who = _str(v, rb"imDisplayName")[0]
    if not who or raw.lstrip().startswith(("{", '\\"{')) or raw.startswith("Call Logs"):  # system / bot payloads
        return
    tk = sorted(set(re.findall(r"browse/([A-Z][A-Z0-9]+-\d+)", raw)))
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).strip()
    if text:
        msgs.setdefault(cv.group(1).decode(), {})[i.group(1).decode()] = [who, text[:300], tk]


def _scan(path, ended, topics, calls=None, names=None, msgs=None):
    it = table_values(path) if path.endswith(".ldb") else log_values(path)
    for _k, v in it:
        if msgs is not None and b"messageType" in v and b"conversationId" in v:
            _scan_msg(v, msgs)
        if calls is not None and b"callHistoryBucket" in v:
            _scan_call(v, calls, names)
        if names is not None and b"ADUser" in v and b"displayName" in v:  # contact profile: orgid -> name
            i = re.search(rb'mri".{0,3}?(8:orgid:[0-9a-f-]{36})', v)
            n = _str(v, rb"displayName")[0]
            if i and n:
                names.setdefault(i.group(1).decode(), n)
        if b"topic" in v:
            for m in re.finditer(rb'\x05topic"(.)', v):
                n = m.group(1)[0]
                t = v[m.end():m.end() + n].decode("utf8", "ignore")
                c = re.search(rb"(19:[A-Za-z0-9_\-]{10,60}@thread\.[a-z0-9]+)", v[max(0, m.start() - 3000):m.start() + 3000])
                if c and t.isprintable() and len(t) > 2:
                    topics[c.group(1).decode()] = t
        if b"Event/Call" in v and b"<ended/>" in v:
            c = re.search(rb"(19:[A-Za-z0-9_\-.:@]+?@[a-z0-9.]+)", v)
            i = re.search(rb'\x02id"\x0d(\d{13})', v) or re.search(rb'"id"[^\d]{0,3}(\d{13})"', v)
            parts = re.findall(rb"<displayName>([^<]*)</displayName><duration>(\d+)</duration>", v)
            if c and i:
                ended[c.group(1).decode() + "|" + i.group(1).decode()] = [(a.decode("utf8", "ignore"), int(b)) for a, b in parts]


def _iso(z):
    """'2026-12-08T05:08:10.15241Z' -> aware local datetime (works on Python < 3.11, odd fraction lengths)."""
    d, _, frac = z.rstrip("Z").partition(".")
    return datetime.strptime(d + "." + (frac + "000000")[:6], "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=timezone.utc).astimezone()


def meetings(start, end, me_tokens):
    """Meetings/calls you were in that ENDED between start and end (aware datetimes).
    Source: Teams' IndexedDB. Each finished call leaves an 'Event/Call' chat record with the
    end time (message id, epoch ms) and every participant's seconds in the call.
    Files are scanned once and cached (~/.cache/daylog/teams.json); only new or changed files are re-read."""
    try:
        cache = json.load(open(CACHE))
    except (OSError, ValueError):
        cache = {}
    if cache.get("v") != 5:  # v4 adds contact names; v3 added call history and chat messages; rescan everything once
        cache = {}
    done, ended, topics = cache.get("files", {}), cache.get("ended", {}), cache.get("topics", {})
    calls, names, msgs = cache.get("calls", {}), cache.get("names", {}), cache.get("msgs", {})
    dirs = [d for r in ROOTS for sub in ("/*/IndexedDB/*.leveldb", "/*/WebStorage/*/IndexedDB/*.leveldb") for d in glob.glob(r + sub)]
    for b in BROWSERS + ["~/.local/share/rusty-teams-chrome"]:  # Teams in a browser tab (or rusty-teams' hidden browser) keeps the same database
        dirs += glob.glob(os.path.expanduser(b) + "/*/IndexedDB/https_teams.*.indexeddb.leveldb")
    changed = False
    for d in dirs:
        for f in glob.glob(os.path.join(d, "*.ldb")) + glob.glob(os.path.join(d, "*.log")):
            mt = os.path.getmtime(f)
            if done.get(f) == mt:
                continue
            try:
                _scan(f, ended, topics, calls, names, msgs)
            except Exception:
                continue
            done[f] = mt
            changed = True
    if changed:
        try:
            os.makedirs(os.path.dirname(CACHE), exist_ok=True)
            json.dump({"v": 5, "files": done, "ended": ended, "topics": topics, "calls": calls, "names": names, "msgs": msgs}, open(CACHE, "w"))
        except OSError:
            pass
    out = []
    for key, parts in ended.items():
        conv, ms = key.split("|")
        t_end = datetime.fromtimestamp(int(ms) / 1000).astimezone()
        mine = [d for n, d in parts if me_tokens and all(tk in n.lower() for tk in me_tokens)]
        if not mine or not start <= t_end < end:
            continue
        out.append({"start": t_end - timedelta(seconds=max(mine)), "end": t_end,
                    "title": topics.get(conv) or "Teams call", "people": len(parts),
                    "names": sorted({n for n, _ in parts if n and "notetaker" not in n.lower()}),
                    "chat": sorted((datetime.fromtimestamp(int(k) / 1000).astimezone(), *m) for k, m in msgs.get(conv, {}).items()
                                   if t_end - timedelta(seconds=max(mine) + 300) <= datetime.fromtimestamp(int(k) / 1000).astimezone() <= t_end + timedelta(minutes=5))})
    # calls that are not meetings (1:1 and ad-hoc): skip any already covered by a meeting above
    for c in calls.values():
        if c["state"] != "Accepted":
            continue
        s0, e0 = _iso(c["start"]), _iso(c["end"])
        if not start <= e0 < end or e0 <= s0 or any(m["start"] < e0 and s0 < m["end"] for m in out):
            continue
        other = names.get(c["to"] if c["dir"] == "Outgoing" else c["from"])
        arrow = "to" if c["dir"] == "Outgoing" else "from"
        out.append({"start": s0, "end": e0, "people": 2 if c["type"] == "TwoParty" else 3,
                    "title": f"Call {arrow} {other}" if other else f"Call ({c['dir'].lower() or 'unnamed'})"})
    return sorted(out, key=lambda m: m["start"])
