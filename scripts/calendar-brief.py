#!/usr/bin/env -S python3 -I
"""The daily brief for Dev Notch's Calendar tab (Enes's ask, Dec 2026): one tool-less Claude call that looks over today's meetings and
your open card-flow tasks and prepares you for the day.

  calendar-brief.py --brief [--daily]   writes dev-notch/calendar-brief.json and a `calendar` notification. --daily (the calendar-brief
                                        job, 08:30, off by default) skips when today's brief exists.
  calendar-brief.py --test

The events come from dev-notch/calendar.json, which Dev Notch writes whenever it reads your calendar (macOS Calendar, or Google through
google-calendar.py). Sonnet, no tools, at most BUDGET a call, logged in dev-notch.db's claude_usage as `calendar-brief`. The brief stays
in its own file, not the database (references, not content).
"""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import notchdb  # noqa: E402  logs, notifications and Claude usage, in dev-notch.db

HOME = Path.home()
STATE = notchdb.STATE
EVENTS = STATE / "calendar.json"
BRIEF = STATE / "calendar-brief.json"
BUDGET = 0.25
FRESH = 900  # the app rewrites calendar.json at least every 10 minutes while it runs
CLAUDE = next((str(p) for p in [shutil.which("claude"), HOME / ".local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude", HOME / ".claude/local/claude"]
               if p and os.access(p, os.X_OK)), "claude")
# EKParticipantStatus
ANSWER = {0: "unknown", 1: "not answered", 2: "accepted", 3: "declined", 4: "maybe", 5: "delegated"}
# a one-shot with no tools can't load a skill, so its rubric stays here beside its schema (CLAUDE.md: prompts carry data, skills carry rules)
RUBRIC = """You prepare a software developer for their working day. Below are today's calendar events and their open tasks (Trello cards
Dev Notch works on with Claude: their status, whether a pull request is open, whether something waits on them), as JSON. Times are local.
Write in plain, short English, as a colleague would. Be concrete: name the meeting, the card (#short) or the time.
- summary: two or three sentences: how the day looks (busy or open, the key meeting, the biggest risk).
- focus: up to three things worth doing today, most important first; prefer tasks that wait on them or block others.
- meetings: for each event that is a real meeting (people or a call link; not focus blocks or all-day markers), one line of prep:
  what to have ready or decide, linking a card when the title or notes point at one. Use the event's exact id.
- free: the gaps of an hour or more between 09:00 and 18:00 that are good for deep work, as "HH:MM–HH:MM".
Never invent events, people or cards that aren't in the data."""
SCHEMA = {"type": "object", "properties": {
    "summary": {"type": "string"}, "focus": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    "meetings": {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "string"}, "prep": {"type": "string"}}, "required": ["id", "prep"]}},
    "free": {"type": "array", "items": {"type": "string"}}}, "required": ["summary", "focus", "meetings", "free"]}


def today():
    return datetime.now().strftime("%Y-%m-%d")


def hm(t):
    return datetime.fromtimestamp(t).strftime("%H:%M")


def day_events(events, now=None):
    """Today's events that aren't canceled, as the facts Claude needs: no ids it can't use, notes cut short."""
    d = datetime.fromtimestamp(now or time.time()).date()
    out = []
    for e in sorted(events, key=lambda e: e.get("start", 0)):
        if e.get("canceled") or datetime.fromtimestamp(e.get("start", 0)).date() != d:
            continue
        me = next((p for p in e.get("people") or [] if p.get("me")), None)
        out.append({"id": e.get("id", ""), "title": e.get("title", ""), "all_day": bool(e.get("allDay")),
                    "time": "" if e.get("allDay") else f"{hm(e['start'])}–{hm(e['end'])}", "calendar": e.get("cal", ""),
                    "people": [p.get("name") for p in e.get("people") or [] if p.get("name") and not p.get("me")][:12],
                    "organiser": "you" if e.get("mine") else e.get("org", ""), "your_answer": ANSWER.get(me.get("status")) if me else None,
                    "free_time": bool(e.get("free")), "call": any(x in " ".join([e.get("url", ""), e.get("loc", ""), e.get("notes", "")]) for x in ("meet.google.com", "zoom.us", "teams.microsoft")),
                    "notes": (e.get("notes") or "")[:300]})
    return out


def open_tasks(cards):
    out = []
    for short, c in cards.items():
        if not isinstance(c, dict) or c.get("done"):
            continue
        task = c.get("task") or {}
        out.append({"card": f"#{short}", "title": c.get("title", ""), "status": c.get("status", ""), "task": task.get("state", ""),
                    "pr": bool(c.get("pr")), "waits_on_you": any(a.get("state") == "waiting" for a in c.get("asks") or [])})
    return out[:30]


def load_events(wait=180):
    """calendar.json, waiting a little for the app to refresh it after the Mac wakes (launchd runs a missed 08:30 job on wake)."""
    end = time.time() + wait
    while True:
        age = time.time() - EVENTS.stat().st_mtime if EVENTS.exists() else None
        if (age is not None and age < FRESH) or time.time() >= end:
            break
        time.sleep(15)
    if age is None:
        raise RuntimeError("no calendar.json yet: open Dev Notch's Calendar tab once so it can read your calendar")
    return json.loads(EVENTS.read_text()), age


def brief(daily):
    if daily and BRIEF.exists():
        try:
            if json.loads(BRIEF.read_text()).get("date") == today():
                return {"skipped": "today's brief exists"}
        except ValueError:
            pass
    events, age = load_events(180 if daily else 0)
    facts = {"date": datetime.now().strftime("%A %d %B %Y"), "now": datetime.now().strftime("%H:%M"),
             "events": day_events(events), "tasks": open_tasks(notchdb.cards_load())}
    cmd = [CLAUDE, "-p", "--model", "sonnet", "--effort", "medium", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
           "--settings", json.dumps({"disableAllHooks": True}), "--output-format", "json", "--json-schema", json.dumps(SCHEMA), "--max-budget-usd", str(BUDGET)]
    r = subprocess.run(cmd, input=RUBRIC + "\n\n" + json.dumps(facts, ensure_ascii=False), capture_output=True, text=True, timeout=600, cwd=str(HOME))
    notchdb.usage("calendar-brief", "daily brief", r.stdout)
    if r.returncode != 0:
        raise RuntimeError(f"claude failed ({r.returncode}): {(r.stderr or r.stdout)[-400:]}")
    out = json.loads(r.stdout)
    data = out.get("structured_output") or json.loads(out.get("result") or "{}")
    ids = {e["id"] for e in facts["events"]}
    data["meetings"] = [m for m in data.get("meetings", []) if m.get("id") in ids]
    res = {"date": today(), "at": int(time.time()), "stale": int(age) if age > FRESH else 0, "cost": out.get("total_cost_usd", 0), **data}
    tmp = BRIEF.with_suffix(".tmp"); tmp.write_text(json.dumps(res, ensure_ascii=False)); tmp.replace(BRIEF)
    try:
        level = (json.loads((STATE / "config.json").read_text()).get("notify") or {}).get("calendar", "app")
    except (OSError, ValueError):
        level = "app"
    if level != "off":
        notchdb.note_add("calendar", f"Your day: {data.get('summary', '')}", go="cal")
    return {"ok": True, "cost": res["cost"]}


def test():
    now = datetime(2026, 12, 15, 8, 30).timestamp()
    at = lambda h, m=0: datetime(2026, 12, 15, h, m).timestamp()  # noqa: E731
    evs = [{"id": "b@2", "title": "Review", "start": at(15, 30), "end": at(16), "people": [{"name": "Sam", "status": 2}, {"name": "Me", "status": 1, "me": True}], "notes": "zoom.us/j/1"},
           {"id": "a@1", "title": "Standup", "start": at(10), "end": at(10, 15), "url": "https://meet.google.com/abc-defg-hij", "mine": True},
           {"id": "x@3", "title": "Gone", "start": at(11), "end": at(12), "canceled": True},
           {"id": "t@4", "title": "Tomorrow", "start": at(10) + 86400, "end": at(11) + 86400}]
    d = day_events(evs, now)
    assert [e["id"] for e in d] == ["a@1", "b@2"], d
    assert d[0]["call"] and d[0]["organiser"] == "you" and d[0]["time"] == "10:00–10:15"
    assert d[1]["your_answer"] == "not answered" and d[1]["people"] == ["Sam"] and d[1]["call"]
    t = open_tasks({"ab": {"title": "X", "status": "Sprint", "task": {"state": "no-pr"}, "asks": [{"state": "waiting"}]}, "cd": {"done": True}})
    assert t == [{"card": "#ab", "title": "X", "status": "Sprint", "task": "no-pr", "pr": False, "waits_on_you": True}], t
    print("ok")


if __name__ == "__main__":
    if (job := os.environ.get("XPC_SERVICE_NAME", "")).count(".") and not job.startswith("application."):  # run by launchd: a heartbeat for Jobs' Last run
        (beats := STATE / "beats").mkdir(parents=True, exist_ok=True); (beats / job).touch()
    notchdb.capture()  # under launchd its output goes to job_log
    try:
        if "--test" in sys.argv:
            test()
        elif "--brief" in sys.argv:
            print(json.dumps(brief("--daily" in sys.argv)))
        else:
            print(__doc__)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as e:
        print(json.dumps({"error": str(e)[:300]}))
        sys.exit(1)
