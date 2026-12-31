#!/usr/bin/env -S python3 -I
"""Clears the Claude sessions of deployed tasks, for Dev Notch's Claude > Clear pane and its daily job (off by default). Free, no Claude.

A session belongs to a task when it ran in the task's own worktree (<repo>-cards/<id>-…), or when its title in the Claude app has the
task's #id; the latter is cleared only once it's ticked. Deployed is git's word, which card-flow keeps on the card.
Clearing moves the session's log to the Trash. The Claude app's sidebar is its own list and isn't changed: only the app can archive there
(Dec 2026: the Agent SDK's archived.json mark is ignored by the app). Its session files are only read, for titles and folders.

--list              what would be cleared, what stays and why, and what was cleared, as JSON (the default)
--clear             clear now (the job runs this)
--keep ID on|off    keep a session, or stop keeping it (a session outside the task's worktree starts kept back: off ticks it)
--back ID           take a cleared session's log out of the Trash, and keep it from now on
--test              self-check in a temporary folder
"""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import notchdb  # noqa: E402

HOME = Path.home()
STATE = HOME / "Library/Application Support/dev-notch"
KIND = "cleared"
ID = re.compile(r"[0-9a-f-]{36}")
log = notchdb.log


def read(p, default):
    try:
        return json.loads(p.read_text())
    except FileNotFoundError:
        return default


def write(p, d):
    """Whole or not at all."""
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False))
    os.replace(tmp, p)


def proj_dir(wt):
    return HOME / ".claude/projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(wt))


def app_sessions():
    """The Claude app's own sessions. A private format: one that can't be read is skipped."""
    out = []
    for f in (HOME / "Library/Application Support/Claude/claude-code-sessions").glob("*/*/local_*.json"):
        try:
            d = json.loads(f.read_text())
            if ID.fullmatch(d["cliSessionId"] or ""):
                out.append({"sid": d["cliSessionId"], "cwd": d.get("cwd") or "", "title": d.get("title") or ""})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def open_sessions():
    """Sessions with a live Claude Code process: id -> busy or idle."""
    out = {}
    for f in (HOME / ".claude/sessions").glob("*.json"):
        try:
            os.kill(int(f.stem), 0)
            d = json.loads(f.read_text())
            out[d["sessionId"]] = d.get("status")
        except (ValueError, OSError, KeyError):
            continue
    return out


def first_words(p):
    """How a session began, from the start of its log."""
    with open(p, errors="replace") as fh:
        for _, line in zip(range(60), fh):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            c = (d.get("message") or {}).get("content") if d.get("type") == "user" and not d.get("isMeta") else None
            t = c if isinstance(c, str) else next((b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text"), "")
            if t.strip():
                return t.strip()
    return ""


def label(title, folder):
    fix = re.search(r"-fix-(dev|low)-(\d+)$", folder)
    if "card-review skill" in title:
        return "PR review fixes"
    if "card-task skill" in title:
        return "Card task"
    if ".card-flow/prompt.md" in title:
        return f"Fix round {fix[2]}, {'low risk' if fix[1] == 'low' else 'needs review'}" if fix else "Fix round"
    return notchdb.scrub(" ".join(title.split()))[:80] or "Untitled"


def dirty(wt):
    r = subprocess.run(["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True)
    return bool(r.returncode or r.stdout.strip())


def items():
    """Every session of a deployed task whose log is still here; `why` it stays, if it does."""
    cards = {k: v for k, v in notchdb.cards_load(STATE / "dev-notch.db").items() if (v.get("deploy") or {}).get("deployed")}
    busy = {i.get("short") for i in notchdb.queue_load(STATE / "dev-notch.db")["items"]}
    st, live, out = read(STATE / "clear-sessions.json", {}), open_sessions(), {}
    keep, pick = set(st.get("keep") or []), set(st.get("pick") or [])
    named = re.compile(r"#(%s)(?![A-Za-z0-9])" % "|".join(map(re.escape, cards))) if cards else None
    for a in app_sessions() if cards else []:
        wt = Path(a["cwd"])
        short = next((k for k, v in cards.items() if wt == Path(v["worktree"]) or wt.parent == Path(v["worktree"]).parent and wt.name.startswith(f"{k}-")), None)
        own = bool(short)
        m = None if own else named.search(a["title"])
        p = proj_dir(wt) / f"{a['sid']}.jsonl"
        if (own or m) and p.exists():
            out[a["sid"]] = {**a, "short": short or m[1], "own": own, "log": str(p), "at": int(p.stat().st_mtime)}
    for k, v in cards.items():
        wt = Path(v["worktree"])
        if (wt / ".git").is_dir():  # an older card whose branch was checked out in the repo itself: those sessions aren't the task's
            continue
        cd = proj_dir(wt.parent)
        for d in {proj_dir(wt), *cd.parent.glob(f"{cd.name}-{k}-*")}:
            for p in d.glob("*.jsonl"):
                if p.stem not in out and ID.fullmatch(p.stem):
                    out[p.stem] = {"sid": p.stem, "cwd": str(wt.parent / d.name[len(cd.name) + 1:]), "title": first_words(p), "at": int(p.stat().st_mtime), "short": k, "own": True, "log": str(p)}
    clean, res = {}, []  # clean: per task, since uncommitted work in one of its worktrees keeps all of its sessions
    for x in out.values():
        c, cwd = cards[x["short"]], x["cwd"]
        if x["short"] not in clean:
            left = [w for w in {Path(c["worktree"]), *Path(c["worktree"]).parent.glob(f"{x['short']}-fix-*")} if w.exists()]
            clean[x["short"]] = "" if not left else "Uncommitted changes" if any(map(dirty, left)) else "Its worktree isn't cleaned up yet"
        why = ("You kept it" if x["sid"] in keep else "Working now" if live.get(x["sid"]) == "busy" else "Open now" if x["sid"] in live
               else "Claude still works on this task" if x["short"] in busy else "You keep this task" if c.get("purge") is False
               else "A question still waits for an answer" if any(a.get("state") == "waiting" for a in c.get("asks") or []) else clean[x["short"]] if x["own"] else "")
        res.append({"id": x["sid"], "log": x["log"], "what": label(x["title"], Path(cwd).name), "short": x["short"], "task": c.get("title", ""), "folder": Path(cwd).name,
                    "own": x["own"], "on": x["own"] or x["sid"] in pick, "why": why, "deployed": c.get("deployed_at") or 0, "at": x["at"]})
    return sorted(res, key=lambda x: (-x["deployed"], x["short"], -x["at"]))


def to_trash(p):
    """The log and the folder of its subagents and tool results, in one folder in the Trash. Returns where."""
    p = Path(p)
    dest = HOME / ".Trash" / f"claude-session-{p.stem}-{time.strftime('%Y%m%d-%H%M%S')}"
    dest.mkdir(parents=True)
    for x in (p.with_suffix(""), p):  # the log last: if a move fails, the session is still listed
        if x.exists():
            shutil.move(str(x), str(dest / x.name))
    try:
        p.parent.rmdir()  # only when nothing else is in it
    except OSError:
        pass
    return str(dest)


def clear():
    n = 0
    for x in items():
        if x["why"] or not x["on"]:
            continue
        r = {"at": int(time.time()), "id": x["id"], "what": x["what"], "short": x["short"], "folder": x["folder"], "log": x["log"], "trash": to_trash(x["log"])}
        notchdb.put_records(KIND, [r], set())
        n += 1
    if n:
        log(f"moved {n} session{'s' * (n != 1)} of deployed tasks to the Trash")
    return {"ok": True, "cleared": n}


def keep(sid, on):
    own = next((x["own"] for x in items() if x["id"] == sid), True)
    st = read(STATE / "clear-sessions.json", {})
    k, p = set(st.get("keep") or []), set(st.get("pick") or [])
    if on:
        k.add(sid)
        p.discard(sid)
    else:
        k.discard(sid)
        if not own:
            p.add(sid)
    write(STATE / "clear-sessions.json", {"keep": sorted(k), "pick": sorted(p)})
    return {"ok": True}


def back(sid):
    r = next((r for r in reversed(notchdb.get_records(KIND, 500)) if r["id"] == sid), None)
    if not r:
        return {"error": "it isn't in the list any more"}
    src, dst = Path(r["trash"]), Path(r["log"])
    if not (src / dst.name).exists():
        return {"error": "its log is no longer in the Trash"}
    if dst.exists():
        return {"error": "it has a newer log already"}
    dst.parent.mkdir(parents=True, exist_ok=True)
    for f in list(src.iterdir()):
        shutil.move(str(f), str(dst.parent / f.name))
    src.rmdir()
    keep(sid, True)
    notchdb.put_records(KIND, [], {r["_k"]})
    log(f"put back a session of #{r['short']}")
    return {"ok": True}


def listing():
    gone = notchdb.get_records(KIND, 100)[::-1]
    for r in gone:
        r["back"] = (Path(r["trash"]) / Path(r["log"]).name).exists()
        for k in ("log", "trash", "_k"):
            r.pop(k)
    return {"items": items(), "cleared": gone}


def locked(fn, *a):
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "clear-sessions.lock", "w") as lk:  # the job and the panel
        fcntl.flock(lk, fcntl.LOCK_EX)
        return fn(*a)


def test():
    import tempfile
    global HOME, STATE
    old = notchdb.path
    with tempfile.TemporaryDirectory() as d:
        HOME = Path(d)
        STATE = HOME / "state"
        STATE.mkdir()
        notchdb.path = lambda: STATE / "dev-notch.db"
        cards = HOME / "app-cards"
        card = lambda k, dep, **x: {"worktree": str(cards / f"{k}-t"), "title": k, "deploy": {"deployed": dep}, "deployed_at": 5, **x}
        notchdb.cards_save({"shipAAAA": card("shipAAAA", True), "openBBBB": card("openBBBB", False), "wipsCCCC": card("wipsCCCC", True), "keepDDDD": card("keepDDDD", True, purge=False)}, STATE / "dev-notch.db")
        (cards / "wipsCCCC-t").mkdir(parents=True)  # not a git folder: counts as uncommitted
        sid = lambda n: f"{n:08d}-0000-4000-8000-000000000000"
        apps = HOME / "Library/Application Support/Claude/claude-code-sessions/a/b"
        apps.mkdir(parents=True)

        def app(n, cwd, title, **x):
            (apps / f"local_{sid(n)}.json").write_text(json.dumps({"sessionId": f"local_{sid(n)}", "cliSessionId": sid(n), "cwd": str(cwd), "title": title, "isArchived": False, **x}))

        def logf(n, cwd, text="Use the card-task skill: x"):
            p = proj_dir(cwd) / f"{sid(n)}.jsonl"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"type": "user", "message": {"content": text}}) + "\n")
            return p
        app(1, cards / "shipAAAA-t", "Use the card-review skill for x")
        both = logf(1, cards / "shipAAAA-t")
        (both.with_suffix("") / "subagents").mkdir(parents=True)
        fix = logf(2, cards / "shipAAAA-fix-low-1", "Read .card-flow/prompt.md in this folder")  # its worktree and its place in the app are gone
        app(3, HOME / "tool", "fix: #shipAAAA hero")
        chat = logf(3, HOME / "tool")
        other = [logf(4, cards / "openBBBB-t"), logf(5, HOME / "tool")]
        app(5, HOME / "tool", "about #shipAAAAx and #openBBBB")
        logf(6, cards / "wipsCCCC-t")
        logf(10, cards / "wipsCCCC-fix-dev-1", "Read .card-flow/prompt.md in this folder")  # its own worktree is gone, the task's isn't clean
        logf(7, cards / "keepDDDD-t")
        app(8, cards / "shipAAAA-t", "Use the card-task skill")  # in the app only: nothing here to clear
        logf(9, cards / "shipAAAA-t")
        (HOME / ".claude/sessions").mkdir()
        (HOME / f".claude/sessions/{os.getpid()}.json").write_text(json.dumps({"sessionId": sid(9), "status": "busy"}))
        (apps / "local_x.json").write_text("{half")
        got = lambda: {int(x["id"][:8]): x for x in items()}
        g = got()
        assert sorted(g) == [1, 2, 3, 6, 7, 9, 10], g
        assert g[1]["what"] == "PR review fixes" and g[2]["what"] == "Fix round 1, low risk" and g[2]["folder"] == "shipAAAA-fix-low-1" and g[6]["what"] == "Card task", g
        assert g[1]["on"] and not g[3]["on"] and not g[3]["why"]
        assert [g[n]["why"] for n in (6, 10, 7, 9)] == ["Uncommitted changes", "Uncommitted changes", "You keep this task", "Working now"]
        keep(sid(2), True)
        assert clear() == {"ok": True, "cleared": 1} and not both.exists() and fix.exists() and chat.exists() and clear()["cleared"] == 0
        gone = listing()["cleared"]
        assert len(gone) == 1 and gone[0]["back"] and gone[0]["short"] == "shipAAAA" and "log" not in gone[0], gone
        keep(sid(2), False)
        keep(sid(3), False)
        assert clear()["cleared"] == 2 and not fix.parent.exists() and not chat.exists() and all(p.exists() for p in other)
        assert back(sid(1)) == {"ok": True} and both.exists() and (both.with_suffix("") / "subagents").is_dir() and got()[1]["why"] == "You kept it"
        assert clear()["cleared"] == 0 and "error" in back(sid(1)) and len(listing()["cleared"]) == 2
    notchdb.path = old
    print("ok")


if __name__ == "__main__":
    if (job := os.environ.get("XPC_SERVICE_NAME", "")).count(".") and not job.startswith("application."):  # run by launchd: a heartbeat for Jobs' Last run
        (beats := STATE / "beats").mkdir(parents=True, exist_ok=True); (beats / job).touch()
    notchdb.capture()  # under launchd its output goes to job_log
    a = sys.argv[1:]
    if "--test" in a:
        test()
        sys.exit()
    if a[:1] in (["--keep"], ["--back"]) and not (len(a) > 1 and ID.fullmatch(a[1])):
        out = {"error": "bad session id"}
    elif a[:1] == ["--keep"]:
        out = locked(keep, a[1], a[2:] == ["on"])
    elif a[:1] == ["--back"]:
        out = locked(back, a[1])
    elif a == ["--clear"]:
        out = locked(clear)
    elif a in ([], ["--list"]):
        out = listing()
    else:
        sys.exit(__doc__)
    if not (a == ["--clear"] and notchdb.job_name()):  # the job's log line says it already
        print(json.dumps(out, ensure_ascii=False))
