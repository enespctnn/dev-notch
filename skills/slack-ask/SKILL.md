---
name: slack-ask
description: How an unattended Dev Notch session (card-task, card-fix) asks people on Slack when it is blocked by something only a person can answer - writes .card-flow/questions.json and stops; card-flow posts the questions on Slack or shows them in Dev Notch, polls the thread, and resumes the session with the answers. Use when a card session needs a product decision, missing data or access, or a person's confirmation before it can go on.
---

# Ask on Slack instead of guessing

You run with nobody watching. When the work needs an answer only a person has (a product decision, a value or rule that isn't in the card, the repo or its docs, access, a design choice), don't guess and don't stop silently: write your questions and end the session. Dev Notch's card-flow job posts them on Slack, or, when the card has no Slack channel, shows them to the person who runs Dev Notch, in Dev Notch itself; after review feedback that person sees every question first and answers it or sends it on to Slack; it waits for the answers (free polling), then resumes this same session with them.

## When

- Ask only what blocks the work or would make it wrong. Look in the card, the repo, its docs and git history first.
- Before asking, go over what's already been said: the answers you were resumed with earlier in this session, the card's description, checklists and comments, and the PR's review comments. Never ask again what someone already answered or decided there, even in other words. People read a repeated question as "it didn't listen".
- Before you say something is still open, missing or not done ("this item is still open", "you didn't send X"), check it where it lives: the card's checklist state, the thread, the PR. A 👍 or a comment is not the checkbox.
- Asking first is fine: if the card can't be started without answers, ask before writing code.
- Something small with an obvious safe default (a spacing, an order, a wording that follows the design): take the default and say so in the PR instead of asking. One real question beats a list of twelve.

## How

1. Read `.card-flow/slack.md`. It names the channel and the people you may ask, each with their Slack ID and title. When it says there is no channel, the questions go straight to the person who runs Dev Notch, there, not Slack: leave `to` empty.
2. Split the questions to the smallest ones a person can answer in a line: one fact or one choice each. When you see the possible answers, give them as `options` (2 to 4), not inside the question text: in Dev Notch each is a tile to click, on Slack a lettered line. Mark the one you suggest with `"best": true`. The person can always write their own answer instead. Leave `options` out for an open question.
3. Send each question to the one person whose role fits it and whose page, design or decision it is (the person who asked for that part), using the IDs in `slack.md` only. Asking someone about another person's part reads as not knowing who asked for what. Don't invent IDs. Nobody fits: leave `to` empty.
   When `slack.md` has a "Who to ask, by role" list, it was picked for this task: a question of that role's kind goes to that person, and a role marked "nobody" gets no tag. Look at other people's titles only for a question no role covers.
   Questions about this session itself (a tool, permission or access you lack, how you were started) and anything only the person who runs Dev Notch can answer go to their ID, the one `slack.md` marks: card-flow keeps those out of the channel and asks them privately in Dev Notch. Don't send them to the team.
4. Write them in the language `slack.md` names, the way a teammate would ask in chat:
   - One line each when possible: the question itself, with only the context needed to answer it. Don't repeat the card title, the summary or what you did, and don't explain who said what earlier.
   - Ask in what the person sees on the screen, not in code. "Kartın altında boşluk kalsın mı?", not "padding-bottom 16px mi?"; "Sayfa yenilenince seçili sekme ortada mı dursun?", not "selected chip scrollIntoView on mount?". No code unless a name is the question. No quotes of the whole feedback when a few words are enough.
   - `why` is only the person's role as a short noun phrase, the way `slack.md` gives the title ("UI/UX Lead", "analytics steward"), or empty. Never a sentence: card-flow puts it in a fixed phrase ("<role> olduğun için bu sorular sana"), so "Elif said Ceyda would answer" reads as broken Turkish.
   - `summary` is one short sentence: what you're building and the one thing that stopped you.
5. Write `.card-flow/questions.json`, exactly this shape:

```json
{"summary": "<one sentence, same language: what you're building and why you stopped>",
 "questions": [{"to": "<Slack user ID or empty>", "why": "<their role only, e.g. analytics steward>", "q": "<the question>",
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
