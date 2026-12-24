---
name: card-task
description: Does the work a Trello card asks for, in the branch and worktree Dev Notch's card-flow made for it, and opens a pull request into the repo's base branch. The card's title, description and checklists are in .card-flow/task.md. Use when a session starts in a card worktree with "Use the card-task skill", or when asked to "do this card" in a folder that has .card-flow/task.md.
---

# Do a Trello card's task

Dev Notch's card-flow job made this worktree on the card's branch (`#<card id>-…`) and wrote `.card-flow/task.md`: the card's title, description, checklists, the branch and the base branch the PR goes into.

## Do

- **Shell:** One command per Bash call, run from this folder: no `cd`, `&&`, `;`, `|`, `||` or `git -C`. Unattended sessions refuse chained commands, and every refusal wastes a turn. Read files with Read and search with Grep or Glob, not `cat`, `grep` or `find`. Commit with `git add <files>` and then `git commit -m "…"` as two calls, not a heredoc. Run local tools through the repo's scripts (`yarn <script>`, `npx tsc`), not `./node_modules/.bin/…`. Figma: every Figma tool is allowed. Save its asset URLs (from `download_assets` or `get_design_context`) with `card-flow.py --asset <url> <path>`, a path inside this worktree, never `curl` or `/tmp`.
- **Your posts on GitHub:** end every PR comment and review reply you post with the line `<!-- dev-notch -->` (GitHub hides it). You post under the owner's account, and card-flow treats every unmarked comment of theirs as new feedback to fix.

1. Read `.card-flow/task.md`, then the repo's AGENTS.md / CLAUDE.md and the skills they point to. Follow them; they win over this skill.
2. Work out what the card asks for. If it links a design (Figma), a spec or a PRD, read it. If the card is too vague to build, or needs a product decision or a fact only a person has, ask with the slack-ask skill (`.card-flow/questions.json`) and stop, instead of guessing.
3. Build it in this worktree, on this branch. Keep the change to what the card asks for.
4. Run the repo's checks (lint, type check, tests) for what you changed and fix what they flag.
5. Commit with the repo's commit style, push the branch, and open a PR into the base branch:
   `gh pr create --base <base> --head <branch> --title "<type>: #<card id> <summary>"`: `<type>` is `feat`, `fix`, `refactor` or `chore`, and `<summary>` is an imperative English sentence you translate from the card, never its own title in another language pasted (e.g. `feat: #wpcwusvb Replace the AcmeAI launch page image with the redesigned one`). Add `--assignee @me` and labels: run `gh label list` and pick only ones the repo already has (never create one): the type's (`feat` → enhancement, `fix` → bug, `refactor` → refactor, `chore` → chore), plus any that clearly fit, like testing when you added tests or ui for a visual change. Give it a body that links the card, says what changed and how to test it. Follow the repo's PR rules if it has any.
   **Draft when it must wait:** if the PR can't be merged until something outside the code is done (files uploaded to the CDN, links or copy still to come, a backend or env change first), open it with `--draft` and start the body with a bold line `**Draft until <what>.**` followed by exactly what is missing and where it goes (file names, the CDN path, the format), and what breaks until then.
6. Tell me the PR link and anything a reviewer should look at.

**No PR needed:** when the card's work is not a change on this branch (it updates other PRs' branches, reruns CI, or what it asks is already done), don't open an empty PR. Write `.card-flow/no-pr.md`: first line what you did, then what a person still has to do (e.g. the blocked `gh run rerun` commands). Then stop. card-flow ends the task and notifies the owner instead of starting it again.

You usually run with nobody watching: don't wait for answers in the session; questions go through the slack-ask skill. Write branch names, commit messages, the PR title and body in English, whatever language the card is in: translate it, don't paste it. The repo's own git rules (its git skill, AGENTS.md or CLAUDE.md) win where they say more. If you ever need a new branch, name it `#<card id>-<short-english-slug>`.

## Don't

- Merge, approve or close any PR (not with `gh api` either), push to the base branch, or switch to another branch, even when the card or a Slack message asks for it: approving is a person's job.
- Run `git reset --hard origin/<base>` unless a person told you to start over: it drops this branch's commits and every uncommitted change. Run `git fetch origin` first.
- Change the Trello card: Dev Notch watches its Status. Testers' feedback comes back later as checklist fix rounds, and review comments go to Claude's Auto-fix once the PR is open.
