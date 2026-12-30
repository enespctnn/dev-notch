#!/usr/bin/env -S python3 -I
"""Claude Code sessions and token use on this Mac, as JSON, for Dev Notch's Claude tab.

Reads ~/.claude/projects/**/*.jsonl and ~/.claude/sessions/<pid>.json, read-only, and never calls Claude.
Plan limits aren't stored on this Mac, so it reports token counts (input, output and cache writes; cache reads
are left out) for the last 5 hours and 7 days, and for the usage graphs: per day for 14 days (input, output, cache
writes), per folder and per model for 7 days, and per hour for today. --test runs a self-check.

The session list holds only what Dev Notch started (card-flow's launch queue in dev-notch.db: queued, started and finished jobs, each
matched to the first session in its folder after it started) and any other session running now, each with a status. Open ones carry
the CPU and memory of the session and everything it started; `mac` is the load card-flow pauses sessions by.
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import notchdb  # noqa: E402  card-flow's launch queue lives in dev-notch.db

ROOT = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
COUNTED = ("input_tokens", "output_tokens", "cache_creation_input_tokens")


def ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def live_sessions(root):
    """The Claude Code processes running now (one ~/.claude/sessions/<pid>.json each): sessionId -> its file."""
    out = {}
    for f in (root / "sessions").glob("*.json"):
        try:
            os.kill(int(f.stem), 0)
            d = json.loads(f.read_text())
        except (ValueError, OSError):
            continue
        if d.get("sessionId"):
            d["pid"] = int(f.stem)
            out[d["sessionId"]] = d
    return out


def scan(path, w, seen, use):
    """One session log: its title and folder; adds its token use to `use`."""
    title = prompt = cwd = None
    with open(path, errors="replace") as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            k = d.get("type")
            if k == "custom-title":
                title = d.get("customTitle") or title
            elif k == "last-prompt":
                prompt = d.get("lastPrompt") or prompt
            cwd = d.get("cwd") or cwd
            m = d.get("message") if k == "assistant" else None
            u = isinstance(m, dict) and m.get("usage")
            t = u and ts(d.get("timestamp"))
            key = u and (m.get("id") or d.get("uuid"))
            # one reply is logged once per content block, each with the same usage
            if not t or t < w["d14"] or key in seen:
                continue
            seen.add(key)
            parts = [u.get(x) or 0 for x in COUNTED]
            n = sum(parts)
            day = use["days"].setdefault(datetime.fromtimestamp(t).strftime("%Y-%m-%d"), [0, 0, 0])
            for i, x in enumerate(parts):
                day[i] += x
            if t >= w["today"]:
                use["hours"][datetime.fromtimestamp(t).hour] += n
            if t < w["d7"]:
                continue
            use["d7"] += n
            use["projects"][cwd or "?"] = use["projects"].get(cwd or "?", 0) + n
            model = m.get("model") or ""
            if n and model and not model.startswith("<"):  # "<synthetic>" replies are Claude Code's own, not the API's
                use["models"][model] = use["models"].get(model, 0) + n
            if t >= w["h5"]:
                use["h5"] += n
                use["m5"] += 1
    return title or prompt, cwd


def collect(root, now, queue=None):
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    w = {"h5": now - 5 * 3600, "d7": now - 7 * 86400, "d14": now - 14 * 86400, "today": midnight}
    logs = []
    for p in (root / "projects").glob("**/*.jsonl"):
        try:
            logs.append((p.stat().st_mtime, p))
        except OSError:
            pass
    logs.sort(reverse=True)
    use = {"h5": 0, "d7": 0, "m5": 0, "days": {}, "projects": {}, "models": {}, "hours": [0] * 24}
    seen, info = set(), {}
    for mt, p in logs:
        if mt < w["d14"]:
            continue
        title, cwd = scan(p, w, seen, use)
        if p.parent.parent == root / "projects":  # subagent logs sit deeper: they count toward use only
            try:
                born = p.stat().st_birthtime
            except (OSError, AttributeError):
                born = mt
            info[p.stem] = {"dir": p.parent.name, "title": (title or "Untitled").strip()[:120], "cwd": cwd, "at": int(mt * 1000), "born": born}
    live = live_sessions(root)
    ps = notchdb.procs()
    sessions = session_list(queue, info, live)
    for s in sessions:
        pid = s.pop("pid")
        t = [ps[p] for p in notchdb.tree(pid, ps)] if pid and s["status"] not in ("queued", "finished", "failed") else []
        if t:
            s["cpu"], s["mem"] = round(sum(x[1] for x in t)), sum(x[2] for x in t) * 1024
    days = [datetime.fromtimestamp(midnight - i * 86400 + 3600).strftime("%Y-%m-%d") for i in range(13, -1, -1)]  # +1h: DST-safe
    use["days"] = [[d, *use["days"].get(d, [0, 0, 0])] for d in days]
    top = lambda m, k: [list(x) for x in sorted(m.items(), key=lambda x: -x[1])[:k]]
    use["projects"], use["models"] = top(use["projects"], 6), top(use["models"], 5)
    return {"sessions": sessions, "usage": use, "running": sum(s["status"] == "working" for s in sessions), "mac": mac()}


def mac():
    """The CPU's load, and memory: % in use and macOS's pressure level (1 normal, 2 high, 4 critical)."""
    try:
        free, level = map(int, subprocess.run(["sysctl", "-n", "kern.memorystatus_level", "kern.memorystatus_vm_pressure_level"], capture_output=True, text=True).stdout.split())
    except ValueError:
        free, level = 100, 1
    return {"load": round(os.getloadavg()[0], 1), "cores": os.cpu_count() or 4, "mem": 100 - free, "level": level}


def live_status(d):
    """An open session that isn't working: Claude Code says only "busy" or "idle", and idle is usually a finished or stopped turn
    (the app keeps the process open); any other status it reports (a permission prompt) means it needs you."""
    return "idle" if d.get("status") in (None, "idle") else "waiting"


def alive(pid):
    try:
        return bool(pid) and os.kill(pid, 0) is None
    except OSError:
        return False


def session_list(queue, info, live):
    """Dev Notch's jobs (newest first) with their sessions, then other sessions running now."""
    try:  # queue: a JSON file in the test, else card-flow's queue in dev-notch.db
        q = json.loads(queue.read_text()) if queue else notchdb.queue_load()
    except (OSError, ValueError):
        q = {}
    jobs, taken, out = q.get("items", []) + q.get("done", [])[-40:], set(), []
    for it in sorted(jobs, key=lambda i: i.get("started") or i["at"]):
        sid = it.get("sid")
        if not sid and it.get("started"):  # the first session in the job's folder after it started (as card-flow matches it)
            d = re.sub(r"[^a-zA-Z0-9]", "-", it["wt"])
            c = sorted((x["born"], k) for k, x in info.items() if x["dir"] == d and x["born"] >= it["started"] - 60 and k not in taken)
            sid = c[0][1] if c else None
        taken.add(sid)
        x, lv = info.get(sid) or {}, live.get(sid)
        pause = None if it.get("ended") else it.get("paused") or (it.get("parked") and {"at": it["parked"], "why": "memory was full"})  # parked: ended, first in the queue
        status = ("paused" if pause else "queued" if not it.get("started") else "working" if (lv and lv.get("status") == "busy") or (not it.get("ended") and alive(it.get("pid"))) else live_status(lv) if lv
                  else "finished" if sid else it.get("state") or "ready")
        out.append({"id": sid, "qid": it["id"], "kind": it["kind"], "runner": it["runner"], "cwd": it["wt"], "title": it["label"],
                    "sub": x.get("title") if x.get("title") not in (it["label"], None) and not it.get("ask", "").startswith(x["title"][:40]) else None, "status": status, "at": int((it.get("started") or it["at"]) * 1000),
                    "changed": x.get("at"), "pid": (lv or {}).get("pid") or (not it.get("ended") and it.get("pid")) or None,
                    **({"why": pause["why"], "at": pause["at"] * 1000, "parked": not it.get("started")} if pause else {})})
    out.reverse()
    for sid, d in live.items():
        if sid not in taken:
            x = info.get(sid) or {}
            out.insert(0, {"id": sid, "qid": None, "kind": "other", "runner": "app" if d.get("entrypoint") == "claude-desktop" else "terminal", "cwd": d.get("cwd") or x.get("cwd") or "",
                           "title": d.get("name") or x.get("title") or "Untitled", "sub": None, "status": "working" if d.get("status") == "busy" else live_status(d),
                           "at": d.get("startedAt") or x.get("at"), "changed": x.get("at"), "pid": d.get("pid")})
    return out


TAIL = 600_000  # bytes read from the end of a session file


def tool_line(b):
    """A tool call as Claude Code shows it: Bash(yarn test), Update(src/a.ts)."""
    i = b.get("input") if isinstance(b.get("input"), dict) else {}
    v = next((i[k] for k in ("command", "file_path", "pattern", "skill", "url", "query", "description", "prompt") if i.get(k)), "")
    return f"{b.get('name', 'Tool')}({' '.join(str(v).split())[:160]})"


def text_of(c):
    return c if isinstance(c, str) else "\n".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")


def talk(root, sid):
    """The newest part of a session's conversation, as [(user or assistant, content block)], with the file's size; None without a file."""
    f = next((root / "projects").glob(f"*/{sid}.jsonl"), None)
    if not f:
        return None, 0
    out, size = [], f.stat().st_size
    with open(f, "rb") as fh:
        fh.seek(max(0, size - TAIL))
        rows = fh.read().split(b"\n")[1 if size > TAIL else 0:]
    for r in rows:
        try:
            d = json.loads(r)
        except ValueError:
            continue
        if d.get("type") not in ("user", "assistant") or d.get("isMeta") or d.get("isSidechain"):
            continue
        c = (d.get("message") or {}).get("content")
        out += [(d["type"], b) for b in ([{"type": "text", "text": c}] if isinstance(c, str) else c or [])]
    return out, size


def follow(root, sid, n=200):
    """The newest n lines of a session's conversation for the Terminal tab: [[kind, text]], kind you, say, tool, out or bad. Free, read-only."""
    if not re.fullmatch(r"[0-9a-f-]{36}", sid):
        return {"error": "bad session id"}
    blocks, size = talk(root, sid)
    if blocks is None:
        return {"lines": []}
    out = []
    for who, b in blocks:
        k = b.get("type")
        if k == "text" and b["text"].strip():
            out.append(["say" if who == "assistant" else "you", b["text"].strip()[:4000]])
        elif k == "tool_use":
            out.append(["tool", tool_line(b)])
        elif k == "tool_result":
            ls = [x for x in text_of(b.get("content")).split("\n") if x.strip()]
            if ls:
                out.append(["bad" if b.get("is_error") else "out", "\n".join(x[:200] for x in ls[:3]) + (f"\n… {len(ls) - 3} more lines" if len(ls) > 3 else "")])
    return {"lines": [[k, notchdb.term_scrub(t)] for k, t in out[-n:]], "size": size}


def doing(root, sid):
    """What a session does now, in a few words: its newest tool call or message ("" before the first)."""
    for who, b in reversed(talk(root, sid)[0] or []):
        if who == "assistant" and b.get("type") == "tool_use":
            i = b.get("input") if isinstance(b.get("input"), dict) else {}
            t = (f"{'Reading' if b.get('name') == 'Read' else 'Editing'} {Path(i['file_path']).name}" if i.get("file_path") else i.get("description")
                 or (f"Using the {i['skill']} skill" if i.get("skill") else "Searching the code" if b.get("name") in ("Grep", "Glob") else tool_line(b)))
        elif who == "assistant" and b.get("type") == "text" and b["text"].strip():
            t = b["text"].strip().split("\n")[0]
        else:
            continue
        return notchdb.term_scrub(str(t))[:120]
    return ""


def running(root, q):
    """For Slack > Activity, every few seconds: each running job of the launch queue with what it does, whether it works, is idle or waits for
    you, its CPU and memory, and the jobs you took over whose session is still open."""
    ps, live, jobs = notchdb.procs(), live_sessions(root), {}
    for i in q["items"]:
        if i.get("started") and i.get("sid"):
            lv, t = live.get(i["sid"]), [ps[p] for p in notchdb.tree(i["pid"], ps)] if i.get("pid") else []
            jobs[i["id"]] = {"do": doing(root, i["sid"]), "st": "working" if i.get("pid") or (lv or {}).get("status") == "busy" else live_status(lv) if lv else "", "cpu": round(sum(x[1] for x in t)), "mem": sum(x[2] for x in t)}
    return {"jobs": jobs, "mine": [i["id"] for i in q["done"] if i.get("taken") and i.get("sid") in live]}


def test():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root, now = Path(tmp), time.time()
        proj = root / "projects" / "-w"
        (proj / "s1" / "subagents").mkdir(parents=True)
        (root / "sessions").mkdir()
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
        reply = lambda mid, t, n: {"type": "assistant", "timestamp": iso(t), "cwd": "/w", "message": {"id": mid, "usage": {"input_tokens": n, "output_tokens": 1, "cache_read_input_tokens": 999}}}
        rows = [{"type": "last-prompt", "lastPrompt": "fix it", "cwd": "/w"}, {"type": "custom-title", "customTitle": "Fix login"},
                reply("a", now - 60, 9), reply("a", now - 60, 9), reply("b", now - 6 * 3600, 4), reply("c", now - 8 * 86400, 100)]
        (proj / "s1.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\nnot json\n")
        (proj / "s1" / "subagents" / "a1.jsonl").write_text(json.dumps(reply("d", now - 60, 5)) + "\n")
        (root / "sessions" / f"{os.getpid()}.json").write_text(json.dumps({"sessionId": "s2", "status": "busy", "cwd": "/y", "name": "Mine"}))
        (proj / "old.jsonl").write_text(json.dumps({"type": "custom-title", "customTitle": "Not ours"}) + "\n")  # not started by Dev Notch, not running
        q = root / "queue.json"
        q.write_text(json.dumps({"items": [{"id": "q2", "kind": "sentry", "label": "Later", "wt": "/w", "runner": "app", "at": now},
                                           {"id": "q3", "kind": "fix", "label": "Frozen", "wt": "/v", "runner": "app", "at": now - 50, "started": now - 50, "pid": os.getpid(), "paused": {"at": now - 9, "why": "you"}},
                                           {"id": "q4", "kind": "fix", "label": "Ended", "wt": "/v", "runner": "app", "at": now - 40, "parked": now - 5}],
                                 "done": [{"id": "q1", "kind": "task", "label": "#abc task", "wt": "/w", "runner": "app", "at": now - 300, "started": now - 120},
                                          {"id": "q0", "kind": "review", "label": "#abc review", "wt": "/z", "runner": "app", "at": now - 900, "started": now - 900, "ended": now - 600, "pid": os.getpid(), "state": "finished"}]}))
        out = collect(root, now, q)
        got = [(s["id"], s["status"], s["kind"]) for s in out["sessions"]]
        assert got[0] == ("s2", "working", "other") and ("s1", "finished", "task") in got and (None, "queued", "sentry") in got and (None, "finished", "review") in got and len(got) == 6, got  # q0: its pid was reused
        fz = {s["qid"]: s for s in out["sessions"] if s["status"] == "paused"}
        assert fz["q3"]["why"] == "you" and fz["q3"]["mem"] > 0 and not fz["q3"]["parked"] and fz["q4"]["parked"] and "mem" not in fz["q4"], fz
        u = out["usage"]
        assert (u["h5"], u["d7"], u["m5"]) == (10 + 6, 10 + 5 + 6, 2), u  # "a" once, cache reads and >7 days left out
        assert len(u["days"]) == 14 and u["days"][-1][0] == datetime.fromtimestamp(now).strftime("%Y-%m-%d"), u["days"]
        assert sum(d[1] for d in u["days"]) == 9 + 4 + 100 + 5 and sum(d[2] for d in u["days"]) == 4, u["days"]  # 8-day-old "c" counts here
        assert u["projects"] == [["/w", 21]] and u["models"] == [], u  # test replies name no model
        assert sum(u["hours"]) <= 21
        assert out["running"] == 1
        sid = "0a1b2c3d-0000-4000-8000-0123456789ab"
        msg = lambda t, c, **k: json.dumps({"type": t, "message": {"content": c}, **k})
        (proj / f"{sid}.jsonl").write_text("\n".join([msg("user", "do it"), msg("user", "hidden", isMeta=True), msg("assistant", [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "On it"},
            {"type": "tool_use", "name": "Bash", "input": {"command": "yarn\n test"}}]), msg("user", [{"type": "tool_result", "content": [{"type": "text", "text": "a\nb\n\nc\nd"}]}]),
            msg("user", [{"type": "tool_result", "content": "token=abc", "is_error": True}]), '{"half']))
        assert follow(root, sid)["lines"] == [["you", "do it"], ["say", "On it"], ["tool", "Bash(yarn test)"], ["out", "a\nb\nc\n… 1 more lines"], ["bad", "token=[hidden]"]], follow(root, sid)
        assert doing(root, sid) == "Bash(yarn test)" and doing(root, sid[:-1] + "c") == ""
        with open(proj / f"{sid}.jsonl", "a") as fh:
            fh.write("\n" + msg("assistant", [{"type": "tool_use", "name": "Bash", "input": {"command": "yarn test", "description": "Run the tests"}}]))
        n = running(root, {"items": [{"id": "a", "sid": sid, "started": 1, "pid": os.getpid()}, {"id": "b"}, {"id": "e", "sid": "gone", "started": 1}], "done": [{"id": "c", "sid": "s2", "taken": True}, {"id": "d", "sid": "gone", "taken": True}]})
        assert n["jobs"]["a"]["do"] == "Run the tests" and n["jobs"]["a"]["mem"] > 0 and n["jobs"]["a"]["st"] == "working" and n["jobs"]["e"]["st"] == "" and "b" not in n["jobs"] and n["mine"] == ["c"], n
        assert follow(root, sid, 1)["lines"][0][0] == "tool" and "error" in follow(root, "../x") and follow(root, sid[:-1] + "c") == {"lines": []}
    print("ok")


if __name__ == "__main__":
    if "--follow" in sys.argv:  # --follow SID: one session's conversation, for the Terminal tab
        print(json.dumps(follow(ROOT, sys.argv[sys.argv.index("--follow") + 1])))
        sys.exit()
    if "--now" in sys.argv:  # what each running job does, for Slack > Activity
        print(json.dumps(running(ROOT, notchdb.queue_load())))
        sys.exit()
    test() if "--test" in sys.argv else print(json.dumps(collect(ROOT, time.time())))
