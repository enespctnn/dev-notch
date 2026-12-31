---
name: release-pr
description: Opens, or corrects the open, release pull request from a repo's release branch (test, staging, prep) into its production branch, titled "<prefix> vX.Y.Z" with the next version after the last release and a summary of what it carries, one line per task, grouped by change type. Use when Dev Notch's Releases pane starts a session with "Use the release-pr skill", or when asked to open or fix a release PR.
---

# Open or correct a release PR

Opens **one PR from the release branch into the production branch**, or corrects the one already open. It only reads history and opens or edits the PR: never merge it, never push to either branch, never create commits.

## Inputs

The prompt gives the repo (`owner/name`), the production branch (`<base>`, usually `main`), the release branch (`<release>`), the title prefix (`<prefix>`, the text before the version, for example `Web v`) and the bump (`auto`, `patch`, `minor` or `major`; auto when not given). Dev Notch reads these from its Releases settings. Without a prompt, read them from the current repo's AGENTS.md or CLAUDE.md (a Release line such as `` `staging` → `main`, `Admin` ``), else ask.

## Shell

One command per Bash call: no `cd`, `&&`, `;`, `|` or `||`. Run every `gh` with `-R <repo>`. Work in a throwaway blobless clone in the current folder, never in the user's own checkouts:

```bash
gh repo clone <repo> rel -- --filter=blob:none --no-checkout -q
```

then run every `git` as `git -C rel …`.

## 1. Check

```bash
git -C rel fetch origin --prune
gh pr list -R <repo> --base <base> --head <release> --state open --json number,title,url,body
git -C rel log --oneline origin/<base>..origin/<release>
```

- A `<release>` → `<base>` PR is open: keep it and check it against steps 2 to 4. Never open a second one.
- `origin/<base>..origin/<release>` is empty: stop, there is nothing to release.

## 2. Next version

Read the merged release PRs (`gh pr list -R <repo> --base <base> --head <release> --state merged --limit 30 --json number,title`). Count only titles that start with `<prefix>` and end in `X.Y.Z`; take the **highest** version, not the newest. Never fill gaps in the numbering.

- `patch` → `X.Y.(Z+1)`.
- `minor` → `X.(Y+1).0`, `major` → `(X+1).0.0`.

`auto` → you pick, once you have read what changed (step 3), from what it does for the product and never from the commit prefixes:

- patch: fixes, dependency bumps, chores and additions to what exists. Almost every release, even one full of `feat:` work.
- minor: a new product or user flow, a site-wide layout change, a product removed.
- major: a redesign or rebuild of the whole product.
- Unsure between two: the smaller.
- A PR is already open: keep the version in its title when it is a patch, minor or major step from the highest release, unless what it carries now needs a bigger bump. Never lower it.

Given `patch`, `minor` or `major`, use it even when another would fit, and say so in the report.

## 3. What changed

Walk the PRs merged into `<release>` since `<base>`: `git -C rel log --first-parent --merges --format='%H %s' origin/<base>..origin/<release>`.

- Skip merges from `<base>` itself (back-merges).
- A PR's commits are `git -C rel log --no-merges --format='%s%n%b' <H>^1..<H>^2`.
- Its task id is the leading `#xxxxxxxx` of the branch name, else the one its commits carry. With none, it goes under `dependencies:` for dependency bumps, otherwise `other:`.
- Commits on `<release>` outside any PR (`git -C rel log --first-parent --no-merges origin/<base>..origin/<release>`) go under their task id, or `other:`.

Group by task id; a task with several PRs is one entry. Put each task under **one** type, from the conventional-commit prefix of its first commit: `feat:`, `fix:`, `refactor:`, `style:`, `chore:`; dependency bumps under `dependencies:`; the rest under `other:`. Sections in that order, empty ones left out; tasks in the order they first landed. Read the diff (`git -C rel diff --stat origin/<base>...origin/<release>`, then files) where a message is unclear.

## 4. Title and body

Title: `<prefix><version>`, exactly.

```markdown
## Summary

### feat:
- **#Ab3dEf7H** Adds a floating chat widget that stays above the mobile keyboard (#6866)

### fix:
- **#Jk5mNp8Q** Fixes the checkout test so it waits for the coupon lookup (#6885, #6889)

### dependencies:
- `next` → 16.3.6, `joi` → 18.2.8 (#6880)
```

- Heading `### <type>:`, lowercase. One line per task: `- **<task id>** <present-tense sentence on what the task does for the product or codebase> (<PR numbers>)`.
- No sub-bullets, commit hashes, authors, intro, test plan or attribution lines.
- Write the body to a file in this folder (not inside `rel`).

## 5. Open or update

No PR open: `gh pr create -R <repo> --base <base> --head <release> --title '<title>' --body-file <file>`.

A PR open: it is wrong when the title is off, a task is missing, a listed task or PR is no longer on `<release>`, a task sits under the wrong type, or a line misdescribes its task. Accurate wording that differs is not wrong. If anything is wrong, `gh pr edit <n> -R <repo> --title '<title>' --body-file <file>`; otherwise leave it.

Report the PR URL, whether it was opened, updated (and what changed) or left alone, the version it was bumped from, the bump (with `auto`, why you chose it), and anything flagged: a bump that would fit better, PRs with no task id.
