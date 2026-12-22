#!/usr/bin/env python3
"""Tk front-end for daylog.py (must sit in the same folder).
Repo list + selection persist in ~/.config/daylog.json."""
import calendar, glob, json, os, re, subprocess, sys, threading, tkinter as tk
from datetime import date, datetime
from tkinter import filedialog, messagebox, scrolledtext, simpledialog
import update

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.expanduser("~/.config/daylog.json")
cfg = {"repos": [], "selected": []}
try:
    cfg.update(json.load(open(CFG)))
except (OSError, ValueError):
    pass

def save_cfg(*_):
    cfg["selected"] = [lb.get(i) for i in lb.curselection()]
    cfg["repos"] = list(lb.get(0, "end"))
    cfg["author"] = author.get()
    json.dump(cfg, open(CFG, "w"), indent=1)

root = tk.Tk(className="Daylog")  # WM_CLASS must match StartupWMClass in daylog.desktop so the dock can pin it
root.title("Day Log")
for p in (os.path.join(HERE, "daylog.png"), "/usr/share/icons/hicolor/256x256/apps/daylog.png",
          os.path.expanduser("~/.local/share/icons/daylog.png")):
    if os.path.exists(p):
        root.iconphoto(True, tk.PhotoImage(file=p))
        break
root.geometry("1320x780")

# ---- date picker (stdlib popup calendar) ----
d = tk.StringVar(value=date.today().isoformat())

def pick_date():
    try:
        cur = datetime.strptime(d.get(), "%Y-%m-%d")
    except ValueError:
        cur = datetime.today()
    y, m = [cur.year], [cur.month]
    win = tk.Toplevel(root); win.title("Pick date"); win.transient(root); win.resizable(False, False)
    head = tk.Frame(win); head.pack(fill="x")
    title = tk.Label(head, font=("sans", 11, "bold"))
    grid = tk.Frame(win); grid.pack(padx=6, pady=6)

    def draw():
        for w in grid.winfo_children():
            w.destroy()
        title.config(text=f"{calendar.month_name[m[0]]} {y[0]}")
        for c, n in enumerate("Mo Tu We Th Fr Sa Su".split()):
            tk.Label(grid, text=n, width=4, fg="#666").grid(row=0, column=c)
        for r, week in enumerate(calendar.Calendar().monthdayscalendar(y[0], m[0]), 1):
            for c, day in enumerate(week):
                if day:
                    sel = (y[0], m[0], day) == (cur.year, cur.month, cur.day)
                    tk.Button(grid, text=day, width=3, relief="flat", bg="#2b5797" if sel else "#eee",
                              fg="white" if sel else "black",
                              command=lambda day=day: (d.set(f"{y[0]}-{m[0]:02d}-{day:02d}"), win.destroy())
                              ).grid(row=r, column=c, padx=1, pady=1)

    def shift(n):
        m[0] += n
        if m[0] < 1: m[0], y[0] = 12, y[0] - 1
        if m[0] > 12: m[0], y[0] = 1, y[0] + 1
        draw()

    tk.Button(head, text="<", command=lambda: shift(-1)).pack(side="left")
    title.pack(side="left", expand=True)
    tk.Button(head, text=">", command=lambda: shift(1)).pack(side="right")
    draw()

top = tk.Frame(root); top.pack(fill="x", padx=8, pady=(6, 0))
top2 = tk.Frame(root); top2.pack(fill="x", padx=8, pady=4)
tk.Label(top, text="Date").pack(side="left")
tk.Entry(top, textvariable=d, width=11).pack(side="left", padx=4)
tk.Button(top, text="📅", command=pick_date).pack(side="left")
full = tk.BooleanVar()
tk.Checkbutton(top, text="Full URLs", variable=full).pack(side="left", padx=10)
tk.Label(top, text="Author(s) (comma-separated, * = all)").pack(side="left")
author = tk.StringVar(value=cfg.get("author", ""))
ae = tk.Entry(top, textvariable=author, width=28); ae.pack(side="left", padx=4)
ae.bind("<FocusOut>", save_cfg)
tk.Button(top, text="Run", command=lambda: run(), bg="#2b5797", fg="white").pack(side="left", padx=4)

# ---- repo multi-select ----
rf = tk.LabelFrame(root, text="Repos (Ctrl/Shift-click to multi-select; saved automatically)")
rf.pack(fill="x", padx=8)
lb = tk.Listbox(rf, selectmode="extended", height=8, exportselection=False)
lb.pack(side="left", fill="x", expand=True, padx=4, pady=4)
for r in cfg["repos"]:
    lb.insert("end", r)
    if r in cfg["selected"]:
        lb.selection_set("end")
lb.bind("<<ListboxSelect>>", save_cfg)
lb.bind("<Control-a>", lambda e: select_all())

def add_repo(paths=None):
    for p in paths or []:
        if p and p not in lb.get(0, "end"):
            lb.insert("end", p)
    save_cfg()

def choose_folders():  # multi-select folder dialog (Tk's native one is single-select)
    win = tk.Toplevel(root); win.title("Choose repo folders"); win.geometry("800x650"); win.transient(root); win.grab_set()
    base = tk.StringVar(value=cfg.get("base", os.path.expanduser("~")))
    gitonly = tk.BooleanVar(value=True)
    bar = tk.Frame(win); bar.pack(fill="x", padx=8, pady=6)
    tk.Entry(bar, textvariable=base).pack(side="left", fill="x", expand=True)
    box = tk.Listbox(win, selectmode="extended", font=("monospace", 11), exportselection=False)

    def fill(*_):
        box.delete(0, "end")
        try:
            names = sorted(n for n in os.listdir(base.get()) if os.path.isdir(os.path.join(base.get(), n)))
        except OSError:
            return
        for n in names:
            if not gitonly.get() or os.path.exists(os.path.join(base.get(), n, ".git")):
                box.insert("end", n)

    def browse():
        p = filedialog.askdirectory(initialdir=base.get(), parent=win)
        if p:
            base.set(p); fill()

    def ok():
        cfg["base"] = base.get()
        add_repo([os.path.join(base.get(), box.get(i)) for i in box.curselection()])
        win.destroy()

    tk.Button(bar, text="Browse...", command=browse).pack(side="left", padx=4)
    tk.Checkbutton(bar, text="Git repos only", variable=gitonly, command=fill).pack(side="left")
    box.pack(fill="both", expand=True, padx=8)
    box.bind("<Control-a>", lambda e: (box.selection_set(0, "end"), "break")[1])
    bot = tk.Frame(win); bot.pack(fill="x", padx=8, pady=6)
    tk.Button(bot, text="Select all", command=lambda: box.selection_set(0, "end")).pack(side="left")
    tk.Button(bot, text="Cancel", command=win.destroy).pack(side="right")
    tk.Button(bot, text="Add selected", command=ok, bg="#2b5797", fg="white").pack(side="right", padx=4)
    fill()

def scan():  # add every git repo directly under the last-used base folder
    add_repo(sorted(os.path.dirname(g) for g in glob.glob(os.path.join(cfg.get("base", os.path.expanduser("~")), "*", ".git"))))

def select_all(*_):
    lb.selection_set(0, "end"); save_cfg()
    return "break"

def clear_sel():
    lb.selection_clear(0, "end"); save_cfg()

def remove():
    for i in reversed(lb.curselection()):
        lb.delete(i)
    save_cfg()

bf = tk.Frame(rf); bf.pack(side="right", padx=4)
for t, f in (("Select all", select_all), ("Clear selection", clear_sel), ("+ Folders...", choose_folders), ("Scan base folder", scan), ("Remove selected", remove)):
    tk.Button(bf, text=t, command=f).pack(fill="x", pady=1)

# ---- reassign Claude sessions to tasks ----
def reassign(task=None):
    cmd = [sys.executable, os.path.join(HERE, "daylog.py"), d.get(), "--sessions-json"]
    try:
        sessions = json.loads(subprocess.run(cmd, capture_output=True, text=True).stdout or "[]")
    except ValueError:
        sessions = []
    win = tk.Toplevel(root); win.title(f"Reassign AI sessions - {d.get()}"); win.geometry("1150x560"); win.transient(root); win.grab_set()
    tk.Label(win, justify="left", fg="#444", text='Task for each session: "AD-32", or split by time: "09:20 AD-32, 14:00 PRIM-5841" '
             "(a task applies from its time until the next one).\nLeave blank to use the automatic task. Then press Run again.").pack(anchor="w", padx=8, pady=6)
    holder = tk.Frame(win); holder.pack(fill="both", expand=True, padx=8)
    cv = tk.Canvas(holder, highlightthickness=0); sb = tk.Scrollbar(holder, command=cv.yview); cv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
    inner = tk.Frame(cv); cv.create_window((0, 0), window=inner, anchor="nw")
    inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
    vars_ = {}
    for r, s in enumerate(sessions):
        tk.Label(inner, text=f"{s['first']}-{s['last']}", font=("monospace", 10)).grid(row=r, column=0, sticky="w", padx=4, pady=2)
        tk.Label(inner, text=f"[{s['proj']}{' @ ' + s['branch'] if s.get('branch') else ''}] {s['title'][:48]}", anchor="w", width=52).grid(row=r, column=1, sticky="w")
        tk.Label(inner, text="auto: " + s["auto"], fg="#2b5797", width=20, anchor="w").grid(row=r, column=2)
        vars_[s["id"]] = v = tk.StringVar(value=s["override"])
        cell = tk.Frame(inner); cell.grid(row=r, column=3, padx=4)
        if task:  # pack button first so it is never clipped
            tk.Button(cell, text="-> " + task, command=lambda v=v: v.set(task), bg="#2b5797", fg="white").pack(side="right", padx=2)
        tk.Entry(cell, textvariable=v, width=14).pack(side="left")
    if not sessions:
        tk.Label(inner, text="No AI sessions that day.").grid(row=0, column=0, padx=8, pady=8)

    def ok():
        ov = {k: v.get().strip() for k, v in vars_.items() if v.get().strip()}
        cfg["overrides"] = {**{k: x for k, x in cfg.get("overrides", {}).items() if k not in vars_}, **ov}
        save_cfg(); win.destroy(); run()

    bot = tk.Frame(win); bot.pack(fill="x", padx=8, pady=8)
    tk.Button(bot, text="Cancel", command=win.destroy).pack(side="right")
    tk.Button(bot, text="Save and re-run", command=ok, bg="#2b5797", fg="white").pack(side="right", padx=4)

tk.Button(top2, text="Reassign sessions...", command=reassign).pack(side="left", padx=4)

# ---- mark sites as work / non-work ----
def sites():
    cmd = [sys.executable, os.path.join(HERE, "daylog.py"), d.get(), "--sites-json"]
    try:
        rows = json.loads(subprocess.run(cmd, capture_output=True, text=True).stdout or "[]")
    except ValueError:
        rows = []
    win = tk.Toplevel(root); win.title(f"Work / non-work sites - {d.get()}"); win.geometry("640x560"); win.transient(root); win.grab_set()
    tk.Label(win, justify="left", fg="#444", text="Tick a site to count it as NON-WORK (excluded from task time). Untick to count it as work.\n"
             "Saved in ~/.config/daylog.json and applied to every day. Then press Run again.").pack(anchor="w", padx=8, pady=6)
    holder = tk.Frame(win); holder.pack(fill="both", expand=True, padx=8)
    cv = tk.Canvas(holder, highlightthickness=0); sb = tk.Scrollbar(holder, command=cv.yview); cv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
    inner = tk.Frame(cv); cv.create_window((0, 0), window=inner, anchor="nw")
    inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
    vars_ = {}
    for r, s in enumerate(rows):
        vars_[s["domain"]] = v = tk.BooleanVar(value=s["nonwork"])
        tk.Checkbutton(inner, variable=v).grid(row=r, column=0)
        tk.Label(inner, text=f"{s['minutes']:.0f} min", width=8, anchor="e").grid(row=r, column=1)
        tk.Label(inner, text=f"{s['visits']} visits", width=10, anchor="e", fg="#666").grid(row=r, column=2)
        tk.Label(inner, text=s["domain"], anchor="w").grid(row=r, column=3, sticky="w", padx=8)
    if not rows:
        tk.Label(inner, text="No browser activity that day.").grid(row=0, column=0, padx=8, pady=8)
    default = {s["domain"]: s["default_nonwork"] for s in rows}

    def ok():
        nw, wk = set(cfg.get("nonwork_domains", [])), set(cfg.get("work_domains", []))
        for dom, v in vars_.items():
            nw.discard(dom); wk.discard(dom)
            if v.get() and not default[dom]:
                nw.add(dom)
            elif not v.get() and default[dom]:
                wk.add(dom)
        cfg["nonwork_domains"], cfg["work_domains"] = sorted(nw), sorted(wk)
        save_cfg(); win.destroy(); run()

    bot = tk.Frame(win); bot.pack(fill="x", padx=8, pady=8)
    tk.Button(bot, text="Cancel", command=win.destroy).pack(side="right")
    tk.Button(bot, text="Save and re-run", command=ok, bg="#2b5797", fg="white").pack(side="right", padx=4)

tk.Button(top2, text="Work/non-work sites...", command=sites).pack(side="left", padx=4)

# ---- report ----
import tkinter.font as tkfont
MONO = next((f for f in ("DejaVu Sans Mono", "Liberation Mono", "Ubuntu Mono", "Noto Sans Mono", "Courier New") if f in tkfont.families()), "monospace")
out = scrolledtext.ScrolledText(root, font=(MONO, 10), wrap="none", tabs=("78", "370", "540", "990"), tabstyle="tabular")
out.pack(fill="both", expand=True, padx=8, pady=8)
out.tag_config("h", font=("sans", 13, "bold"), foreground="white", background="#2b5797", spacing1=10, spacing3=4)
out.tag_config("bold", font=(MONO, 10, "bold"))
out.tag_config("bar", background="#2b5797")
out.tag_config("dur", font=(MONO, 10, "bold"))
out.tag_config("gap", foreground="#b36b00", font=("monospace", 10, "italic"))
out.tag_config("hid", elide=True)  # full task key, used by right-click merge
out.tag_config("repo", foreground="#2b5797", font=("monospace", 10, "bold"))

def report_cmd(*extra):
    repos = [lb.get(i) for i in lb.curselection()]
    cmd = [sys.executable, os.path.join(HERE, "daylog.py"), d.get(), *extra, "--repos", *repos]
    if author.get().strip():
        cmd += ["--author", author.get().strip()]
    return cmd

def run(*_):
    cmd = report_cmd("--gui", *(["--full"] if full.get() else []))
    save_cfg()
    out.delete("1.0", "end")
    out.insert("end", "Running...\n"); out.update()
    r = subprocess.run(cmd, capture_output=True, text=True)
    out.delete("1.0", "end")
    text = r.stdout + r.stderr
    secs = [x for x in re.split(r"(?m)^(?==== )", text) if x.strip()]
    for i, sec in enumerate(secs):
        head, _, body = sec.partition("\n")
        # time + git open; tickets, claude, browser collapsed (click a header to toggle)
        opened = head.startswith(("=== TIME", "=== GIT", "=== MEETINGS")) or not head.startswith("===")
        out.tag_config(f"b{i}", elide=not opened); out.tag_raise("hid")  # hid must outrank the section tag or it shows
        out.insert("end", ("▼ " if opened else "▶ ") + head.strip("= ") + "\n", ("h", f"h{i}"))
        out.tag_bind(f"h{i}", "<Button-1>", lambda e, i=i: toggle(i))
        out.tag_bind(f"h{i}", "<Enter>", lambda e: out.config(cursor="hand2"))
        out.tag_bind(f"h{i}", "<Leave>", lambda e: out.config(cursor=""))
        for line in body.splitlines():
            if "\t" in line:  # time-by-task row: duration | task | bar | sources | title
                dur, task, nbar, src, title, key = (line.split("\t") + [""] * 6)[:6]
                bt = (f"b{i}",)
                out.insert("end", dur, bt + ("dur",)); out.insert("end", "\t" + task + "\t", bt)
                out.insert("end", " " * int(nbar or 0), bt + ("bar",)); out.insert("end", "\t" + src + "\t" + title, bt); out.insert("end", "\t" + key, bt + ("hid",)); out.insert("end", "\n", bt)
                continue
            bold = (head.startswith("=== GIT") and re.match(r"\d\d:\d\d ", line)) or (head.startswith("=== AI") and re.match(r"\d\d:\d\d-\d\d:\d\d ", line))
            tag = "bold" if bold else "gap" if "---- gap" in line else "repo" if line.startswith("[") and line.endswith("]") else ""
            out.insert("end", line + "\n", (f"b{i}", tag) if tag else (f"b{i}",))
    out.nsecs = len(secs)

def toggle(i, state=None):
    hide = (not out.tag_cget(f"b{i}", "elide") in ("1", 1, True)) if state is None else state
    out.tag_config(f"b{i}", elide=hide)
    s = out.tag_ranges(f"h{i}")[0]
    out.delete(s, f"{s}+1c"); out.insert(s, "▶" if hide else "▼", ("h", f"h{i}"))

def all_secs(hide):
    for i in range(getattr(out, "nsecs", 0)):
        toggle(i, hide)

tk.Button(top2, text="Expand all", command=lambda: all_secs(False)).pack(side="right", padx=2)
tk.Button(top2, text="Collapse all", command=lambda: all_secs(True)).pack(side="right")

def row_details(e):  # click a time-table row -> popup with what is behind it
    line = out.get(f"@{e.x},{e.y} linestart", f"@{e.x},{e.y} lineend").split("\t")
    if len(line) <= 5 or not line[5].strip() or out.tag_ranges("sel"):
        return
    key = line[5].strip()
    out.config(cursor="watch"); out.update()
    r = subprocess.run(report_cmd(f"--detail={key}"), capture_output=True, text=True)
    out.config(cursor="")
    win = tk.Toplevel(root); win.title(f"{key} - {d.get()} - {line[0]}"); win.geometry("900x600"); win.transient(root)
    win.bind("<Escape>", lambda e: win.destroy())
    bot = tk.Frame(win); bot.pack(side="bottom", fill="x", padx=8, pady=6)
    tk.Button(bot, text="Close", command=win.destroy).pack(side="right")
    if re.fullmatch(r"[A-Z][A-Z0-9]+-\d+", key):
        tk.Button(bot, text="Reassign sessions...", command=lambda: (win.destroy(), reassign(key))).pack(side="left")
    box = scrolledtext.ScrolledText(win, font=(MONO, 10), wrap="none")
    box.pack(fill="both", expand=True, padx=8, pady=(8, 0))
    box.insert("end", r.stdout + r.stderr or "Nothing recorded for this row.")
    box.config(state="disabled")
out.bind("<ButtonRelease-1>", row_details)

def merge_task(e):  # right-click a ticket row -> count its time under another ticket
    line = out.get(f"@{e.x},{e.y} linestart", f"@{e.x},{e.y} lineend").split("\t")
    if len(line) > 5 and line[5].strip():  # any row: ticket, meeting, no-ticket...
        src = line[5].strip()
        tm = cfg.setdefault("task_map", {}).setdefault(d.get(), {})  # per day
        cur = tm.get(src, "")
        dst = simpledialog.askstring("Assign time", f"On {d.get()}, count all {src} time as which task/ticket?\n(blank = undo)", initialvalue=cur, parent=root)
        if dst is None:
            return
        if dst.strip() and dst.strip() != src:
            tm[src] = dst.strip()
        else:
            tm.pop(src, None)
        save_cfg(); run()
out.bind("<Button-3>", merge_task)

# ---- self-update (installed package only) ----
VERSION = update.installed_version(HERE)

def offer_update(found):
    version, url, sha256 = found
    if messagebox.askyesno("Update Day Log", f"Day Log {version} is available (you have {VERSION}).\nDownload and install it now?", parent=root):
        root.config(cursor="watch"); root.update()
        error = update.install(url, sha256)
        root.config(cursor="")
        if error:
            messagebox.showerror("Update failed", error, parent=root)
        else:
            os.execv(sys.executable, [sys.executable, os.path.join(HERE, "daylog_gui.py")])

def check_now():  # the button: always answers, unlike the quiet check at start
    if not VERSION:
        messagebox.showinfo("Update Day Log", "This window runs from a source copy, which cannot update itself.\nInstall the .deb package to get updates.", parent=root)
        return
    root.config(cursor="watch"); root.update()
    try:
        found = update.check(VERSION)
    except (OSError, ValueError) as e:
        messagebox.showerror("Update Day Log", f"Could not check for updates: {e}", parent=root)
        return
    finally:
        root.config(cursor="")
    if found:
        offer_update(found)
    else:
        messagebox.showinfo("Update Day Log", f"Day Log {VERSION} is up to date.", parent=root)

tk.Button(top2, text="Check for updates", command=check_now).pack(side="right", padx=8)

def check_at_start():
    if not VERSION or cfg.get("no_update_check"):
        return
    found = []  # filled by the thread; only the Tk thread touches widgets
    def work():
        try:
            found.append(update.check(VERSION))
        except (OSError, ValueError):  # offline: try again next start
            pass
    t = threading.Thread(target=work, daemon=True); t.start()

    def poll():
        if t.is_alive():
            root.after(500, poll)
        elif found and found[0]:
            offer_update(found[0])
    root.after(500, poll)

check_at_start()
root.bind("<Return>", run)
root.mainloop()
