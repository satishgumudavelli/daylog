# Day Log

Shows what you worked on for a chosen date, in one window:

- **Time by task**: estimated minutes per ticket (e.g. `PRIM-1234`), merged from browser activity and Claude Code sessions, with a web / claude split.
- **Browser timeline**: pages visited, de-duplicated, with idle gaps marked.
- **Tickets touched**: Jira keys found on Jira / Bitbucket pages.
- **Claude Code sessions**: sessions for that day with title, active time and your first prompts.
- **Git commits**: your commits that day in the repos you pick.

Everything is read from local files. No network, no API calls, **no Claude tokens used**.

## Install (Debian / Ubuntu)

```bash
./build_deb.sh 1.0.1      # creates dist/daylog_1.0.1_all.deb
sudo apt install ./dist/daylog_1.0.1_all.deb
```

Then open **Day Log** from the app menu, or run `daylog-gui`.
Remove with `sudo apt remove daylog`.

## Run without installing

Needs Python 3 with Tk (`sudo apt install python3-tk`) and git.

```bash
python3 daylog_gui.py                      # window
python3 daylog.py 2026-12-02               # terminal report
python3 daylog.py 2026-12-02 --repos ~/code/app1 ~/code/app2 --author "your.name"
```

Options: `--full` (every URL, not de-duplicated), `--no-claude` (skip Claude sessions).

## Using the window

- **Author(s)**: git author names or emails, comma-separated (`*` = everyone; blank = `git config user.name`). Matching is case-insensitive. Needed when your commits use a different name on another PC. If nothing matches, the report lists who did commit that day.
- Pick a date with the 📅 button (or type `YYYY-MM-DD`), press **Run** or Enter.
- **Repos**: `+ Folders...` opens a multi-select dialog (git repos under a base folder); `Scan base folder` adds them all; Ctrl+A / *Select all* then *Remove selected* clears the list. The list and your selection are saved in `~/.config/daylog.json`.

## Where data comes from

| Source | Location |
|---|---|
| Browser | Brave, Chrome, Chromium `History` files under `~/.config` (copied first; the live file is locked) |
| Claude Code | `~/.claude/projects/*/*.jsonl` |
| Git | `git log --all` in the selected repos, filtered by `git config user.name` |

## How time is estimated

Browser visits and Claude messages go on one timeline. Each event owns the time until the next event, capped at 10 minutes, so time spent in both at once is counted once. A ticket seen on a Jira/Bitbucket page becomes the current task for following pages until a 45-minute idle break. Claude sessions map to the first ticket key in their title or prompts, otherwise to `Claude: <project>`. YouTube, LinkedIn and similar sites are counted as non-work (see `NONWORK` in `daylog.py`).

These are estimates. Meetings, calls and offline work are in neither source, so they show up as gaps. A long multi-topic Claude session is credited to one task.
