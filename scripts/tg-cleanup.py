#!/usr/bin/env -S python3 -I
"""Finds and removes stale local git branches, worktrees and build caches in the projects folder (Dev Notch Settings).

  tg-cleanup.py --scan            write candidates, and the worktrees that can't go yet, to REPORT (removes nothing)
  tg-cleanup.py --scan --weekly   same, but first runs claude-review.py's Claude review when the last one is
                                  7+ days old (it rescans itself); the daily job uses this, Dev Notch's Scan now doesn't
  tg-cleanup.py --apply ID [ID…]  remove those candidates from the last report, re-checking each first
  tg-cleanup.py --delete ID [ID…] same, but folders are deleted permanently instead of moved to the Trash
  tg-cleanup.py --test            self-check of the branch labels

Never removes work that isn't on GitHub: worktrees must have no uncommitted changes and no
unpushed commits, branches must be merged or match their deleted remote branch exactly.
Folders go to the Trash; deleted branches are logged with their SHA (`git branch NAME SHA` restores).
Run daily by Dev Notch's built-in cleanup job (--weekly once the Claude review is switched on); Dev Notch shows the report.
"""
import json, os, shutil, socket, subprocess, sys, time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import notchdb  # noqa: E402  logs, notifications and Claude usage, in dev-notch.db

HOME = Path.home()
def _projects():
    """The projects folder from Dev Notch's config.json (Settings > Projects folder); ~/Developer when unset."""
    try:
        p = json.loads((HOME / "Library/Application Support/dev-notch/config.json").read_text()).get("projects") or ""
    except (OSError, ValueError):
        p = ""
    return Path(os.path.expanduser(p or "~/Developer"))


ROOT = Path(os.environ["TG_CLEANUP_ROOT"]) if "TG_CLEANUP_ROOT" in os.environ else _projects()  # env override is for tests
DAYS = 14
FRESH_DAYS = 2  # items touched in the last 2 days are listed but start unticked in Dev Notch
BASES = ["main", "master", "test", "staging", "prep"]
CACHES = ["node_modules", ".next", "dist"]
STATE = Path(os.environ.get("TG_CLEANUP_STATE", HOME / "Library/Application Support/tg-cleanup"))
REPORT = STATE / "report.json"
SUGGESTIONS = STATE / "claude.json"  # Claude's picks, written weekly by claude-review.py
RULES = STATE / "rules.json"  # rule matches (caches, empties, copies…), written by claude-review.py --rules during each scan
REVIEW = Path(__file__).resolve().parent / "claude-review.py"
# Same deny list as claude-review.py: suggestions there are never removed.
DENY = {"Library", ".Trash", "Applications", ".ssh", ".gnupg", ".aws", ".kube", ".claude", ".codex", ".copilot", ".config",
        ".local", ".docker", ".n8n", ".postman", ".mcpjam", ".vscode-shared", ".zsh_sessions", "Public"}
LOG = STATE / "tg-cleanup.log" if "TG_CLEANUP_STATE" in os.environ else HOME / "Library/Logs/tg-cleanup.log"
NOW = time.time()


def log(msg):
    line = f"{time.strftime('%F %T')} {msg}"
    if sys.stdout.isatty():
        print(line)
    if "TG_CLEANUP_STATE" in os.environ:  # the tests' own log file
        with LOG.open("a") as f:
            f.write(line + "\n")
    else:
        notchdb.log(msg, notchdb.job_name() or "cleanup")


def git(repo, *args, timeout=60):
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:  # a slow remote must not stop the whole scan
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def age_days(ts):
    return max(0, int((NOW - ts) // 86400))  # a file written during the scan


def du_kb(path):
    r = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True)
    return int(r.stdout.split()[0]) if r.returncode == 0 and r.stdout else 0


def main_repos():
    out = []
    for depth in (1, 2, 3):
        for g in ROOT.glob("/".join(["*"] * depth) + "/.git"):
            if g.is_dir() and "node_modules" not in g.parts:
                out.append(g.parent)
    return sorted(set(out))


def worktrees(repo):
    wts, cur = [], {}
    for line in (git(repo, "worktree", "list", "--porcelain") or "").splitlines() + [""]:
        if not line:
            if cur:
                wts.append(cur)
            cur = {}
        elif " " in line:
            k, v = line.split(" ", 1)
            cur[k] = v
        else:
            cur[line] = True
    return wts  # the first entry is the main worktree


def unpushed(repo, ref):
    out = git(repo, "rev-list", "--count", ref, "--not", "--remotes")
    return out is None or int(out) > 0


def pr_states(repo):
    """The newest pull request per head branch, from the GitHub CLI. Empty when gh is missing or not signed in."""
    try:
        r = subprocess.run(["gh", "pr", "list", "--state", "all", "--limit", "500", "--json", "number,state,headRefName"],
                           cwd=repo, capture_output=True, text=True, timeout=60)
        rows = json.loads(r.stdout) if r.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired, ValueError):
        rows = []
    return {p["headRefName"]: p for p in sorted(rows, key=lambda p: p["number"])}


def branch_tags(name, merged_into, live, up, prs):
    """Labels that help decide whether to keep a branch: [text, tone], tone "ok", "warn" or ""."""
    tags = [[f"merged into {merged_into}", "ok"]] if merged_into else []
    pr = prs.get(name)
    if pr:
        state = pr["state"].lower()
        tags.append([f"PR #{pr['number']} {state}", {"merged": "ok", "closed": "warn", "open": "warn"}.get(state, "")])
    elif prs:  # gh answered, and no PR ever came from this branch
        tags.append(["no PR", ""])
    tags.append(["on GitHub", ""] if name in live else ["deleted on GitHub", ""] if up else ["never pushed", "warn"])
    tags.append(["nothing unpushed", "ok"])
    return tags


def last_facts():
    """Each repo's branch facts from the last report, used for repos GitHub doesn't answer for."""
    try:
        return json.loads(REPORT.read_text()).get("facts", {})
    except (OSError, ValueError):
        return {}


def still_true(repo, facts):
    """The old facts that still hold: branches that haven't moved since."""
    now = dict(l.split("|") for l in (git(repo, "for-each-ref", "refs/heads", "--format=%(refname:short)|%(objectname)") or "").splitlines())
    return {n: f for n, f in facts.items() if now.get(n) == f["sha"]}


def branch_facts(repo):
    """Which local branches are safe to delete, and why. None when GitHub didn't answer."""
    git(repo, "fetch", "origin", "--quiet", timeout=120)  # no --prune: deleted remote refs stay for the check below
    heads = git(repo, "ls-remote", "--heads", "origin", timeout=60)
    if heads is None:  # GitHub didn't answer: without the live list every pushed branch would look deleted
        log(f"{repo}: couldn't list GitHub branches, using what the last scan knew")
        return None
    live = {line.split("refs/heads/", 1)[-1] for line in heads.splitlines()}
    bases = [b for b in BASES if git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{b}")]
    merged = {}  # branch -> the first base it is merged into
    for b in bases:
        for n in (git(repo, "branch", "--format=%(refname:short)", "--merged", f"origin/{b}") or "").split():
            merged.setdefault(n, b)
    prs = pr_states(repo)
    facts = {}
    fmt = "%(refname:short)|%(objectname)|%(committerdate:unix)|%(upstream:short)"
    for line in (git(repo, "for-each-ref", "refs/heads", f"--format={fmt}") or "").splitlines():
        name, sha, ts, up = line.split("|")
        if name in BASES:
            continue
        age = age_days(int(ts))
        reason = None
        if name in merged and age >= DAYS:
            reason = f"merged into {merged[name]}"
        elif name not in live and not unpushed(repo, sha):
            if up.startswith("origin/"):
                reason = "branch deleted on GitHub, nothing unpushed"
            else:  # never pushed under its own name: only if it was merged into a live branch (e.g. a feature integration branch)
                into = [r.removeprefix("origin/") for r in (git(repo, "branch", "-r", "--format=%(refname:short)", "--contains", sha) or "").split()]
                into = [b for b in into if b in live and b not in BASES]
                if into:
                    reason = f"merged into {into[0]}"
        pr_merged = prs.get(name, {}).get("state") == "MERGED"
        facts[name] = {"sha": sha, "age": age, "reason": reason, "tags": branch_tags(name, merged.get(name), live, up, prs), "merged": bool(merged.get(name)) or pr_merged}
    return facts


def mark_safe(it):
    """safe: nothing of value is lost. Merged branches and their worktrees, build caches, and rule matches qualify;
    Claude's picks and unmerged work don't. Dev Notch ticks only safe items and asks again before removing others."""
    it["safe"] = it["kind"] in ("cache", "junk") or (it["kind"] in ("branch", "worktree") and it.pop("merged", False))
    it.pop("merged", None)
    if it["safe"]:
        it["tags"] = [["safe to remove", "ok"]] + (it["tags"] if "tags" in it else [[it["reason"], ""]])


def newest_mtime(d):
    times = [d.stat().st_mtime]
    for e in os.scandir(d):
        if e.name in CACHES:
            continue
        try:
            times.append(e.stat(follow_symlinks=False).st_mtime)
        except OSError:
            pass
    return max(times)


def busy_dirs():
    """Working folders of running processes (dev servers, shells): never remove these."""
    r = subprocess.run(["lsof", "-a", "-d", "cwd", "-Fn"], capture_output=True, text=True)
    return {Path(l[1:]) for l in r.stdout.splitlines() if l.startswith("n/")}


def open_cards():
    """Short ids of the cards card-flow still watches: it removes their worktrees itself once they're deployed."""
    try:
        return {k for k, v in notchdb.cards_load().items() if not v.get("archived")}
    except Exception:  # no database yet, or it's busy: the worktree is still listed, as not merged yet
        return set()


def blocked_why(path, wt, dirty, ahead, running, cards):
    """Why a worktree can't go yet, the first thing to sort out first. dirty: git status' output, None when it failed."""
    if ROOT not in path.parents:
        return "Outside the projects folder"
    if wt.get("locked"):
        return "Locked in git"
    if running:
        return "A program is running in it"
    if dirty is None:
        return "Git can't read it"
    if dirty:
        n = len(dirty.splitlines())
        return f"{n} uncommitted file{'' if n == 1 else 's'}"
    if ahead:
        return "Unpushed commits"
    return "Card still open" if path.name.split("-")[0] in cards else "Not merged yet"


def scan():
    global NOW
    NOW = time.time()  # the job may have waited hours for a network
    items, blocked, skipped_wt, cards = [], [], set(), open_cards()
    old, all_facts, unreachable = last_facts(), {}, []
    busy = busy_dirs()
    for repo in main_repos():
        rel = str(repo.relative_to(ROOT))
        facts = branch_facts(repo)
        if facts is None:
            unreachable.append(rel)
            facts = still_true(repo, old.get(rel, {}))
        all_facts[rel] = facts
        checked_out = set()
        for n, wt in enumerate(worktrees(repo)):
            path = Path(wt["worktree"])
            br = wt.get("branch", "").removeprefix("refs/heads/")
            if br:
                checked_out.add(br)
            if n == 0:  # the main worktree is the repo itself: never removed
                continue
            if not path.exists():
                continue
            # Only worktrees under ROOT can go: others (e.g. a Claude session's scratchpad) may be in use elsewhere.
            running = any(b == path or path in b.parents for b in busy)
            dirty, head_ts, ahead = git(path, "status", "--porcelain"), git(path, "log", "-1", "--format=%ct"), unpushed(path, "HEAD")
            f = facts.get(br, {})
            age = age_days(max(int(head_ts or 0), newest_mtime(path)))
            reason = f.get("reason") or (f"untouched {age} days" if age >= DAYS else None)
            if ROOT not in path.parents or wt.get("locked") or running or dirty is None or dirty or head_ts is None or ahead or not reason:
                blocked.append({"kind": "worktree", "repo": rel, "path": str(path), "branch": br, "reason": blocked_why(path, wt, dirty, ahead, running, cards), "age": age, "kb": du_kb(path)})
                continue
            skipped_wt.add(path)
            tags = [["no local changes", "ok"]] + ([] if f.get("reason") else [[f"untouched {age} days", ""]]) + f.get("tags", [])
            items.append({"kind": "worktree", "repo": rel, "path": str(path), "branch": br, "reason": reason, "tags": tags, "merged": f.get("merged", False), "age": age, "kb": du_kb(path), "fresh": age < FRESH_DAYS})
        for name, f in facts.items():
            if f["reason"] and name not in checked_out:
                items.append({"kind": "branch", "repo": rel, "path": str(repo), "branch": name, "sha": f["sha"], "reason": f["reason"], "tags": f["tags"], "merged": f["merged"], "age": f["age"], "kb": 0, "fresh": f["age"] < FRESH_DAYS})
    # build caches in projects nobody touched for DAYS
    pkgs = [p for d in (1, 2, 3) for p in ROOT.glob("/".join(["*"] * d) + "/package.json")]
    for pkg in pkgs:
        proj = pkg.parent
        if any(p in CACHES for p in proj.relative_to(ROOT).parts):
            continue
        if any(proj == w or w in proj.parents for w in skipped_wt):
            continue
        age = age_days(newest_mtime(proj))
        if age < DAYS or any(b == proj or proj in b.parents for b in busy):
            continue
        for c in CACHES:
            if (proj / c).is_dir():
                items.append({"kind": "cache", "repo": str(proj.relative_to(ROOT)), "path": str(proj / c), "reason": f"project untouched {age} days", "age": age, "kb": du_kb(proj / c)})
    items += suggested(busy)
    for it in items:
        it["id"] = f"{it['kind']}:{it['path']}:{it.get('branch', '')}"
        mark_safe(it)
    STATE.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps({"scanned_at": int(NOW), "days": DAYS, "items": items, "blocked": blocked, "facts": all_facts, "unreachable": unreachable}, indent=1))
    log(f"scan: {len(items)} candidates, {sum(i['kb'] for i in items) // 1024} MB")


PERMANENT = False


def file_ok(p, busy=None):
    """A suggested path may go only if git doesn't track anything in it and nothing runs in it."""
    rel = p.relative_to(HOME).parts if HOME in p.parents else ()
    if len(rel) < 2 or rel[0] in DENY or not p.exists() or p.is_symlink():
        return False  # outside home, a top-level home folder, or a denied place
    if p.is_dir() and (any(p.glob(".git")) or any(p.glob("*/.git")) or any(p.glob("*/*/.git"))):
        return False  # holds a repo or worktree
    top = git(p if p.is_dir() else p.parent, "rev-parse", "--show-toplevel")
    if top and git(top, "ls-files", "--", str(p)):
        return False  # tracked by git
    busy = busy_dirs() if busy is None else busy
    return not any(b == p or p in b.parents for b in busy)


def review_due():
    """The paid Claude review runs at most once a week: due when claude.json is missing or 7+ days old."""
    try:
        return time.time() - json.loads(SUGGESTIONS.read_text()).get("reviewed_at", 0) >= 7 * 86400 - 3600
    except (OSError, ValueError):
        return True


def suggested(busy):
    """Rule matches (kind junk, ticked) and Claude's picks (kind file, unticked), re-checked now."""
    if "TG_SKIP_RULES" not in os.environ and REVIEW.exists():
        subprocess.run([str(REVIEW), "--rules"], capture_output=True, timeout=900)
    out, seen = [], set()
    for src, kind in ((RULES, "junk"), (SUGGESTIONS, "file")):
        try:
            data = json.loads(src.read_text())
        except (OSError, ValueError):
            continue
        for s in data.get("items", []):
            p = Path(s["path"])
            if s["path"] in seen or not file_ok(p, busy):
                continue
            seen.add(s["path"])
            out.append({"kind": kind, "repo": f"~/{p.relative_to(HOME).parts[0]}", "path": str(p), "reason": s["reason"] if kind == "junk" else f"Claude: {s['reason']}",
                        "age": age_days(p.stat().st_mtime), "kb": du_kb(p), "suggested": kind == "file"})
    return out


def trash(path):
    if PERMANENT:
        shutil.rmtree(path) if path.is_dir() else path.unlink()
        return None
    dest = HOME / ".Trash" / f"{path.name}-{time.strftime('%Y%m%d-%H%M%S')}"
    if dest.exists():  # several node_modules in one second: the next ones would land inside it or fail
        dest = dest.with_name(f"{dest.name}-{time.time_ns()}")
    shutil.move(str(path), dest)
    return dest


def where(dest):
    return f"Trash ({dest.name})" if dest else "deleted permanently"


def prune(report, gone):
    """Takes what was removed off the report: a worktree's branch goes with it, and so does anything inside a removed folder."""
    dirs = [Path(i["path"]) for i in report["items"] if i["id"] in gone and i["kind"] != "branch"]
    brs = {(i["repo"], i["branch"]) for i in report["items"] if i["id"] in gone and i.get("branch")}
    report["items"] = [i for i in report["items"] if i["id"] not in gone and (i["kind"] != "branch" or (i["repo"], i["branch"]) not in brs)
                       and (i["kind"] == "branch" or not any(d in Path(i["path"]).parents for d in dirs))]
    return report


def apply(ids):
    report = json.loads(REPORT.read_text())
    want, busy, gone = set(ids), busy_dirs(), set()
    in_use = lambda p: any(b == p or p in b.parents for b in busy)
    for it in report["items"]:
        if it["id"] not in want:
            continue
        p = Path(it["path"])
        try:
            if it["kind"] == "worktree":
                if not p.exists() or git(p, "status", "--porcelain") != "" or unpushed(p, "HEAD"):
                    log(f"kept worktree {p}: changed since the scan"); continue
                if (git(p, "symbolic-ref", "-q", "--short", "HEAD") or "") != (it["branch"] or ""):
                    log(f"kept worktree {p}: it's on another branch since the scan"); continue
                if in_use(p) or Path(git(p, "rev-parse", "--path-format=absolute", "--git-dir") or "/", "locked").exists():
                    log(f"kept worktree {p}: in use or locked"); continue
                main = Path(git(p, "rev-parse", "--path-format=absolute", "--git-common-dir")).parent
                sha = git(p, "rev-parse", "HEAD")
                dest = trash(p)
                git(main, "worktree", "prune")
                log(f"worktree {p} -> {where(dest)}, HEAD {sha}")
                if it["branch"] and git(main, "branch", "-D", it["branch"]) is not None:
                    log(f"branch {it['repo']}:{it['branch']} deleted (restore: git branch {it['branch']} {sha})")
                gone.add(it["id"])
            elif it["kind"] == "branch":
                if git(p, "rev-parse", "--verify", "--quiet", f"refs/heads/{it['branch']}") != it["sha"]:
                    log(f"kept branch {it['repo']}:{it['branch']}: moved since the scan"); continue
                if git(p, "branch", "-D", it["branch"]) is not None:
                    log(f"branch {it['repo']}:{it['branch']} deleted (restore: git branch {it['branch']} {it['sha']})")
                    gone.add(it["id"])
            elif it["kind"] in ("file", "junk"):
                if not file_ok(p, busy):
                    log(f"kept {p}: changed or in use since the scan"); continue
                log(f"file {p} -> {where(trash(p))}")
                gone.add(it["id"])
            elif it["kind"] == "cache" and p.is_dir() and p.name in CACHES:
                if in_use(p.parent):
                    log(f"kept cache {p}: a program is running in its project"); continue
                dest = trash(p)
                log(f"cache {p} -> {where(dest)}")
                gone.add(it["id"])
        except Exception as e:  # one failure must not stop the rest
            log(f"failed {it['id']}: {e}")
    # no rescan: a full scan (fetch, gh, du, the rules review) took minutes and the panel gave up waiting
    tmp = REPORT.with_suffix(".tmp")
    tmp.write_text(json.dumps(prune(report, gone), indent=1))
    tmp.replace(REPORT)


if __name__ == "__main__":
    if (job := os.environ.get("XPC_SERVICE_NAME", "")).count(".") and not job.startswith("application."):  # run by launchd: a heartbeat for Jobs' Last run (logs change only when there's news)
        (beats := Path.home() / "Library/Application Support/dev-notch/beats").mkdir(parents=True, exist_ok=True); (beats / job).touch()
    notchdb.capture()  # under launchd its output goes to job_log
    LOG.parent.mkdir(parents=True, exist_ok=True)
    if sys.argv[1:2] == ["--scan"]:
        if job.endswith(".cleanup") and "TG_SKIP_RULES" not in os.environ:  # the daily job, not Scan now or claude-review.py's rescan
            notchdb.wait_online()
        if "--weekly" in sys.argv and "TG_SKIP_RULES" not in os.environ and REVIEW.exists() and review_due():
            sys.exit(subprocess.run([str(REVIEW)], timeout=3600).returncode)  # rules + Claude, then it runs --scan
        scan()
    elif sys.argv[1:2] == ["--apply"] and len(sys.argv) > 2:
        apply(sys.argv[2:])
    elif sys.argv[1:2] == ["--delete"] and len(sys.argv) > 2:  # like --apply, but folders skip the Trash
        PERMANENT = True
        apply(sys.argv[2:])
    elif sys.argv[1:2] == ["--test"]:
        prs = {"a": {"number": 7, "state": "MERGED"}, "b": {"number": 8, "state": "CLOSED"}}
        assert branch_tags("a", "main", set(), "origin/a", prs) == [["merged into main", "ok"], ["PR #7 merged", "ok"], ["deleted on GitHub", ""], ["nothing unpushed", "ok"]]
        assert branch_tags("b", None, {"b"}, "origin/b", prs)[:2] == [["PR #8 closed", "warn"], ["on GitHub", ""]]
        assert branch_tags("c", None, set(), "", prs)[:2] == [["no PR", ""], ["never pushed", "warn"]]
        assert branch_tags("c", None, set(), "", {})[0] == ["never pushed", "warn"]  # gh unavailable: no PR label at all
        for it, safe in (({"kind": "branch", "merged": True, "tags": [["x", ""]]}, True), ({"kind": "worktree", "merged": False, "tags": [["no PR", ""]]}, False),
                         ({"kind": "junk", "reason": "empty folder"}, True), ({"kind": "file", "reason": "Claude: old"}, False)):
            mark_safe(it)
            assert it["safe"] is safe and "merged" not in it and (it.get("tags", [[""]])[0][0] == "safe to remove") is safe, it
        assert it.get("tags") is None  # an unsafe Claude pick keeps its plain reason
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for a in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], ["branch", "a"], ["branch", "b"]):
                assert git(d, *a) is not None, a
            sha = git(d, "rev-parse", "a")
            assert list(still_true(d, {"a": {"sha": sha}, "b": {"sha": "moved"}, "gone": {"sha": sha}})) == ["a"]
        w = ROOT / "repo-cards/Ab12-x"
        for args, why in ((({}, "", False, True, set()), "A program is running in it"), (({}, " M a\n?? b", True, False, set()), "2 uncommitted files"), (({}, None, True, False, set()), "Git can't read it"),
                          (({}, "", True, False, {"Ab12"}), "Unpushed commits"), (({}, "", False, False, {"Ab12"}), "Card still open"), (({}, "", False, False, set()), "Not merged yet")):
            assert blocked_why(w, *args) == why, (args, why)
        assert blocked_why(Path("/elsewhere/x"), {}, "", False, False, set()) == "Outside the projects folder"
        rep = {"items": [{"id": "w", "kind": "worktree", "repo": "r", "path": "/p/r-cards/x", "branch": "x"}, {"id": "b", "kind": "branch", "repo": "r", "path": "/p/r", "branch": "x"},
                         {"id": "c", "kind": "cache", "repo": "r", "path": "/p/r-cards/x/node_modules"}, {"id": "k", "kind": "branch", "repo": "r", "path": "/p/r", "branch": "y"}]}
        assert [i["id"] for i in prune(rep, {"w"})["items"]] == ["k"]
        print("ok")
    else:
        print(__doc__)
        sys.exit(2)
