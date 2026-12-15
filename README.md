# Dev Notch

A developer's control panel that lives in the MacBook notch. Hover the notch and it opens; move away and it folds back into a small black pill.

Jobs and Claude are always there; every other product can be installed or uninstalled in its own Settings section (uninstalling also removes its background jobs). Every product starts installed.

- **Jobs:** the launchd jobs Dev Notch made (Cleanup, skills review, card-flow, scheduled Claude prompts): switch on/off, run now, stop, read the log, remove, and set the schedule: every N minutes, hours or days, at set times on chosen days (several allowed), or only at login.
- **GitHub** (built in, off until you switch one on): automations that merge open PRs in any of your GitHub repos. New automation walks you through it step by step: the repo, the branch its PRs go into, which PRs (all, Trello card branches, certain authors, a label), when they're ready (the card reaches a Status such as Approved, every check passed, a reviewer approved), how to merge, how often to check, and optionally approving as you and a deploy hook kept in Keychain. Tabs for your automations, every open PR with what it still waits for, and a log of merges. Free (`gh` and Trello only); each automation checks on its own schedule (every few minutes, hourly, or at set times on chosen days), and isn't listed under Jobs; drafts are never merged and branches are left in place. Automations can also ask reviewers (Copilot too), label PRs by their title's type and update branches that fell behind. The tab is named GitHub. Its Pull requests pane lists every open PR in your repos with GitHub-style filters (yours, review requested, repo, author, label, review, checks, draft), and a PR's sheet can switch on auto-merge for just that PR, request reviewers or Copilot, update its branch, or have Claude review it. A Releases pane, where you pick the repo and its branches, shows, per repo, what the next release carries and its version, opens or updates the release PR with a grouped summary, and merges it with two presses once its checks pass. Write with Claude (about $0.50) runs the bundled release-pr skill, which reads the diffs and writes one line per task; only the optional release review uses Claude (about $0.40).
- **Deployments**: every Vercel project your Vercel CLI is signed in to (`vercel login`), one row each by team, with its last successful deployment, its status and a ⋯ menu of links. Read only.
- **Sentry** (Settings > Sentry: add the Client ID of a public OAuth app you make once in Sentry's Developer Settings, then Sign in with Sentry; or paste an auth token): one project's unresolved errors from the last 14 days, scored for free by users affected, events and how recently they happened, and grouped P1–P4. Rank with Claude (or a daily job, off by default) sets the priorities with a reason; with Sentry for Claude connected it looks into unclear issues with Sentry's read tools (up to $0.60 a ranking), else it ranks from the list alone for a few cents. Fix with Claude starts a session that diagnoses the error, drafts a Trello card (asking before it creates it), makes the card's branch, fixes it and opens a PR; Auto-fix now does the same for one issue unattended. Auto-fix (a menu in the Sentry tab where you pick any of P1–P4, also in Settings > Sentry; off by default; Claude tokens per issue) does it on its own: every 10 minutes, up to 2 new issues of the picked priorities, highest first, get a Trello card and a branch with Automate on, and the card's task opens the PR into the repo's base branch. Settings > Sentry > Sentry for Claude connects Sentry's MCP server to Claude Code (one sign-in with `/mcp`), so fix sessions can read breadcrumbs, other events, traces and replays, read-only; the Sentry tab warns when Auto-fix is on without it. Each issue's Fix column shows its session (Queued, Fixing, Done, Failed); click it to open the session.
- **Cleanup** (built in, its own window: Open Cleanup in its job's row, or Clean up… in the menu bar menu): a free daily scan for stale git branches, worktrees, `node_modules`/`.next`/`dist` caches and junk files, shown as one list you filter: Ready to delete (safe right away), Needs a check, Changed lately or Kept, plus kind, size, age and search. Items that need a check can also be reviewed one at a time with Keep or Remove. Nothing is removed until you tick it and press Move to Trash or Delete permanently. An optional weekly review asks Claude which files look unnecessary (needs [Claude Code](https://claude.com/claude-code); a few cents per run, off by default).
- **Servers:** every dev server, FastAPI app and Docker Compose file in your projects folder, with Start, Stop, Open, its log, and a QR code to open it on your phone (same Wi-Fi). Links elsewhere in the panel have the same QR button, with Copy image and Share.
- **Spotify:** now playing, controls, and your library (playlists, albums, artists), read from the Spotify app on this Mac. No login.
- **Waiting on you:** a bell with a count in the notch bar and in the header lists what your automations need from you: Claude's questions for you, answered right there, task requests from your Slack assistant to approve, Slack questions waiting for replies, tasks that ended without a PR and new pull requests, each with its one action. A task's sheet tells its story as a timeline, with a link at every step.
- **Usage:** what every Claude call Dev Notch makes costs, kept in a local SQLite database (with the notifications, job logs and the Slack assistant's activity): the Slack assistant's answers, card tasks, fix rounds, PR review fixes, Sentry fixes and ranking, and the weekly reviews. An Overview with totals, cost per day by source and a table per source, and a Calls log with each call's tokens, cost and time, for today, 7 or 30 days.
- **Notifications:** hover the bell for a preview of what's new and what waits on you; click it (or All notifications) for the Notifications page: sources on the left (Claude tasks, GitHub, your Slack assistant, to-do automations and each job), the feed on the right, and each entry opens its details with its action (Open task, Open in Pull requests, Open Activity, Cleanup now, Open job). GitHub tells you only what needs you: merges by your automations, auto-merges that ended, automatic release PRs and Claude's verdicts. Settings > Notifications sets each source to Off or In Dev Notch, and on which weekday viewed ones are cleared (Monday unless you pick another); a job's own sheet in Jobs sets it too. A new one shows as a macOS notification at the top right (macOS asks once for permission), and clicking it opens its details.
- **Slack:** your Slack to-dos and saved-for-later messages: tick them done, add one, snooze, set a due date, open a Claude session or make a Trello card from one. Automations act on new to-dos (notify you, make a Trello card, open a Claude session) and a 9:00 digest sums up the day. Your Slack assistant (the Slack tab's Assistant pane, off by default; you give it a name, like alibot, and an icon) answers Slack messages that call it by that name, in their thread, as you, with its own workspace emoji: questions about your repos, read-only. Each person gets a role there: Ask (answers only), Tasks (a request for work becomes a Trello card and a Claude task once you write "onay" in the thread or press Approve) or Everything (it starts right away); the card's questions then come back to the same thread. With Memory on (off by default), people you allow can ask it to remember how to address them, kept for them only; anything else they want kept waits for your OK, and the Assistant pane lists every note to edit, remove, reset or change in your own words with Claude. It also knows what it can do and who may do what from your settings, always current; permissions are never kept in memory and change only in Dev Notch. Claude tokens per answer, capped per answer and per day, and at most 5 tasks a day. Free; it needs a small Slack app of your own (Settings > Slack walks you through it).
- **Claude:** Claude Code sessions, the ones Dev Notch started or all that are running (click one to open it) and graphs of token use: per day for 14 days, today by hour, and per project and model for 7 days. It only reads `~/.claude`.
  - **Tasks** (New task starts the quiz): pick one of your Trello cards (from the lists you set in config.json), then a repo (taken from the card's label when it can be) and an existing or new `#cardId-title` branch, with an optional `-preview` push for a Vercel preview; Dev Notch makes a worktree for it and watches the card's Status. Watched cards are a filterable table grouped by stage: needs fixing, with testers or reviewers, in progress, approved. Sign in with Trello in Settings > Trello and pick your board and lists; the token stays in Keychain. With Automate on, a card turning Not Approved starts a fix round: Claude sorts the open checklist items into low risk and needs review and fixes each group on its own branch; low-risk fixes are reviewed by Claude, merged and pushed, the rest become a PR for you, and fixed items get 👍. How Claude fixes them is the `card-fix` skill (in `skills/`), which Dev Notch links into `~/.claude/skills`, so you can tune it like any other skill. The `trello-card` skill, linked the same way, creates a card from any Claude session with you as member and gives its `#cardId`. Its board's labels and which repo each repo label means go in `~/Library/Application Support/dev-notch/trello-card.md` (Labels, and a Repos table of label → repo folder), so they stay out of the skill. Each automated card can keep the default (a round starts as soon as it's flagged) or get its own schedule: at most every N hours, or at set times on chosen days. Once the card's branch has an open PR, new review comments and failing checks start a Claude session that fixes them, pushes and replies on GitHub (the `card-review` skill). If a card's task session ends without opening a PR, it starts once more to finish the work; after that the card's sheet says so and has Start the task again. A card's Stop ends its queued and running Claude sessions and its automation; once git shows a task's branch merged and deployed to production with clean worktrees, its worktrees and Claude logs go to the Trash and its local branches that GitHub already has are deleted, on their own. When a card task or fix round needs a person's answer, Claude writes small questions and stops instead of guessing (the `slack-ask` skill): Dev Notch posts them on Slack as you, starting with your assistant's icon and name, tagging each person with their questions numbered, in the channel or thread you picked in New task's Questions step (suggested from channels named after the card). With no channel picked, the questions are yours: they wait in the notch's bell with an answer box each, and Send answers resumes the session. Questions meant for you (your Claude's own access or permissions, say) never go to the channel either: they come to the bell, the rest go to Slack, and the session resumes once both are answered. It polls the thread for free and resumes the same session with the replies once everyone answered (or you write "devam"). The card's sheet links every question round to its Slack message. How many sessions run at once is Settings > Claude > Sessions at once (suggested from your Mac's memory: 2 on 16 GB; a card task takes 2, a fix round 1). You pick where Claude runs (Claude app, Terminal or Background), and each fix group or Auto-fix has Open in Claude / Open in Terminal to jump to its session.
  - **Skills:** every Claude Code plugin, skill, agent and slash command on this Mac (your organization's, from marketplaces, and your own), with labels for duplicate installs, size, tokens added to every session and use in the last 30 days, and a filter for Claude's picks or skills unused for 30 days. A weekly review (built in, off by default; about $0.20 a run) asks Claude which ones to remove, merge, simplify or improve. Disable, Uninstall and Improve with Claude are one click away; nothing changes unless you press them. Improve uses the `skill-improve` skill and shows the change before making it.
- **Keep awake:** the mug on the pill runs `caffeinate` until you switch it off.

The closed notch bar shows what you pick, in your order, left or right of the camera: press Edit on the live preview in Settings > General > Notch bar and drag them around, or switch them in the menu bar menu: Spotify, Claude Code's mascot, walking while Claude Code is working, tasks to fix, jobs, dev servers and keep awake. It widens to fit. Hover an item to see what it is; click it to act (play/pause, keep awake on/off, or open its section). Hovering elsewhere opens the panel, with Spotify and the mug gliding into place. The top of the open panel has its own layout, set the same way in Settings > General > Open panel.

Works on macOS 13 or later. On a Mac without a notch it sits at the top centre of the screen, or you can use it as an ordinary window (Settings > General > Layout). As a window it is a regular Mac app: a Dock icon, ⌘-Tab, the menu bar with the usual shortcuts (⌘, Settings, ⌘R Refresh, ⌘F Find, ⌘W, ⌘M, ⌘H, ⌘Q), ⌘1–9 for the tabs, full screen from the green button or ⌃⌘F, and a layout that fits any window size, with text that grows on big screens (⌘+/⌘−/⌘0 to adjust).

## Install

1. Download `Dev-Notch-<version>.zip` from [Releases](../../releases) and unzip it.
2. Move **Dev Notch.app** to your Applications folder.
3. The first time, **right-click the app > Open**, then **Open** again. The app isn't notarized by Apple, so a plain double-click is blocked once. (Or allow it in System Settings > Privacy & Security.)
4. Open Settings (the gear at the bottom of the rail), set your projects folder.

Dev Notch opens at login from then on; switch that off in Settings. macOS asks once for permission when Dev Notch first controls Spotify or Terminal.

### What the sections need

| Section | Needs |
|---|---|
| Cleanup PR labels, Tasks review fixes | [GitHub CLI](https://cli.github.com) signed in (`gh auth login`) |
| Cleanup | git and Python 3 (both come with Xcode Command Line Tools: `xcode-select --install`) |
| The Claude section, Claude actions and weekly reviews | [Claude Code](https://claude.com/claude-code) |
| Servers | Node and Yarn for Start |
| Slack tab, Tasks' Slack questions, Slack assistant | A Slack app of your own (user scopes `todos:read`, `todos:write`, `chat:write`, `channels:history`, `groups:history`, `im:history`, `channels:read`, `groups:read`, `users:read`, `usergroups:read`, `search:read`, `emoji:read`) |

## Your own automations

Jobs lists only what Dev Notch made. To run something on a schedule, make a scheduled Claude prompt (New scheduled Claude prompt, under the Jobs table: read only or allowed to edit files, with a model you pick; each run uses tokens and the answer goes to its log); other launchd jobs keep running but aren't listed.

## Settings file

Your settings are kept in `~/Library/Application Support/dev-notch/config.json`:

```json
{
  "projects": "~/Developer",
  "prefix": "app.devnotch."
}
```

`prefix` changes which launchd labels Dev Notch lists.

## Uninstall

Quit Dev Notch from its menu bar icon, the cat peeking over a ledge. Then delete the app, and these:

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
