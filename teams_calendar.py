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
import re
from datetime import datetime, timedelta

ROOT = os.path.expanduser("~/.config/teams-for-linux/Partitions")


CACHE = os.path.expanduser("~/.cache/daylog/teams.json")


def _scan(path, ended, topics):
    it = table_values(path) if path.endswith(".ldb") else log_values(path)
    for _k, v in it:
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


def meetings(start, end, me_tokens):
    """Meetings/calls you were in that ENDED between start and end (aware datetimes).
    Source: Teams' IndexedDB. Each finished call leaves an 'Event/Call' chat record with the
    end time (message id, epoch ms) and every participant's seconds in the call.
    Files are scanned once and cached (~/.cache/daylog/teams.json); only new or changed files are re-read."""
    try:
        cache = json.load(open(CACHE))
    except (OSError, ValueError):
        cache = {}
    done, ended, topics = cache.get("files", {}), cache.get("ended", {}), cache.get("topics", {})
    dirs = glob.glob(ROOT + "/*/IndexedDB/*.leveldb") + glob.glob(ROOT + "/*/WebStorage/*/IndexedDB/*.leveldb")
    changed = False
    for d in dirs:
        for f in glob.glob(os.path.join(d, "*.ldb")) + glob.glob(os.path.join(d, "*.log")):
            mt = os.path.getmtime(f)
            if done.get(f) == mt:
                continue
            try:
                _scan(f, ended, topics)
            except Exception:
                continue
            done[f] = mt
            changed = True
    if changed:
        try:
            os.makedirs(os.path.dirname(CACHE), exist_ok=True)
            json.dump({"files": done, "ended": ended, "topics": topics}, open(CACHE, "w"))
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
                    "title": topics.get(conv) or "Teams call", "people": len(parts)})
    return sorted(out, key=lambda m: m["start"])
