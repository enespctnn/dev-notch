---
name: notch-design
description: How UI is designed for Dev Notch (this repo's notch panel, poll-control.html) - research how known products solve the same thing, mock 2-4 options in design/<feature>-options.html in the real tab theme, let Enes pick, record the pick, then build with the house rules. A feature that only moves or re-houses something keeps its destination's theme and skips the mockup, but is still confirmed first. Use before adding or changing anything visual in Dev Notch: a tab, pane, sheet, form, the notch bar or header, the menu bar icon, a popover or notification.
---

# Designing UI for Dev Notch

Enes picks every visual decision from options. You research, mock and recommend; he chooses; then you build. Never write app code for a new look before he picks.

## 1. Say which kind of change it is

| Kind | Example | What to do |
|---|---|---|
| **New feature or new look** | Notifications tab, User permissions, the QR window | The whole process below: research, options, pick, build. |
| **Migration** (moves, merges or re-houses something that exists) | Scheduled prompts into Jobs, Muhobot's settings into the Slack tab | Keep the destination tab's theme and components; no mockup. Still ask before building: one message saying what moves where and how it will look, with "Go ahead" and "Show options first" as the answers. |
| **Fix inside a picked design** | Padding, a missing empty or loading state, text that overflows | Just do it, and say what changed. |

When unsure, treat it as new.

## 2. Research

Look at how 2-4 well-known products solve the same problem, with WebSearch, before drawing anything. Prefer, in this order:

1. The brand whose look the tab already uses (Slack for the Slack tab, Vercel's Geist for Deployments, GitHub's Primer for Auto-merge, Sentry, Spotify, Claude Code's terminal for Claude).
2. Apple, because Dev Notch lives in the notch: Dynamic Island and its live activities, macOS Notification Center, System Settings, the menu bar.
3. Tools Enes uses daily: GitHub, Slack, Discord, Linear, Trello, Vercel. Also notch apps (boring.notch, Alcove, NotchNook) for anything in the closed bar.

Where past picks came from, as a guide:

| Feature | Borrowed from |
|---|---|
| Waiting on you (bell) | Dynamic Island live activities, Slack's Activity |
| Task timeline | GitHub's PR timeline |
| User permissions | Discord's Roles > Manage Members |
| Settings | macOS System Settings' sidebar |
| Notifications | Discord's roles split for sources, GitHub's inbox for the feed, boring.notch and Alcove for the bar alert, inbox "seen vs read" |
| Assistant memory | ChatGPT's Manage memories, Claude's Settings > Memory |
| Tab themes | Each product's own look (`design/themes/`) |
| Window mode | Apple HIG's menu bar and full screen, Tauri's drag regions, Linear's and System Settings' sidebars |

## 3. Mock the options

Write `design/<feature>-options.html`, one static file with no network access, like the ones already there:

- **Header:** what the feature does, what all the options share (data, files, ground rules that apply, such as "actions only open or ask, never delete"), and the sources you looked at.
- **2-4 options, A/B/C/D:** each a 680px-wide frame at notch size (480-640 tall) with the rail, the header and the content, in the tab's real theme and with realistic data, plus a note beside it saying what it borrows, how it fits the house rules, its trade-offs and how much new code it needs.
- Mark your recommendation and say why in one line. Prefer the option that reuses the house components (tables, sheets, forms, `ob()` choices).
- Open it in the browser pane, look at it, fix what's broken, then ask Enes to pick, with the options as the answers. Stop there.

## 4. Record the pick

- In the mockup's header: "Enes picked B (Mon YYYY)", plus anything he added when picking. Keep the file: the mockups are the decision record.
- In CLAUDE.md, under the feature, with the month ("Enes's pick B, Dec 2026, design/x-options.html"), so it isn't undone later.

## 5. Build it with the house rules

CLAUDE.md's "Look and feel" and "Notch and panel" sections are the rules. The ones easiest to miss:

**The closed bar**
- Small: an icon and a count per item, never a chip that stays (the bell was a `#short · Slack` chip once and was too big). Each ear fits its wider side.
- Something new may show in the bar for a few seconds, like a Dynamic Island alert (the notification flash, 6 s), then it goes back to the icon.
- It never takes a tab's theme. Each item has a hover hint (`#ptip`) and one click action.
- Hover previews in the closed bar are view-only. What a preview showed counts as seen once it closes.
- The window never resizes: the page draws inside it and reports the visible shape through `setBounds`. Clicks outside that shape go through to the apps below.

**The open panel**
- 680 wide on a laptop and up to 1200 on a big monitor (45% of its width), fitting its content between 65% and 75% of the monitor's height (638 to 737 on a 14" MacBook). Only a box scrolls, never the panel.
- The tab's theme comes from its product's brand. Helpers (scrollbars, hovers, switches, skeletons) mix their colours from the theme's variables.
- Symmetric spacing: 8px around the rail, 16px left and right of the content.
- Use the house components: tables (switch, item with a sub line, context, Status, times, actions), sheets for an opened row, forms with a save bar, `ob()` checkboxes and radios, segmented tab switchers, skeletons shaped like what replaces them, `showQr` for phone links, quizzes for multi-step creation.
- Popovers opened by hover close when the pointer leaves; a click pins them.

**The window** (Dev Notch is also an ordinary Mac window: Settings > General > Layout)
- Every feature works in both layouts. Check a change at 680 (the notch), at 520 (the window's minimum) and wide (1150 for the notch on a big monitor, 1400 for the window): the page is drawn for 680, so scope wide media queries to `:is(.window,.notch)` and narrow ones to `.window`.
- Wide: lists and tables use the room; forms and Settings keep a reading width; sheets stay centred (Enes's pick A, Dec 2026, `design/responsive-options.html`). Text and spacing scale natively (`pageZoom`), so keep sizes in px and don't add per-width font sizes. Narrow: fold sidebars to icons with tooltips, stack two-pane layouts and let switchers scroll before anything clips.
- Popovers and menus must be opaque in every theme: lay `--card`/`--card2` over `--bg` (Spotify's cards are see-through).
- The header is the title bar: keep its empty part free for dragging and the traffic lights' 84px room (none in full screen, `.fs`).
- Standard Mac shortcuts belong in the native menu (`PollNotch.swift`, Apple HIG's menu order) and call the page through `window.pcCmd`; don't re-implement them as page key handlers. Notch-only gestures (hover to open, the grip, parking) need a window equivalent or are hidden there.

**Behaviour**
- Hovers fade over .18 s; modals fade in and out; everything is instant with reduced motion (`calm()`).
- Buttons that cost tokens say so. Deleting takes two presses or a tick, and actions in feeds only open or ask.
- Plain English labels, short; names go in tooltips.

## 6. Check it

Follow CLAUDE.md's "Previewing UI" steps (a copy with a stub `desktop`, served from `design/`, at 680 wide, then 520 and 1400 for the window). The stub has no data, so it can't show bugs that need full tabs (a squeezed switcher, a long header, wide forms). For window changes, also check the real app (Settings > General > Layout > Window) with computer use: every tab and its panes, Settings' sections, a sheet, the QR window, the Notifications page and the menus, at the minimum size, about 1200 wide, and full screen. Look for clipped or cut-off text, not only things past the edge, then delete the copy, the launch.json and the server. The preview runs as a window, so say what only the real notch can show (the bar, hover, parking, the flash).
