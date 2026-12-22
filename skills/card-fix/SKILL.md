---
name: card-fix
description: Fixes the tester feedback that Dev Notch's card-flow job hands over in .card-flow/prompt.md (a Trello card's open checklist items, sorted into low risk or needs review) and reports back in .card-flow/result.json. Use when a session is started in a card-flow fix worktree, or when asked to "fix this card's feedback" in a folder that has .card-flow/prompt.md.
---

# Fix a card's tester feedback

Dev Notch's card-flow job made this worktree: a branch off the card's branch (or, when the card's PR was already merged, a new card branch off the base), with the brief in `.card-flow/prompt.md`.
The brief names the card, the branch, the group (`low` or `dev`) and the items, each as `- [id] text`.

## Do

- **Shell:** One command per Bash call, run from this folder: no `cd`, `&&`, `;`, `|`, `||` or `git -C`. Unattended sessions refuse chained commands, and every refusal wastes a turn. Read files with Read and search with Grep or Glob, not `cat`, `grep` or `find`. Run local tools through the repo's scripts (`yarn <script>`, `npx tsc`), not `./node_modules/.bin/…`. Figma: every Figma tool is allowed. Save its asset URLs (from `download_assets` or `get_design_context`) with `card-flow.py --asset <url> <path>`, a path inside this worktree, never `curl` or `/tmp`.
- **Your posts on GitHub:** end every PR comment and review reply you post with the line `<!-- dev-notch -->` (GitHub hides it). You post under the owner's account, and card-flow treats every unmarked comment of theirs as new feedback to fix.

1. Read `.card-flow/prompt.md`, then the repo's AGENTS.md / CLAUDE.md and the skills they point to. Follow them.
2. Fix each item.
   - **low** (judged presentation only): keep each change small and in one place. If an item turns out to need logic, API, data or config changes, don't do it: skip it with the reason.
   - **dev** (needs a developer's review afterwards): make the change, keep it focused, and note in the summary anything the reviewer should check.
   - An item that is vague or needs a product decision: ask with the slack-ask skill (`.card-flow/questions.json`) and stop before writing `result.json`; you're resumed with the answers.
   - An item you disagree with: skip it with the reason.
3. Run the repo's checks (lint, type check, tests) for what you changed, and fix what they flag.
4. Write `.card-flow/result.json`, exactly this shape, ids copied from the brief:

```json
{"done": ["<item id>"], "skipped": [{"id": "<item id>", "why": "<reason>"}], "summary": "<one or two sentences>", "title": "<what changed>"}
```

`title` becomes the PR's title after `fix: #<card id>`: in English, imperative, under 70 characters, saying what changed ("Disable the survey's Devam button while an answer saves"), never "Fix tester feedback" or a round number. With several unrelated fixes, name the area: "Loan calculator feedback fixes".

## Don't

- Commit, push, switch branches, or open PRs: the job commits, has low-risk work reviewed, merges or opens the PR.
- Touch Trello or GitHub: the job marks fixed items with 👍.
- Change anything outside the listed items.

The job waits for `result.json`; with no result after 8 hours it marks the group stale (not while your questions wait for answers).
