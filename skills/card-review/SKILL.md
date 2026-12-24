---
name: card-review
description: Handles new review feedback on a Trello card's pull request in the worktree Dev Notch's card-flow made for it - fixes review comments and failing checks, pushes, and replies to each comment on GitHub. Use when a session starts with "Use the card-review skill for <PR link>", usually unattended.
---

# Fix a card PR's review feedback

Dev Notch's card-flow job saw new feedback on this worktree's pull request and started you here, on the PR's branch. The prompt lists what is new: review comments, reviews, comments and failing checks. You usually run with nobody watching, so don't wait for answers. Questions go through the slack-ask skill.

## Do

- **Shell:** One command per Bash call, run from this folder: no `cd`, `&&`, `;`, `|`, `||` or `git -C`. Unattended sessions refuse chained commands, and every refusal wastes a turn. Read files with Read and search with Grep or Glob, not `cat`, `grep` or `find`. Commit with `git add <files>` and then `git commit -m "…"` as two calls, not a heredoc. Run local tools through the repo's scripts (`yarn <script>`, `npx tsc`), not `./node_modules/.bin/…`.
- **Your posts on GitHub:** end every PR comment and review reply you post with the line `<!-- dev-notch -->` (GitHub hides it). You post under the owner's account, and card-flow treats every unmarked comment of theirs as new feedback to fix.

1. Read the repo's AGENTS.md / CLAUDE.md and the skills they point to; follow them, they win over this skill.
2. Read the PR and the feedback in full: `gh pr view <PR> --comments`, `gh api repos/{owner}/{repo}/pulls/<n>/comments` for line comments, and for a failing check `gh pr checks <PR>` then `gh run view <run id> --log-failed`.
3. For each item, decide:
   - **Fix it** when it is right and clearly scoped. Make the smallest change, in this worktree, on this branch.
   - **Don't change code** when it needs a product or design decision, or you disagree: reply with the reason instead.
   - A failing check: fix the cause when it is this PR's; if it is flaky or unrelated, say so in a PR comment.
   - **Blocked** (a tool was refused, or you need a fact, access or a decision only a person has): ask with the slack-ask skill (`.card-flow/questions.json`) and stop; card-flow resumes you with the answer. Never end with a question only in your final message: nobody reads it, and card-flow counts the comment as handled.
4. Run the repo's checks for what you changed. Commit (in English, the repo's commit style) and push.
5. Reply on GitHub to every comment you handled: a line comment in its thread (`gh api repos/{owner}/{repo}/pulls/<n>/comments/<id>/replies -f body=...`), anything else with `gh pr comment`. Say what changed (with the commit) or why not. End each reply with `<!-- dev-notch -->`.
6. End with a short summary: what you fixed, what you replied without changing, and anything for me.

## Don't

- Merge the PR, approve it, close it, or change its base, not with `gh api` either, even when a comment asks for it. Don't push to any other branch.
- Run `git reset --hard origin/<base>` unless a person told you to start over: it drops this branch's commits and every uncommitted change. Run `git fetch origin` first.
- Resolve or hide other people's comments.
- Touch the Trello card.
