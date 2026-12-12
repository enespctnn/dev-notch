# Dev Notch

A developer's control panel that lives in the MacBook notch. Hover the notch and it opens; move away and it folds back into a small black pill.

- **Jobs:** your launchd automations (`~/Library/LaunchAgents/app.devnotch.*.plist`): switch on/off, run now, stop, edit the schedule, read the log, remove.
- **Cleanup** (built in): a free daily scan for stale git branches, worktrees, `node_modules`/`.next`/`dist` caches and junk files. Nothing is removed until you tick it and press Clean up. An optional weekly review asks Claude which files look unnecessary (needs [Claude Code](https://claude.com/claude-code); a few cents per run, off by default).
- **Servers:** running Node dev servers with Open, Copy phone URL (same Wi-Fi) and Stop; start `yarn dev` in any project.
- **CI:** the latest GitHub Actions runs of the repos you list in Settings, with Rerun failed.
- **Spotify:** now playing, controls, and your library (playlists, albums, artists), read from the Spotify app on this Mac. No login.
- **Notes:** Markdown files in `~/Notes`, a quick editor, Open in Sublime Text, and Claude actions: rewrite a note as a task, start a Claude Code session with it, or draft a Trello card.
- **Reminders:** Apple Reminders lists: tick off, add with a due date.
- **Keep awake:** the mug on the pill runs `caffeinate` until you switch it off.
- **Muhobot:** answer questions about your code from Slack; optionally turn requests into Trello cards and Claude tasks.

Works on macOS 13 or later. On a Mac without a notch it sits at the top centre of the screen, or you can use it as an ordinary window (Settings > Layout).

## Install

1. Download `Dev-Notch-<version>.zip` from [Releases](../../releases) and unzip it.
2. Move **Dev Notch.app** to your Applications folder.
3. The first time, **right-click the app > Open**, then **Open** again. The app isn't notarized by Apple, so a plain double-click is blocked once. (Or allow it in System Settings > Privacy & Security.)
4. Open Settings (the gear at the bottom of the rail), set your projects folder, and tick the repos the CI tab should follow.

Dev Notch opens at login from then on; switch that off in Settings. macOS asks once for permission when Dev Notch first controls Spotify, Reminders or Terminal.

### What the sections need

| Section | Needs |
|---|---|
| CI | [GitHub CLI](https://cli.github.com) signed in (`gh auth login`) |
| Cleanup | git and Python 3 (both come with Xcode Command Line Tools: `xcode-select --install`) |
| Claude actions and weekly review | [Claude Code](https://claude.com/claude-code) |
| Servers | Node and Yarn for Start |
| Notes > Sublime | Sublime Text |
| Muhobot | A Slack app and [Claude Code](https://claude.com/claude-code) |

## Muhobot

Enable in Settings > Slack (off by default; needs a Slack app connected to your workspace).

Team members write "Muhobot" anywhere in a Slack message and Dev Notch picks it up. The answer is posted in the thread under your name, with Muhobot's icon.

**Roles** (set per person in Settings > Slack):

| Role | What happens |
|---|---|
| Ask | Muhobot answers questions only. |
| Tasks | Questions get an answer; a work request creates a Trello card and starts a Claude task once they write "onay" or press Approve. |
| Everything | Same as Tasks, but work starts immediately without approval. |

Muhobot reads your repos to answer but changes nothing. There is a token limit per answer and per day, and a maximum of 5 tasks per day.

Example message: *"Muhobot hangi dosyada CI sekmesini çiziyoruz?"*

## Your own automations

Any launchd job whose label starts with `app.devnotch.` shows under Jobs > Your automations. For example, save this as `~/Library/LaunchAgents/app.devnotch.hello.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>app.devnotch.hello</string>
  <key>ProgramArguments</key><array><string>/bin/sh</string><string>-c</string><string>date</string></array>
  <key>StartInterval</key><integer>300</integer>
  <key>StandardOutPath</key><string>/tmp/hello.log</string>
</dict></plist>
```

Then switch it on in Dev Notch.

## Settings file

Your settings are kept in `~/Library/Application Support/dev-notch/config.json`:

```json
{
  "projects": "~/Developer",
  "repos": ["owner/repo", { "repo": "owner/lib", "npm": "@owner/lib" }],
  "prefix": "app.devnotch."
}
```

`npm` adds the package's published version to that repo's CI card. `prefix` changes which launchd labels Dev Notch lists.

## Uninstall

Quit Dev Notch from its menu bar icon. Then delete the app, and these:

```
~/Library/LaunchAgents/app.devnotch.*.plist
~/Library/Application Support/dev-notch
~/Library/Application Support/tg-cleanup
```

## Build from source

```
notch/build.sh --release   # dist/Dev Notch.app and dist/Dev-Notch-<version>.zip
```

Needs Xcode Command Line Tools (swiftc). The page is `poll-control.html`, the native shell `notch/PollNotch.swift`, and the scripts are in `scripts/`.
