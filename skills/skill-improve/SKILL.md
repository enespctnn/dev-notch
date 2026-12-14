---
name: skill-improve
description: Improves one Claude Code skill, agent, slash command or plugin that Dev Notch's Skills review flagged (remove, redundant, simplify, improve, update, move), following Anthropic's skill-writing guidance, and shows the change before making it. Use when Dev Notch's Claude > Skills starts a session ("Use the skill-improve skill for ..."), or when asked to fix a skill, agent or command a review flagged.
---

# Improve a flagged skill, agent or command

The prompt names the item (its kind, name and path), the review's verdict and reason (and the item it overlaps, if any), and its source:

- **source repo**: this folder holds the plugin's source. Make the change here.
- **my own file**: a custom item. Make the change in place.
- **installed copy**: plugin updates overwrite it. Don't edit it; write the change I should send to its maintainers.

## Do

1. Read the item, and the files it links to. For `redundant`, read the item it overlaps too.
2. Plan the change the verdict asks for:
   - **remove**: say whether anything still depends on it; the change is deleting it.
   - **redundant**: keep the better of the two and fold in what only the other has.
   - **simplify**: cut what doesn't change behaviour; move long details to reference files it links to.
   - **improve**: rewrite the description: what it does and when to use it, with the words people actually type, in under 1,024 characters.
   - **update**: fix what is outdated (commands, paths, tool names, APIs); check each against the current code or docs.
   - **move**: say where it belongs instead (CLAUDE.md for always-on rules, a hook for something that must happen every time, a subagent for isolated work) and draft it there.
3. Hold it to Anthropic's guidance: `name` in kebab-case; the description says what it does and when to use it; the body stays under 500 lines and holds steps, not background, with details in reference files one level deep; a skill doesn't repeat rules another skill or CLAUDE.md owns.
4. Show me the change (a diff, or the maintainers' note for an installed copy) and make it only once I say yes.
