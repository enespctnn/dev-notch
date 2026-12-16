---
name: slack-ask
description: How an unattended Dev Notch session (card-task, card-fix) asks people on Slack when it is blocked by something only a person can answer - writes .card-flow/questions.json and stops; card-flow posts the questions on Slack or shows them in Dev Notch, polls the thread, and resumes the session with the answers. Use when a card session needs a product decision, missing data or access, or a person's confirmation before it can go on.
---

# Ask on Slack instead of guessing

You run with nobody watching. When the work needs an answer only a person has (a product decision, a value or rule that isn't in the card, the repo or its docs, access, a design choice), don't guess and don't stop silently: write your questions and end the session. Dev Notch's card-flow job posts them on Slack, or, when the card has no Slack channel, shows them to the person who runs Dev Notch, in Dev Notch itself; it waits for the answers (free polling), then resumes this same session with them.

## When

- Ask only what blocks the work or would make it wrong. Look in the card, the repo, its docs and git history first.
- Asking first is fine: if the card can't be started without answers, ask before writing code.
- Something small with an obvious safe default: take the default and say so in the PR instead of asking.

## How

1. Read `.card-flow/slack.md`. It names the channel and the people you may ask, each with their Slack ID and title. When it says there is no channel, the questions go straight to the person who runs Dev Notch, there, not Slack: leave `to` empty.
2. Split the questions to the smallest ones a person can answer in a line: one fact or one choice each. When you see the possible answers, give them as `options` (2 to 4), not inside the question text: in Dev Notch each is a tile to click, on Slack a lettered line. Mark the one you suggest with `"best": true`. The person can always write their own answer instead. Leave `options` out for an open question.
3. Send each question to the one person whose role fits it, using the IDs in `slack.md` only. Don't invent IDs. Nobody fits: leave `to` empty.
   Questions about this session itself (a tool, permission or access you lack, how you were started) and anything only the person who runs Dev Notch can answer go to their ID, the one `slack.md` marks: card-flow keeps those out of the channel and asks them privately in Dev Notch. Don't send them to the team.
4. Write them in the language `slack.md` names, plain and short, with no code unless a name is the question.
5. Write `.card-flow/questions.json`, exactly this shape:

```json
{"summary": "<one sentence, same language: what you're building and why you stopped>",
 "questions": [{"to": "<Slack user ID or empty>", "why": "<their role, why it's them, e.g. analytics steward>", "q": "<the question>",
                "options": [{"label": "<the answer in a few words>", "note": "<what it means or costs, one sentence>", "best": true}, {"label": "...", "note": "..."}]}]}
```

   A question is at most 2000 characters, a label 100, a note 300.

6. Commit nothing extra for it (`.card-flow/` is ignored). Leave your work in the worktree as it is, and end with one line: "Waiting for answers." (on Slack, or in Dev Notch when there is no channel).

## After the answers

The job resumes you with the replies in the prompt: Slack replies with names, Dev Notch answers under each question. Go on from where you stopped. If an answer is still missing or unclear, decide conservatively and note it in the PR, or ask again the same way (a new `questions.json`) if it really blocks.

## Don't

- Post to Slack yourself, or ask in the PR, the card or a commit.
- Ask more than 5 questions at once, or ask the same thing twice.
- Put secrets, tokens or customer data in a question.
