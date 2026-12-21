---
name: trello-card
description: Creates a Trello card on the team board with you as its member and the right labels, and gives back its task id as #<card id> (the card's 8-character short link), the id branches, commits and PR titles use. Can also start the card's branch in its repo (from a repo label, per your team settings). Use when asked to "open a Trello card", "create a task for X", or when another skill needs a card for its work. Not for jobs that already have a card.
---

# Create a Trello card

Cards are created with Dev Notch's `card-flow.py` (on the PATH; also `~/.local/bin/card-flow.py`). It uses the board in Dev Notch's config and your own Trello sign-in, and always adds you as the card's member.

## 1. Draft

Write the card in your team's language: the Language section of your team settings, `~/Library/Application Support/dev-notch/trello-card.md`, else English.

- **Title:** plain, what the work is or what the user sees (e.g. "Banner links in the card list don't open").
- **Description:** what and where, why it matters, and any links (Sentry, Figma, PR, Slack). Add a short "Technical note" when a developer needs the cause or the plan.
- **Reach** (in the description, for a change in the product): trace everything that shares the changed code or data as a user or tester meets it (screens, texts, notifications, analytics events), and write three short lines: *Changes:* what this card changes; *Changes with it:* what updates on its own because it shares the code or data (or "none"); *Checked, unchanged:* where the same thing appears and stays as it is. It tells the tester what to look at and the team what the card does not touch.
- **List:** leave `list` out to use the first list picked in Dev Notch, unless told otherwise.
- **Labels**, by exact name, from the Labels section of your team settings, `~/Library/Application Support/dev-notch/trello-card.md` (kept out of the repo). Pick the ones that fit; never invent one. With no settings file, use only labels the caller names.
- **Checklist "Test"** (optional): steps a tester follows, no technical words, one check per item. Leave it out when the work isn't testable (use the Technical label).

When someone is watching, show the draft and create it once they say yes. When the prompt says the run is unattended, create it without asking.

## 2. Create

```sh
card-flow.py --new-card <<'EOF'
{"name": "...", "desc": "...", "labels": ["Frontend"],
 "url": "<optional link to attach>", "url_name": "<its name>",
 "checklists": [{"name": "Test", "items": ["...", "..."]}]}
EOF
```

It prints `{"short": "<card id>", "url": "...", "missing_labels": [...]}`. The task id is `#<short>` (e.g. `#Ab12Cd34`). Report any `missing_labels`: those names aren't on the board, so the card doesn't have them.

## 3. Branch (only when asked, or when the caller's skill says so)

The repo comes from the card's repo label, through the Repos table in `~/Library/Application Support/dev-notch/trello-card.md`.

```sh
card-flow.py --start <short> --repo <repo> --title "<3 to 6 English words>" [--automate]
```

This makes `#<short>-<english-slug>` from the repo's base branch (the settings file names it when it isn't the default) in its own worktree under `<repo>-cards/`, and adds the card to Dev Notch's Tasks. `--automate` turns Automate on: card-flow's next poll starts a headless session with the card-task skill, which builds the card and opens the PR into the base branch; review comments and failing checks on that PR then go to card-review sessions on their own.

With no label in that table, skip the branch and say so.

## 4. Report

The task id `#<short>`, the card link, its labels, and the branch and worktree if you made one.
