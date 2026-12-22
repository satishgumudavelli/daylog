# Day Log

Shows what you worked on for a chosen date, in one window:

- **Time by task**: estimated minutes per ticket (e.g. `PRIM-1234`), merged from browser activity, Claude Code sessions and Teams meetings, with a web / claude / meeting split and the number of commits.
- **Meetings**: calls and meetings you were in, read from the Teams for Linux profile from Teams used in Brave, Chrome or Chromium, and from rusty-teams.
- **PC activity**: when the PC was on or asleep (system logs) and quiet stretches with no activity, with an estimate of time actively at the PC. Ubuntu does not log screen lock, so locked time shows as quiet.
- **Editor activity**: files saved in Cursor / VS Code (their local history), per project.
- **Terminal activity**: commands from `~/.zsh_history` (needs `EXTENDED_HISTORY`) or timestamped `~/.bash_history`; tools used and notable commands. Secrets (passwords, tokens, long keys) are masked, but check before sharing a report.
- **Sites**: browser time by group (Admin panels, Jira, Bitbucket / GitHub, Docs & Drive, Chat & mail, Monitoring & infra, AI tools, Sites under test, Non-work, Other) and by site.
- **Activity highlights**: what the pages say you did: test orders, quote flows tested, admin records edited, config opened, cache flushed, pull requests, Jira tickets, logs, imports/exports, documents.
- **Searches & downloads** from the browser.
- **Browser timeline**: pages visited, de-duplicated, with idle gaps marked.
- **Tickets touched**: Jira keys found on Jira / Bitbucket pages.
- **Claude Code sessions**: sessions for that day with title, active time and your first prompts.
- **Git commits**: your commits that day in the repos you pick.

Everything is read from local files. No API calls, **no Claude tokens used**, and nothing about you is sent anywhere.

The one network use: when the window of the installed package opens, it asks GitHub for the latest release. If there is a newer one it asks you first, verifies the download's checksum and installs it with the system password dialog. The **Check for updates** button does the same on demand. Turn the check at start off with `"no_update_check": true` in `~/.config/daylog.json`. Versions before 1.6.0 have no updater and need one manual install.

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
| Browser downloads | same `History` file, `downloads` table |
| Terminal | `~/.zsh_history`, `~/.bash_history` |
| Editor | `~/.config/Cursor/User/History`, `~/.config/Code/User/History` |
| PC on / asleep | `last -x reboot`, kernel journal (`journalctl -k`) |
| Teams meetings | `~/.config/teams-for-linux/Partitions/*/IndexedDB` (snap: `~/snap/teams-for-linux/current/.config/...`, Flatpak: `~/.var/app/com.github.IsmaelMartinez.teams_for_linux/config/...`) , browser profile and `~/.local/share/rusty-teams-chrome` `IndexedDB/https_teams.*` (read-only; finished calls only) |
| Git | `git log --all` in the selected repos, filtered by `git config user.name` |

## Work / non-work sites

**Work/non-work sites...** lists the day's sites with a tick box for non-work. Ticked sites are left out of task time and shown as `Non-work / personal`. Saved in `~/.config/daylog.json` (`nonwork_domains`, `work_domains`) and applied to every day. YouTube, LinkedIn and similar start as non-work.

## Reassigning Claude sessions

**Reassign sessions...** lists the day's Claude sessions with the task chosen automatically. Type `AD-32`, or split a session by time: `09:20 AD-32, 14:00 PRIM-5841`. Saved in `~/.config/daylog.json`; press Save and re-run. By default a session follows the latest ticket key you typed in it.

In the time table, **click** any row to see its websites, Claude work, commits, meetings, editor saves and terminal commands (ticket rows also get a button to assign sessions to it), or **right-click** any row (ticket, meeting, no ticket) to count all its time under another task (e.g. UBW-8 -> UBW-16; blank = undo). Applies to that day only; saved as `task_map` (per date) in the config.

## How time is estimated

Browser visits and Claude messages go on one timeline. Each event owns the time until the next event, capped at 10 minutes, so time spent in both at once is counted once. Claude sessions or meetings that run at the same time split those minutes equally. When the sources add up to more than the time at the PC, meetings stay whole and the rest is scaled down; Each row shows its full length (whole sessions and meetings, so rows can add up to more than the day) and its `share` of the day after splitting and scaling. A ticket seen on a Jira/Bitbucket page becomes the current task for following pages until a 45-minute idle break. Claude sessions map to the first ticket key in their title or prompts, otherwise to `Claude: <project>`. YouTube, LinkedIn and similar sites are counted as non-work (see `NONWORK` in `daylog.py`).

**Cursor and Copilot** chats count like Claude sessions (`ai` in the table), so the tool works without Claude. Read-only from Cursor's `state.vscdb` and VS Code's `chatSessions` files; `--no-chats` skips them. Copilot's inline completions leave no history and are not counted, only Copilot Chat.

**Meetings** are read from the finished-call records Teams keeps (end time plus how many seconds each person was in the call). Your name is matched from the Author field (or `--me "First Last"`). Time in a meeting counts as the meeting, not as browsing. Unnamed calls show as `Meeting: unnamed call HH:MM`. Only finished calls appear, and Teams can change its storage format; if reading fails the report still works without meetings (`--no-teams` skips it).

**Commit anchors:** an event with no ticket is given the ticket of a commit you made within 90 minutes after it (Claude events only if the commit is in that session's repo; select the repo in the list).

These are estimates. Meetings, calls and offline work are in neither source, so they show up as gaps. A long multi-topic Claude session is credited to one task.
