#!/usr/bin/env python3
"""Tk front-end for daylog.py (must sit in the same folder).
Repo list + selection persist in ~/.config/daylog.json."""
import calendar, glob, json, os, subprocess, sys, tkinter as tk
from datetime import date, datetime
from tkinter import filedialog, scrolledtext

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

root = tk.Tk()
root.title("Day Log")
for p in (os.path.join(HERE, "daylog.png"), "/usr/share/icons/hicolor/256x256/apps/daylog.png",
          os.path.expanduser("~/.local/share/icons/daylog.png")):
    if os.path.exists(p):
        root.iconphoto(True, tk.PhotoImage(file=p))
        break
root.geometry("1150x750")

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

top = tk.Frame(root); top.pack(fill="x", padx=8, pady=6)
tk.Label(top, text="Date").pack(side="left")
tk.Entry(top, textvariable=d, width=11).pack(side="left", padx=4)
tk.Button(top, text="📅", command=pick_date).pack(side="left")
full = tk.BooleanVar()
tk.Checkbutton(top, text="Full URLs", variable=full).pack(side="left", padx=10)
tk.Label(top, text="Author(s)").pack(side="left")
author = tk.StringVar(value=cfg.get("author", ""))
ae = tk.Entry(top, textvariable=author, width=28); ae.pack(side="left", padx=4)
ae.bind("<FocusOut>", save_cfg)
tk.Label(top, text="comma-separated names/emails; * = all; blank = git user.name", fg="#666").pack(side="left")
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

# ---- report ----
out = scrolledtext.ScrolledText(root, font=("monospace", 10), wrap="none")
out.pack(fill="both", expand=True, padx=8, pady=8)
out.tag_config("h", font=("sans", 13, "bold"), foreground="white", background="#2b5797", spacing1=10, spacing3=4)
out.tag_config("gap", foreground="#b36b00", font=("monospace", 10, "italic"))
out.tag_config("repo", foreground="#2b5797", font=("monospace", 10, "bold"))

def run(*_):
    repos = [lb.get(i) for i in lb.curselection()]
    cmd = [sys.executable, os.path.join(HERE, "daylog.py"), d.get(), "--repos", *repos]
    if full.get():
        cmd.append("--full")
    if author.get().strip():
        cmd += ["--author", author.get().strip()]
    save_cfg()
    out.delete("1.0", "end")
    out.insert("end", "Running...\n"); out.update()
    r = subprocess.run(cmd, capture_output=True, text=True)
    out.delete("1.0", "end")
    for line in (r.stdout + r.stderr).splitlines():
        tag = "h" if line.startswith("===") else "gap" if "---- gap" in line else "repo" if line.startswith("[/") else ""
        out.insert("end", line.strip("= ") + "\n" if tag == "h" else line + "\n", tag)

root.bind("<Return>", run)
root.mainloop()
