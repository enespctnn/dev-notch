#!/usr/bin/env -S python3 -I
"""Finds unnecessary files in the home folder (Library, credentials and settings left out).

  claude-review.py --rules   free: rule matches only (caches, empties, copies, installers…) -> RULES
  claude-review.py           rules, then asks Claude about everything the rules can't decide -> SUGGESTIONS
  claude-review.py --list    dry run: counts only

Claude gets names, sizes and ages (no file contents) through `claude -p` with every tool turned off; only
answers naming a path from the list are kept. Nothing is removed here: tg-cleanup.py --scan puts both lists
in Dev Notch's Cleanup section. --rules runs inside every scan; the full Claude review runs from the daily
cleanup job (tg-cleanup.py --scan --weekly) once its last review is 7+ days old.
"""
import json, os, re, shutil, subprocess, sys, time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import notchdb  # noqa: E402  logs, notifications and Claude usage, in dev-notch.db

HOME = Path.home()
# Never listed, never offered: credentials, settings, apps and Claude's own data.
DENY = {"Library", ".Trash", "Applications", ".ssh", ".gnupg", ".aws", ".kube", ".claude", ".codex", ".copilot", ".config",
        ".local", ".docker", ".n8n", ".postman", ".mcpjam", ".vscode-shared", ".zsh_sessions", "Public"}
SKIP = {"node_modules", ".next", "dist", ".git", ".turbo", "build", ".venv", "venv", "__pycache__", ".DS_Store", "Pods"}  # caches inside projects are tg-cleanup's job
DETAIL_DEPTH = 4  # folders and files this deep (from ~) are listed one by one; deeper only files of 1 MB or more
TOOL_DEPTH = 2    # inside tool dot-folders (~/.npm, ~/.gradle…) Claude only sees folder totals this deep
BIG_KB = 1024
# macOS packages look like one file in Finder: listed as a whole, never looked inside.
PACKAGES = {".photoslibrary", ".musiclibrary", ".tvlibrary", ".imovielibrary", ".fcpbundle", ".logicx", ".band", ".app", ".bundle",
            ".framework", ".plugin", ".kext", ".xcodeproj", ".xcworkspace", ".xcassets", ".sparsebundle", ".lrlibrary", ".pages", ".numbers", ".key"}
RECENT_DAYS = 7   # anything changed this recently is left alone by rules and Claude
BATCH = 1200
# Tool caches the tools rebuild on demand: rule items when 100 MB or more.
CACHES = [".npm/_cacache", ".yarn/berry/cache", ".gradle/caches", ".gradle/wrapper/dists", ".android/cache", ".nvm/.cache", ".expo/native-modules-cache", ".cache"]
CACHE_MIN_KB = 100 * 1024
STATE = HOME / "Library/Application Support/tg-cleanup"
RULES = STATE / "rules.json"
SUGGESTIONS = STATE / "claude.json"
# Claude Code's CLI: on PATH, or where its installers put it
CLAUDE = next((Path(p) for p in [shutil.which("claude"), HOME / ".local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude", HOME / ".claude/local/claude"]
               if p and os.access(p, os.X_OK)), HOME / ".local/bin/claude")
CLEANER = Path(__file__).resolve().parent / "tg-cleanup.py"
NOW = time.time()
COPY = re.compile(r"^(.*) \(\d+\)(\.[^.]+)?$")
SHOT = re.compile(r"^(Screenshot|Screen Recording|Ekran Resmi|Ekran Kaydı|Ekran Görüntüsü) ")




def log(msg):
    notchdb.log(msg, notchdb.job_name() or "cleanup")


def age(mtime):
    return int((NOW - mtime) // 86400)


def du_kb(p):
    r = subprocess.run(["du", "-sk", str(p)], capture_output=True, text=True)
    return int(r.stdout.split()[0]) if r.returncode == 0 and r.stdout else 0


def untracked(repo):
    """Files git doesn't know about inside a repo; tracked files are never offered."""
    r = subprocess.run(["git", "-C", str(repo), "ls-files", "--others", "--exclude-standard", "--directory"], capture_output=True, text=True, timeout=120)
    out = []
    for l in r.stdout.splitlines():
        p = repo / l.rstrip("/")
        if l and not set(Path(l).parts) & SKIP and p.exists() and not p.is_symlink():
            out.append({"path": str(p), "type": "dir" if p.is_dir() else "file", "kb": du_kb(p) if p.is_dir() else p.stat().st_size // 1024, "age_days": age(p.stat().st_mtime)})
    return out


def walk(d, depth, out, tool=False):
    """Adds d's entries to out; returns (files, kb, newest mtime) under d."""
    files, kb, newest = 0, 0, 0
    try:
        kids = list(os.scandir(d))
    except OSError:
        return 0, 0, 0
    for e in kids:
        if e.name in SKIP or e.is_symlink() or (depth == 1 and (e.name in DENY or (e.name.startswith(".") and not e.is_dir()))):
            continue
        p = Path(e.path)
        in_tool = tool or (depth == 1 and e.name.startswith("."))
        try:
            if e.is_dir():
                if (p / ".git").exists():  # a repo or worktree: only its untracked files
                    out += untracked(p)
                    continue
                if p.suffix.lower() in PACKAGES:
                    out.append({"path": e.path, "type": "package", "kb": du_kb(p), "age_days": age(e.stat().st_mtime)})
                    continue
                f, k, n = walk(p, depth + 1, out, in_tool)
                if depth <= (TOOL_DEPTH if in_tool else DETAIL_DEPTH):
                    out.append({"path": e.path, "type": "dir", "files": f, "kb": k, "age_days": age(n or e.stat().st_mtime)})
            else:
                st = e.stat()
                f, k, n = 1, st.st_size // 1024, st.st_mtime
                if not in_tool and (depth <= DETAIL_DEPTH or k >= BIG_KB):
                    out.append({"path": e.path, "type": "file", "kb": k, "age_days": age(n)})
        except OSError:
            continue
        files, kb, newest = files + f, kb + k, max(newest, n)
    return files, kb, newest


def is_empty(d):
    """Truly empty: the walk's file count skips repos and caches, so look at the folder itself."""
    if str(d).startswith(str(HOME) + "/."):  # tools may expect their own empty folders
        return False
    try:
        return not any(n not in (".DS_Store", ".localized") for n in os.listdir(d))
    except OSError:
        return False


def rules(listing):
    """Items a script can decide without judgment: {path: reason}."""
    found = {}
    for c in CACHES:
        p = HOME / c
        if p.is_dir() and not p.is_symlink():
            kids = [p] if c != ".cache" else [k for k in p.iterdir() if k.is_dir() and not k.is_symlink()]  # ~/.cache: per tool
            for k in kids:
                if du_kb(k) >= CACHE_MIN_KB:
                    found[str(k)] = "tool cache, rebuilt on demand"
    for ext in (".vscode/extensions", ".cursor/extensions"):  # versions the editor itself marked obsolete
        try:
            for name in json.loads((HOME / ext / ".obsolete").read_text()):
                if (HOME / ext / name).is_dir():
                    found[str(HOME / ext / name)] = "extension version the editor marked obsolete"
        except (OSError, ValueError):
            pass
    by_path = {e["path"]: e for e in listing}
    for e in listing:
        if e["age_days"] < RECENT_DAYS:
            continue
        p, name = Path(e["path"]), Path(e["path"]).name
        m = COPY.match(name)
        if name.startswith(".") or ".localized" in e["path"] or p.parent == HOME:  # hidden/system files and ~/Documents-level folders are left alone
            continue
        if e["type"] == "dir" and is_empty(p):
            found[e["path"]] = "empty folder"
        elif e["type"] == "file" and e["kb"] == 0 and p.stat().st_size == 0:
            found[e["path"]] = "empty file"
        elif m and (orig := by_path.get(str(p.with_name(m[1] + (m[2] or ""))))) and orig["kb"] == e["kb"]:
            found[e["path"]] = f"copy of {orig['path'].rsplit('/', 1)[-1]}"
        elif p.suffix.lower() in (".dmg", ".pkg", ".iso") and e["age_days"] >= 14:
            found[e["path"]] = f"installer, {e['age_days']} days old"
        elif SHOT.match(name) and e["age_days"] >= 30:
            found[e["path"]] = f"screenshot, {e['age_days']} days old"
        elif p.suffix.lower() == ".log" and e["age_days"] >= 30:
            found[e["path"]] = f"log, {e['age_days']} days old"
        elif p.suffix.lower() == ".zip" and (p.with_suffix("")).is_dir() and e["age_days"] >= 14:
            found[e["path"]] = "archive already extracted next to it"
    return found


def ask(listing):
    prompt = (
        "Below is a JSON list of files and folders in a developer's Mac home folder (path, type, size in KB, files inside a folder, days since last change). "
        "Folders are listed with their totals, and their contents may be listed too. Simple cases (caches, empty items, copies, installers, screenshots, logs) were already handled. "
        "Pick every entry that is very likely unnecessary now, for example: old exports and builds, scratch and temp files, downloads already used, "
        "abandoned prototypes, handoff notes or analyses older than 30 days, leftover backups, old versions of tools no longer used. "
        "Prefer one folder over many files inside it. Report all you find; there is no limit. "
        "Be conservative. Never pick: source code or project folders that may still be in use, "
        "personal or official documents (contracts, invoices, IDs, payslips, CVs), photos and music a person keeps, "
        "credentials or config (.env, keys, certificates, dotfiles), installed tools or runtimes still in use. "
        "Use the exact path strings from the list, each with a reason under 12 words.\n\n"
        + json.dumps(listing)
    )
    schema = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {"path": {"type": "string"}, "reason": {"type": "string"}}, "required": ["path", "reason"]}}}, "required": ["items"]}
    cmd = [str(CLAUDE), "-p", "--model", "sonnet", "--effort", "medium", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
           "--settings", json.dumps({"disableAllHooks": True}), "--output-format", "json", "--json-schema", json.dumps(schema), "--max-budget-usd", "0.50"]  # a batch is about $0.06
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=900)
    notchdb.usage("cleanup-review", "weekly review", r.stdout)
    if r.returncode != 0:
        raise RuntimeError(f"claude failed ({r.returncode}): {(r.stderr or r.stdout)[-400:]}")
    out = json.loads(r.stdout)
    data = out.get("structured_output") or json.loads(out.get("result") or "{}")
    return data.get("items", []), out.get("total_cost_usd", 0)


def main():
    listing = []
    walk(HOME, 1, listing)
    found = rules(listing)
    STATE.mkdir(parents=True, exist_ok=True)
    RULES.write_text(json.dumps({"checked_at": int(NOW), "items": [{"path": p, "reason": r} for p, r in sorted(found.items())]}, indent=1))
    covered = tuple(p.rstrip("/") + "/" for p in found)
    rest = sorted((e for e in listing if e["path"] not in found and not e["path"].startswith(covered) and e["age_days"] >= RECENT_DAYS), key=lambda e: e["path"])
    if "--list" in sys.argv:
        print(f"{len(listing)} entries: {len(found)} decided by rules, {len(rest)} for Claude in {-(-len(rest) // BATCH)} batches")
        return
    if "--rules" in sys.argv:
        return
    allowed = {e["path"] for e in rest}
    items, cost, failed = [], 0.0, None
    for i in range(0, len(rest), BATCH):  # every entry goes to Claude: no cap
        try:
            got, c = ask(rest[i:i + BATCH])
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:  # keep the batches already paid for, and still scan below
            failed = "Claude Code isn't installed: get it from claude.com/claude-code" if isinstance(e, FileNotFoundError) else str(e)[-300:]
            break
        items += got
        cost += c
    if failed and not cost:  # nothing was reviewed: today's free scan still runs, and the review tries again tomorrow
        log(f"review failed: {failed}")
        subprocess.run([str(CLEANER), "--scan"], env={**os.environ, "TG_SKIP_RULES": "1"}, timeout=900)
        sys.exit(1)
    items = [{"path": i["path"], "reason": i["reason"][:120]} for i in items if i.get("path") in allowed]
    SUGGESTIONS.write_text(json.dumps({"reviewed_at": int(NOW), "items": items}, indent=1))
    log(f"{len(found)} rule matches; Claude: {len(items)} suggestions from {len(rest)} entries (cost ${cost:.3f})" + (f"; stopped early: {failed}" if failed else ""))
    subprocess.run([str(CLEANER), "--scan"], env={**os.environ, "TG_SKIP_RULES": "1"}, timeout=900)  # rules.json is fresh already


if __name__ == "__main__":
    notchdb.capture()  # run by the cleanup job (tg-cleanup --weekly): its output goes to that job's log
    main()
