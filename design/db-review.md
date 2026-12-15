# Dev Notch and its database: review (Dec 2026)

Enes asked: what else belongs in the database, how it ties to a signed-in account, how to prepare for several developers, optimistic updates in the panel, and keeping only what the app needs (ids and references, no whole conversations, no leaks).

## Where things stand now

`dev-notch/dev-notch.db` (SQLite, `scripts/notchdb.py`) holds:

| Table | What | Kept |
|---|---|---|
| `claude_usage` | one row per Claude call: source, label, session id, tokens, cost, time | all; no prompts, no answers |
| `notifications` | the Notifications tab | seen ones before Monday go; 500 past 1000 |
| `job_log` | every job's output line by line (`capture()`), secrets masked (`scrub`) | 30 days |
| `records` | the Slack assistant's asks (`assistant`), to-do automation runs (`todo-rules`) | all; message, answer and title text only on the newest 100 |

Lost in the move: Muhobot's Activity list (the asks before Dec 15, 00:17). A job ran on the new code before the import. Today's counts and waiting requests were not touched.

## 1. What else should move into the database

| Now | Move? | Why |
|---|---|---|
| `cards.json` (44 KB, three writers, lock file) | **Done, Dec 15** | It was found emptied twice. One row per card (its JSON), only changed rows written, in a transaction, and never all cards at once. |
| `queue.json` (52 KB) | **Done, Dec 15** (24 KB; long prompts dropped from finished jobs) | Same writers as cards. Its `done` history keeps each session's full prompt (up to 3.5 KB, with Slack replies): keep id, kind, card, sid, state and times only. |
| `sentry-autofix.json` | Yes | A record of fixes: issue id, card, sid, by. |
| localStorage `pc-note-seen` | Yes | Seen becomes a column on `notifications`, so trimming and the bell agree. |
| `config.json`, `todo-rules.json`, `automerge.json`, `jobs.json`, `trello-card.md` | No, stay files | Settings people may edit by hand; candidates for account sync (section 2). |
| `assistant-memory.json` | No | Sensitive notes about people: stays local, never synced. |
| Caches: `todos.json`, `slack-users.json`, `slack-groups.json`, `spotify-meta.json`, `sentry-rank.json`, `skills-*.json` | No | Rebuilt from their source; a database adds nothing. |
| Keychain secrets | Never | Stay in Keychain. |

## 2. A signed-in account

- **What it's for:** your settings on another Mac or after a reinstall, and later a team view. Not logs: they stay on the Mac that wrote them.
- **What syncs:** config without secrets, Notch bar and header layout (`pc-pill`, `pc-head`, `pc-rail`, `pc-tabs`), job schedules, to-do and auto-merge rules, the assistant's permissions. Never tokens, Keychain items, memory notes, logs or usage.
- **How:** Supabase (Postgres with Google sign-in, macOS supported through the browser flow). The SQLite file stays the source on each Mac; a `sync` table lists what goes up, and only those rows travel, tagged with the account id.
- **Cost of the choice:** data leaves the Mac for the first time, and the repo gains a hosted dependency. It conflicts with "everything local and free", so it needs your yes. Supabase's free tier was not checked against its pricing page.

## 3. Several developers

What breaks today when two people run Dev Notch on the same Trello board and repos:

1. **Two Macs act on one card.** Both card-flow jobs see "Not Approved" and both start a fix round. Fix: a card belongs to the person who started it. card-flow acts only on cards where that person is a Trello member, or on cards it claimed (`owner` on the card, later a shared row). This works without a server.
2. **Two assistants answer one message.** Each has its own nick, so a message only calls one. Keep nicks unique; the switch could warn when another workspace user already uses the name.
3. **Auto-merge rules on two Macs** merge the same PR twice (harmless) or race. Rules should carry an owner; only the owner's Mac runs them.
4. **Team view later:** with accounts, a shared table of "who runs what" (claimed cards, running sessions, cost per person) feeds a Team pane. Only ids, states and totals go up.

Now: (1) as a rule in card-flow and the skills. Later: (3) and (4) once accounts exist.

## 4. Optimistic updates in the panel

Today most actions run a script, wait, then reload (`loadJobs()` after a switch, `renderTodos()` after a to-do change). With the database, the panel can show the change at once and roll back on failure:

- **Good fits** (one field, easy to undo): job on/off, Automate, to-do done/snooze, mark read, notification level, Approve/Reject, Stop, rule switches.
- **One helper:** `optimistic(apply, run, undo)` applies the change and redraws, runs the command, and on a non-zero exit undoes it with a toast saying what failed.
- **Not optimistic:** anything that creates or deletes (New task, Remove job, Delete permanently), anything two presses guard, and Redeploy. They keep their wait.
- **Reads:** the panel already polls cheaply (a stamp file for notifications, the database file's mtime for job logs); keep that pattern instead of opening the database on every poll.

## 5. What the database keeps (no leaks)

Rules for every table, now enforced in `notchdb.py`:

- **References, not content:** ids (card short link, session id, Slack ts and link, PR URL), states, counts, times. No prompts, no transcripts, no answers beyond the newest 100 Activity rows that the Activity pane shows.
- **Secrets masked on the way in** (`scrub`): Slack, GitHub and Anthropic tokens, Bearer headers, and `token=`, `key=`, `secret=` and `password=` in URLs.
- **Retention:** job logs 30 days, notifications as before, usage without limit (it's only numbers).
- **Still to fix:** `cards.json`'s Slack answers, which already go once the card is deployed.

## Suggested order

1. ~~Cards and queue into the database~~ (done, Dec 15).
2. ~~Optimistic helper and the switches above~~ (done, Dec 15).
3. ~~Card ownership rule for several developers~~ (done, Dec 15: Trello members decide; Sentry Auto-fix looks for an existing card first).
4. Accounts and settings sync, if you want them (needs your yes on a hosted service). **Enes's pick, Dec 15, 2026: GitHub identity, no server.** Your `gh` login is the account and your GitHub orgs are the team; no Supabase, no hosted service, nothing leaves the Mac beyond the calls Dev Notch already makes. The team state stays in Trello and GitHub (card members, the `🤖 working` label, PR assignees). Settings don't sync between Macs. Every piece of data has a class: local only (logs, usage, assistant memory, Keychain), personal (settings, rules, layout) or team (only ids, states and owners, kept in Trello or GitHub).
