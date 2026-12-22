---
name: design-options
description: Redesigns or designs a UI feature by options - audits what exists, researches how 2-4 well-known products solve the same problem, and publishes an interactive page comparing 2-4 working options in the project's own look, each with its trade-offs, for the user to pick from before any app code is written. Use when asked to "show me options", "how do others do this", "apply common practices to this page/feature", or to rework an existing screen, flow, form, table, navigation or notification. Not for small fixes inside a design that is already chosen.
---

# Design by options

The user picks every visual decision from options. You audit, research, mock and recommend; they choose; then you build. Never write app code for a new look before they pick.

## 1. Say which kind of change it is

| Kind | What to do |
|---|---|
| **Existing feature, new look or flow** | Every step below. |
| **New feature** | Every step, but step 2 covers only the project's look and the data the feature will have. |
| **Move or merge** something that exists | Keep the destination's look and components, no mockup. Say what moves where and ask before building. |
| **Fix inside a chosen design** (padding, missing empty state, overflow) | Just do it and say what changed. |

When unsure, use the full process.

## 2. Audit what exists

Read the code before judging the design. Find:

- **The feature:** its files, route, every place it's used, and the data it shows. Run the app and look at it when you can; say so when you can't.
- **The job:** what the user comes here to do, and how many steps it takes now.
- **States:** filled, empty, loading, error, long text, many rows, no permission, narrow screen. Note the missing ones.
- **Problems:** at most 5, each tied to something you saw in the code or on screen, not to taste.
- **What must stay:** behaviour, links, shortcuts, permissions and analytics events that people or other code rely on.
- **The look:** the project's tokens, fonts and components, its design docs (CLAUDE.md, AGENTS.md, a design system, Storybook), and any earlier decision about this feature. An earlier decision stands unless the user reopens it.

## 3. Research common practices

Search the web for how 2-4 well-known products solve the same problem. Prefer, in order: the design system the project already uses, the platform's guidelines (Apple HIG, Material, WAI-ARIA patterns), direct competitors, then tools its users open daily.

Write down 4-7 practices. Each is one concrete behaviour ("filters stay visible as removable chips"), names who does it, and links to the page you read. Leave out anything you couldn't find a source for, or mark it as your own view. Search terms are generic: no project, company, customer or person's name.

## 4. Build the options page

Copy `template.html` from this skill's folder to `design/<feature>-options.html` in the project (or the folder the project keeps such files in) and replace its sample content. It already has the state and width switches, the practices table, the picker and the reply to copy. Keep those.

- **Header:** the feature, the problems you found, what all options keep.
- **Practices table:** one row per practice with its source, and which options (and today's version) follow it.
- **2-4 options, A to D:** real differences in structure or flow, not colour variants. Each is drawn in the project's real tokens and component shapes, works when clicked, and handles every state in the switch.
- **A note per option:** what it borrows and from whom, what gets better, its trade-off, which components it reuses, and how much new code it needs.
- **One recommendation** with its reason in one line. Prefer the option that reuses the project's components.
- Use realistic invented data. Never copy real customers, emails, keys or amounts into the page.
- One self-contained file: inline CSS and JS, no network requests.

Open it in a browser. Click through every option in every state, at full and phone width, and fix what breaks.

Then publish it as a private artifact if you have a tool for that, and otherwise give the file's path. Ask the user to pick, with the options as the answers, and **stop there**.

## 5. Record the pick

- In the page's header: "Picked B (Mon YYYY)", plus anything the user added. Keep the file: it's the decision record.
- In the project's CLAUDE.md or AGENTS.md, one line under the feature: the pick, the month and the file, so it isn't undone later.

## 6. Build it

- Reuse the project's components, tokens and patterns. The mockup shows the look; its code isn't copied into the app.
- Build only the picked option and what the user added.
- Keep everything listed under "What must stay".
- Cover every state, keyboard use, visible focus, and reduced motion.
- Run the project's checks, compare the result with the mockup at full and phone width, and report any difference.
