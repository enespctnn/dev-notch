#!/usr/bin/env -S python3 -I
"""Claude Code sessions and token use on this Mac, as JSON, for Dev Notch's Claude tab.

Reads ~/.claude/projects/**/*.jsonl and ~/.claude/sessions/<pid>.json, read-only, and never calls Claude.
Plan limits aren't stored on this Mac, so it reports token counts (input, output and cache writes; cache reads
are left out) for the last 5 hours and 7 days. --test runs a self-check.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
COUNTED = ("input_tokens", "output_tokens", "cache_creation_input_tokens")


def ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def running_cwds(root):
    """Working folders of the Claude Code processes running now (one ~/.claude/sessions/<pid>.json each)."""
    out = set()
    for f in (root / "sessions").glob("*.json"):
        try:
            pid = int(f.stem)
            os.kill(pid, 0)
        except (ValueError, ProcessLookupError):
            continue
        except PermissionError:
            pass  # alive, owned by someone else
        r = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"], capture_output=True, text=True)
        out.update(line[1:] for line in r.stdout.splitlines() if line.startswith("n"))
    return out


def scan(path, since5, since7, seen, use):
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
            if not t or t < since7 or key in seen:
                continue
            seen.add(key)
            n = sum(u.get(x) or 0 for x in COUNTED)
            use["d7"] += n
            if t >= since5:
                use["h5"] += n
                use["m5"] += 1
    return title or prompt, cwd


def collect(root, now, limit=15):
    since5, since7 = now - 5 * 3600, now - 7 * 86400
    logs = []
    for p in (root / "projects").glob("**/*.jsonl"):
        try:
            logs.append((p.stat().st_mtime, p))
        except OSError:
            pass
    logs.sort(reverse=True)
    use, seen, sessions, latest = {"h5": 0, "d7": 0, "m5": 0}, set(), [], {}
    for mt, p in logs:
        top = p.parent.parent == root / "projects"  # subagent logs sit deeper: they count toward use only
        if mt < since7 and (not top or len(sessions) >= limit):
            continue
        title, cwd = scan(p, since5, since7, seen, use)
        if top and len(sessions) < limit and cwd:
            sessions.append({"id": p.stem, "cwd": cwd, "title": (title or "Untitled").strip()[:120], "at": int(mt * 1000)})
            latest.setdefault(cwd, p.stem)
    live = running_cwds(root)
    for s in sessions:
        # shortcut: a running process is matched to the newest session in its folder, not to its own session id
        s["running"] = s["cwd"] in live and latest.get(s["cwd"]) == s["id"]
    return {"sessions": sessions, "usage": use, "running": len(live)}


def test():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root, now = Path(tmp), time.time()
        proj = root / "projects" / "-x"
        (proj / "s1" / "subagents").mkdir(parents=True)
        (root / "sessions").mkdir()
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
        reply = lambda mid, t, n: {"type": "assistant", "timestamp": iso(t), "cwd": "/w", "message": {"id": mid, "usage": {"input_tokens": n, "output_tokens": 1, "cache_read_input_tokens": 999}}}
        rows = [{"type": "last-prompt", "lastPrompt": "fix it", "cwd": "/w"}, {"type": "custom-title", "customTitle": "Fix login"},
                reply("a", now - 60, 9), reply("a", now - 60, 9), reply("b", now - 6 * 3600, 4), reply("c", now - 8 * 86400, 100)]
        (proj / "s1.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\nnot json\n")
        (proj / "s1" / "subagents" / "a1.jsonl").write_text(json.dumps(reply("d", now - 60, 5)) + "\n")
        (root / "sessions" / f"{os.getpid()}.json").write_text("{}")
        out = collect(root, now)
        assert [s["id"] for s in out["sessions"]] == ["s1"], out  # the subagent log isn't a session
        assert out["sessions"][0]["title"] == "Fix login"
        assert out["usage"] == {"h5": 10 + 6, "d7": 10 + 5 + 6, "m5": 2}, out["usage"]  # "a" once, cache reads and >7 days left out
        assert out["running"] == 1 and out["sessions"][0]["running"] is False  # this test runs outside /w
    print("ok")


if __name__ == "__main__":
    test() if "--test" in sys.argv else print(json.dumps(collect(ROOT, time.time())))
