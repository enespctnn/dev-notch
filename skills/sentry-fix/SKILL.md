---
name: sentry-fix
description: Takes one Sentry issue from diagnosis to a pull request - reads the error, finds the cause in the repo, writes a Trello card for it with the trello-card skill (Sentry and Frontend labels, Technical when testers can't reproduce it, a checklist for testers), makes the card's branch with card-flow, fixes it and opens a PR into the repo's base branch. Unattended (Dev Notch's P1 auto-fix), it creates the card and starts the branch with Automate on, and card-flow's card-task session opens the PR. Use when Dev Notch's Sentry tab starts a session ("Use the sentry-fix skill for Sentry issue ..."), or when asked to fix a Sentry issue end to end.
---

# Sentry issue → Trello card → branch → PR

The prompt names the Sentry issue (short id and link), the repo, and the path to `card-flow.py`. It may also set the Trello list, the labels, the untestable label and the checklist language; if not: the first list picked in Dev Notch, labels **Sentry** and **Frontend**, **Technical** for issues testers can't test, and the language the trello-card skill names.

**Unattended:** when the prompt says the run is unattended (Dev Notch's auto-fix for P1 issues), nobody is watching. Never ask or wait; follow the unattended lines below. The prompt then carries the latest event (stack trace, tags, URL). Use the Sentry tools (`mcp__sentry__*`, read-only) for more: breadcrumbs, other events, tags across users, the trace or replay. If they aren't there or ask for a sign-in, work from the prompt's event.

**Shell, when unattended:** One command per Bash call, run from this folder: no `cd`, `&&`, `;`, `|`, `||` or `git -C`. Unattended sessions refuse chained commands, and every refusal wastes a turn. Read files with Read and search with Grep or Glob, not `cat`, `grep` or `find`. Commit with `git add <files>` and then `git commit -m "…"` as two calls, not a heredoc. Run local tools through the repo's scripts (`yarn <script>`, `npx tsc`), not `./node_modules/.bin/…`. Read the base branch with `git show origin/<base>:<path>` and `git ls-tree`, not by checking it out.

**Your posts on GitHub:** end every PR comment and review reply you post with the line `<!-- dev-notch -->` (GitHub hides it). You post under the owner's account, and card-flow treats every unmarked comment of theirs as new feedback to fix.

## 1. Diagnose

- Read the issue: with the Sentry tools when you have them (the latest event's stack trace, breadcrumbs, request, and tags: browser, OS, device, URL; how many users and events; first and last seen), else from the event in the prompt.
- Find the cause in the repo: read the code the stack trace points to, on the base branch (`git fetch` first; the repo's AGENTS.md names the base, e.g. `origin/test`). Don't edit the main checkout.
- Decide whether testers can reproduce it. It is **not testable** when it only happens on a specific device, browser version, OS, network condition, race or third-party failure that a tester can't set up on purpose.
- Tell me in a few lines: what happens, who it hits, the cause, the fix you plan, and whether it's testable. If the cause is unclear, or it isn't worth fixing (bots, extensions, third-party noise), say so and stop here: no card.

## 2. Trello card

Create it with the **trello-card** skill, which makes you a member and gives back the task id `#<card id>`:

- **Title:** plain, what the user sees (e.g. "The submit button on the application form sometimes does nothing").
- **Description:** what happens and where, how many users and since when, the Sentry short id and link (another Mac's Auto-fix finds the card by the short id); then a short "Technical note" with the cause and the fix for developers. Unattended, the technical note is the brief the card-task session builds from, so name the files and the change.
- **Labels:** Sentry, Frontend, plus Technical when it is not testable.
- **Checklist "Test"** (only if something is testable): steps a tester can follow, with no technical words: which page, what to do, what should happen. One check per item. When it isn't testable, add no checklist; the Technical label tells testers why.
- **Attachment:** `"url": "<sentry link>", "url_name": "Sentry <short id>"`.

With someone watching, show the draft first and create it once I say yes. Unattended, create it without asking.

## 3. Branch

```sh
<card-flow.py> --start <card id> --repo <repo> --title "<short English title>"             # with me
<card-flow.py> --start <card id> --repo <repo> --title "<short English title>" --automate  # unattended
```

The title becomes the branch name, so write it in English (3 to 6 words) whatever language the card is in. This makes `#<card id>-<title-slug>` from the repo's base branch in its own worktree and adds the card to Dev Notch's Tasks.

**Unattended, stop here.** With Automate on, card-flow's next poll starts the card-task session that makes the fix and opens the PR into the base branch, and review comments and failing checks on that PR go to card-review sessions. End with the card link, the branch, and the cause in two lines.

## 4. Fix and PR (with me)

Work in the worktree path `--start` printed.

- Make the smallest fix for the cause. Follow the repo's AGENTS.md / CLAUDE.md and its skills; run its checks (lint, type check, tests) for what you change.
- Commit and push the branch, then open a PR into the base branch titled `fix: #<card id> <imperative English summary>` (translated, never the card's own title when it's in another language), with `--assignee @me` and the repo's existing labels that fit (`gh label list`: bug, plus testing when you added tests; never create one), with the Sentry link, the cause and how to test in the body. Follow the repo's PR rules if it has any. **Draft when it must wait:** if the PR can't be merged until something outside the code is done (files uploaded to the CDN, links or copy still to come, a backend or env change first), open it with `--draft` and start the body with a bold line `**Draft until <what>.**` followed by exactly what is missing and where it goes (file names, the CDN path, the format), and what breaks until then.
- Never merge the PR. Tell me the card and PR links when done.
