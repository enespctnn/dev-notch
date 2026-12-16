#!/usr/bin/env -S python3 -I
"""Claude Code's plugins, skills, agents and commands on this Mac, as JSON, for Dev Notch's Skills tab.

Free by default: reads `claude plugin list --json`, ~/.claude/skills, ~/.claude/agents and ~/.claude/commands,
and counts use from the session logs in ~/.claude/projects (last 30 days, cached for 6 hours).
Each item gets labels worked out here (duplicate install, old cached versions, size, description length, use).

--review asks Claude (sonnet, no tools, names and descriptions only, never file contents) which items to remove,
merge, simplify, improve, update or move, and keeps the answer in skills-review.json. --weekly skips the review
when the last one is under 7 days old or nothing changed since. --test runs a self-check.
"""
import hashlib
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
import notchdb  # noqa: E402  logs, notifications and Claude usage, in dev-notch.db

HOME = Path.home()
ROOT = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
STATE = HOME / "Library/Application Support/dev-notch"
REVIEW = STATE / "skills-review.json"
USAGE = STATE / "skills-usage.json"
NOW = time.time()
DAY = 86400
CLAUDE = next((Path(p) for p in [shutil.which("claude"), HOME / ".local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude", HOME / ".claude/local/claude"]
               if p and os.access(p, os.X_OK)), HOME / ".local/bin/claude")
VERDICTS = ["remove", "redundant", "simplify", "improve", "update", "move"]


def projects():
    try:
        p = json.loads((STATE / "config.json").read_text()).get("projects") or ""
    except (OSError, ValueError):
        p = ""
    return Path(os.path.expanduser(p or "~/Developer"))


def front(path):
    """name and description from a SKILL.md / agent / command file's YAML front matter, plus its line count."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return {}, 0
    meta = {}
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    if m:
        lines = m.group(1).split("\n")
        for i, line in enumerate(lines):
            k = re.match(r"^(name|description):\s*(.*)$", line)
            if not k:
                continue
            v = k.group(2).strip()
            if v in ("", "|", ">", "|-", ">-"):  # block scalar: the indented lines below
                block = []
                for nxt in lines[i + 1:]:
                    if nxt and not nxt[0].isspace():
                        break
                    block.append(nxt.strip())
                v = " ".join(b for b in block if b)
            if v[:1] == v[-1:] == '"':  # YAML's double quotes escape as JSON's do
                try:
                    v = json.loads(v)
                except ValueError:
                    pass
            meta[k.group(1)] = v.strip("'\"")
    return meta, text.count("\n") + 1


def tokens(name, desc):
    # shortcut: chars/4 estimate of what the skill list adds to every session; `claude plugin details` has the exact figure
    return round((len(name) + len(desc)) / 4) + 6


def component(kind, path, name, plugin, source, prefix):
    meta, lines = front(path)
    desc = meta.get("description", "")
    full = f"{prefix}:{name}" if prefix else name
    return {"id": f"{kind}:{full}", "type": kind, "name": full, "plugin": plugin, "source": source, "desc": desc,
            "path": str(path), "lines": lines, "tok": tokens(full, desc)}


def components(base, plugin, source, prefix):
    out = []
    for f in sorted(base.glob("skills/*/SKILL.md")):
        out.append(component("skill", f, f.parent.name, plugin, source, prefix))
    for kind, sub in (("agent", "agents"), ("command", "commands")):
        for f in sorted(base.glob(f"{sub}/*.md")):
            out.append(component(kind, f, f.stem, plugin, source, prefix))
    return out


def plugin_list():
    if not os.access(CLAUDE, os.X_OK):  # Claude Code isn't installed: no plugins, but the skills still list
        return []
    r = subprocess.run([str(CLAUDE), "plugin", "list", "--json"], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"claude plugin list failed: {(r.stderr or r.stdout)[-300:]}")
    return json.loads(r.stdout)


def source_repos(proj):
    """plugin name -> a local clone of the marketplace repo it comes from, for Improve."""
    out = {}
    for f in proj.glob("*/.claude-plugin/marketplace.json"):
        try:
            for p in json.loads(f.read_text()).get("plugins", []):
                out.setdefault(p.get("name"), str(f.parent.parent))
        except (OSError, ValueError):
            continue
    return out


def inventory(plist, proj):
    items, plugins = [], {}
    for p in plist:
        pid = p.get("id", "")
        if "@" not in pid or pid.endswith("@builtin") or p.get("scope") == "managed":
            continue  # built into the Claude app, not something installed
        name, mkt = pid.split("@", 1)
        if p.get("scope") == "project":  # an extra install inside one project: counted on the main entry
            plugins.setdefault(pid, None)
            plugins[pid + "#projects"] = plugins.get(pid + "#projects", 0) + 1
            continue
        org = p.get("scope") == "synced" or bool(p.get("requiredByOrganization"))
        plugins[pid] = {"id": f"plugin:{pid}", "type": "plugin", "name": re.sub(r"~g\d+$", "", name), "pid": pid, "plugin": pid,
                        "market": "organization" if org else mkt, "source": "org" if org else "plugin", "enabled": bool(p.get("enabled")),
                        "version": p.get("version") or "", "updated": p.get("lastUpdated") or p.get("installedAt") or "",
                        "path": p.get("installPath") or "", "scope": p.get("scope"), "required": bool(p.get("requiredByOrganization"))}
    repos = source_repos(proj)
    for pid, pl in list(plugins.items()):
        if not isinstance(pl, dict):
            continue
        pl["projects"] = plugins.get(pid + "#projects", 0)
        kids = components(Path(pl["path"]), pid, pl["source"], pl["name"]) if pl["path"] else []
        for k in kids:
            k["enabled"] = pl["enabled"]
        pl["counts"] = {t: sum(k["type"] == t for k in kids) for t in ("skill", "agent", "command")}
        pl["tok"] = sum(k["tok"] for k in kids) if pl["enabled"] else 0
        pl["repo"] = repos.get(pl["name"], "")
        cache = Path(pl["path"]).parent
        pl["old"] = sum(1 for d in cache.iterdir() if d.is_dir() and d.name != Path(pl["path"]).name) if "/plugins/cache/" in pl["path"] and cache.is_dir() else 0
        items.append(pl)
        items += kids
    # standalone skills: the organization's (skills/synced/<org>/) and your own (skills/<name>/), plus your agents and commands
    for f in sorted((ROOT / "skills/synced").glob("*/*/SKILL.md")):
        items.append(component("skill", f, f.parent.name, "", "org", ""))
    for f in sorted((ROOT / "skills").glob("*/SKILL.md")):
        items.append(component("skill", f, f.parent.name, "", "custom", ""))
    for kind, sub in (("agent", "agents"), ("command", "commands")):
        for f in sorted((ROOT / sub).glob("*.md")):
            items.append(component(kind, f, f.stem, "", "custom", ""))
    for i in items:
        i.setdefault("enabled", True)
    return items


USE_RE = re.compile(r'"name":"Skill","input":\{"skill":"([^"]+)"|"subagent_type":"([^"]+)"|<command-name>/([^<\s]+)')


def usage(days=30):
    """How often each skill, agent and command ran in the last `days` days, from the session logs (cached 6 hours)."""
    try:
        c = json.loads(USAGE.read_text())
        if NOW - c["at"] < 6 * 3600:
            return c["counts"]
    except (OSError, ValueError, KeyError):
        pass
    counts = {}
    for f in (ROOT / "projects").rglob("*.jsonl"):
        try:
            if NOW - f.stat().st_mtime > days * DAY:
                continue
            with open(f, errors="replace") as fh:
                for line in fh:
                    if "Skill" not in line and "subagent_type" not in line and "command-name" not in line:
                        continue
                    for m in USE_RE.finditer(line):
                        key = m.group(1) or m.group(2) or m.group(3)
                        counts[key] = counts.get(key, 0) + 1
        except OSError:
            continue
    STATE.mkdir(parents=True, exist_ok=True)
    USAGE.write_text(json.dumps({"at": int(NOW), "counts": counts}))
    return counts


def label(items, used):
    """Free labels, [text, tone]: worked out from the files and logs alone."""
    names = {}
    for i in items:
        if i["type"] == "plugin":
            names.setdefault(i["name"], []).append(i)
    short = {}
    for i in items:
        if i["type"] != "plugin":
            short.setdefault((i["type"], i["name"].split(":")[-1]), []).append(i)
    for i in items:
        t = []
        if i["type"] == "plugin":
            if not i["enabled"]:
                t.append(["disabled", ""])
            if not i.get("path"):
                t.append(["not downloaded here", ""])
            twins = [o for o in names[i["name"]] if o is not i]
            if twins and twins[0]["market"] == i["market"]:
                t.append(["installed twice", "warn"])
            elif twins:
                t.append([f"also {'installed from' if twins[0].get('path') else 'offered by'} {twins[0]['market']}", "warn"])
            if i["projects"]:
                t.append([f"also installed in {i['projects']} project{'s' if i['projects'] > 1 else ''}", "warn"])
            if i["old"]:
                t.append([f"{i['old']} old version{'s' if i['old'] > 1 else ''} cached", ""])
            if i["tok"] >= 1500:
                t.append([f"~{i['tok'] / 1000:.1f}k tokens every session", "warn"])
            i["used"] = sum(used.get(k["name"], 0) for k in items if k.get("plugin") == i["pid"] and k["type"] != "plugin")
        else:
            i["used"] = used.get(i["name"], 0)
            if not i["enabled"]:
                t.append(["plugin disabled", ""])
            if i["lines"] > 500:
                t.append([f"{i['lines']} lines", "warn"])
            if len(i["desc"]) > 1024:
                t.append(["long description", "warn"])
            elif not i["desc"]:
                t.append(["no description", "warn"])
            twins = [o for o in short[(i["type"], i["name"].split(":")[-1])] if o is not i and o["enabled"] and i["enabled"]]
            if twins:
                t.append([f"same name as {twins[0]['name']}", "warn"])
        if i["type"] != "plugin" or i["counts"]["skill"] + i["counts"]["agent"] + i["counts"]["command"]:
            t.append([f"used {i['used']}× in 30 days", "ok"] if i["used"] else ["not used in 30 days", ""])
        i["tags"] = t
    return items


def digest(items):
    return hashlib.sha1(json.dumps(sorted((i["id"], i.get("desc", ""), i.get("lines", 0), i["enabled"]) for i in items)).encode()).hexdigest()


def ask(items):
    listing = [{"id": i["id"], "from": i["market"] if i["type"] == "plugin" else i["source"], "enabled": i["enabled"],
                **({"skills": i["counts"]["skill"], "agents": i["counts"]["agent"], "commands": i["counts"]["command"], "tokens_every_session": i["tok"]} if i["type"] == "plugin"
                   else {"lines": i["lines"], "description": i["desc"][:300]}),
                "used_30_days": i["used"], "labels": [t for t, _ in i["tags"]]} for i in items]
    prompt = (
        "Below is a JSON list of everything installed in one developer's Claude Code: plugins, and the skills, agents and slash commands "
        "inside them or of their own. Each skill, agent and command adds its name and description to every session, so unused or overlapping "
        "ones cost tokens and make Claude pick the wrong one. 'from' is organization (their company's), a marketplace name, or custom (their own). "
        "Pick only items that need action, each with one verdict: "
        "remove (unused and not worth keeping, or a duplicate install), redundant (does the same job as another item: name it in 'with'), "
        "simplify (too long or too complex for what it does), improve (the description is vague, too long, or doesn't say when to use it), "
        "update (looks outdated), move (belongs in CLAUDE.md, a hook or a subagent instead). "
        "An organization copy labelled 'not downloaded here' is offered but not installed, so the marketplace copy of that plugin is the one in use: don't remove that one as a duplicate. "
        "Be conservative: an organization item someone else maintains still gets a verdict, but never remove for it, since they can only disable it. "
        "Use the exact id strings, each with a reason under 20 words. Leave out items that are fine.\n\n" + json.dumps(listing)
    )
    schema = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "verdict": {"type": "string", "enum": VERDICTS}, "reason": {"type": "string"}, "with": {"type": "string"}},
        "required": ["id", "verdict", "reason"]}}}, "required": ["items"]}
    cmd = [str(CLAUDE), "-p", "--model", "sonnet", "--effort", "medium", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
           "--settings", json.dumps({"disableAllHooks": True}), "--output-format", "json", "--json-schema", json.dumps(schema), "--max-budget-usd", "1"]  # usually about $0.20
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=900)
    notchdb.usage("skills-review", "weekly review", r.stdout)
    if r.returncode != 0:
        raise RuntimeError(f"claude failed ({r.returncode}): {(r.stderr or r.stdout)[-400:]}")
    out = json.loads(r.stdout)
    data = out.get("structured_output") or json.loads(out.get("result") or "{}")
    ids = {i["id"] for i in items}
    return {x["id"]: {k: x[k] for k in ("verdict", "reason", "with") if x.get(k)} for x in data.get("items", []) if x.get("id") in ids and x.get("verdict") in VERDICTS}, out.get("total_cost_usd", 0)




def review(items, weekly):
    try:
        last = json.loads(REVIEW.read_text())
    except (OSError, ValueError):
        last = {}
    h = digest(items)
    if weekly and NOW - last.get("reviewed_at", 0) < 7 * DAY:
        print(time.strftime("%F %T"), "last review is under 7 days old: skipped", file=sys.stderr)
        return
    if weekly and last.get("hash") == h:
        print(time.strftime("%F %T"), "nothing changed since the last review: skipped", file=sys.stderr)
        return
    if weekly and NOW - last.get("tried_at", 0) < 3 * DAY:
        print(time.strftime("%F %T"), "the last review failed under 3 days ago: skipped", file=sys.stderr)
        return
    STATE.mkdir(parents=True, exist_ok=True)
    try:
        found, cost = ask(items)
    except Exception:  # a failed call may have cost something too: not again every day
        REVIEW.write_text(json.dumps({**last, "tried_at": int(NOW)}, indent=1))
        raise
    REVIEW.write_text(json.dumps({"reviewed_at": int(NOW), "hash": h, "cost": cost, "items": found}, indent=1))
    print(time.strftime("%F %T"), f"reviewed {len(items)} items: {len(found)} flagged, ${cost:.3f}", file=sys.stderr)


def collect():
    items = label(inventory(plugin_list(), projects()), usage())
    try:
        rv = json.loads(REVIEW.read_text())
    except (OSError, ValueError):
        rv = {}
    for i in items:
        if i["id"] in rv.get("items", {}):
            i["review"] = rv["items"][i["id"]]
    return items, rv


def test():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        (base / "skills/a").mkdir(parents=True)
        (base / "skills/a/SKILL.md").write_text("---\nname: a\ndescription: >\n  Does A.\n  Use for A.\n---\nbody\n")
        (base / "agents").mkdir()
        (base / "agents/b.md").write_text("---\nname: b\ndescription: \"Reviews B\"\n---\n")
        kids = components(base, "p@m", "plugin", "p")
        assert [(k["id"], k["desc"]) for k in kids] == [("skill:p:a", "Does A. Use for A."), ("agent:p:b", "Reviews B")], kids
        p1 = {"id": "plugin:v@x", "type": "plugin", "name": "v", "pid": "v@x", "market": "x", "path": "/p", "enabled": True, "projects": 2, "old": 1, "tok": 2000,
              "counts": {"skill": 1, "agent": 0, "command": 0}}
        p2 = {**p1, "id": "plugin:v@synced", "pid": "v@synced", "market": "organization", "path": "", "projects": 0, "old": 0, "tok": 10}
        s1 = {"id": "skill:v:deploy", "type": "skill", "name": "v:deploy", "plugin": "v@x", "desc": "", "lines": 600, "enabled": True}
        s2 = {**s1, "id": "skill:w:deploy", "name": "w:deploy", "plugin": "w@x", "desc": "x" * 1100, "lines": 10}
        label([p1, p2, s1, s2], {"v:deploy": 3})
        tags = lambda i: [t for t, _ in i["tags"]]
        assert tags(p2)[:2] == ["not downloaded here", "also installed from x"], tags(p2)
        assert tags(p1) == ["also offered by organization", "also installed in 2 projects", "1 old version cached", "~2.0k tokens every session", "used 3× in 30 days"], tags(p1)
        assert tags(s1) == ["600 lines", "no description", "same name as w:deploy", "used 3× in 30 days"], tags(s1)
        assert tags(s2) == ["long description", "same name as v:deploy", "not used in 30 days"], tags(s2)
        assert digest([s1, s2]) == digest([s2, s1]) != digest([s1])
        assert USE_RE.search('{"name":"Skill","input":{"skill":"tg-qa:commit"}}').group(1) == "tg-qa:commit"
    print("ok")


if __name__ == "__main__":
    if (job := os.environ.get("XPC_SERVICE_NAME", "")).count(".") and not job.startswith("application."):  # run by launchd: a heartbeat for Jobs' Last run (logs change only when there's news)
        (beats := Path.home() / "Library/Application Support/dev-notch/beats").mkdir(parents=True, exist_ok=True); (beats / job).touch()
    notchdb.capture()  # under launchd its output goes to job_log
    if "--test" in sys.argv:
        test()
        sys.exit()
    items, rv = collect()
    if "--review" in sys.argv:
        review(items, "--weekly" in sys.argv)
        items, rv = collect()
    if "--weekly" not in sys.argv:  # the weekly job only logs
        print(json.dumps({"items": items, "reviewed_at": rv.get("reviewed_at", 0), "review_cost": rv.get("cost", 0)}))
