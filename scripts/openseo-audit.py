#!/usr/bin/env -S python3 -I
"""OpenSEO site audits for Dev Notch's OpenSEO tab. Free: the crawl and reading its results use no OpenSEO credits and no
Claude. It talks to OpenSEO's MCP server (https://app.openseo.so/mcp) over HTTP with a personal API key kept in Keychain.

  --audit [ID]        the project's audits (newest first) and one audit (the newest when ID is left out): its status and,
                      once it completed, its issues grouped by type with how to fix them and the pages they're on, as JSON
  --run [URL]         starts an audit of URL (else config "url") with config "max_pages" and "exclude"; prints {id}
  --card ID           reads {types: [issueType]} on stdin and makes one Trello card for that audit (card-flow.py --new-card):
                      a checklist per issue type with a line per page, so card-flow's fix rounds can work through it.
                      Prints {short, url}; the card is remembered under the audit (dev-notch.db records, kind "openseo")
  --card ID --fix     the same card, then hands it to card-flow with Automate on: a branch and worktree in config "repo"
                      (card-flow.py --start); card-flow's next poll starts its card-task session (the page kicks the job), unattended,
                      which fixes the issues and opens the PR into the repo's base branch. card-flow then answers the PR's review comments
                      and runs fix rounds when the card turns Not Approved, as for any automated card. Costs Claude tokens
  --projects          your OpenSEO projects, for Settings
  --key               reads an API key on stdin, checks it, and keeps it in Keychain
  --logout            forgets the key
  --test              self-check

config.json "openseo": {"project": "<project id>", "url": "https://example.com/", "max_pages": 50, "exclude": ["/blog/"],
"list": "Sprint", "labels": ["SEO"], "repo": "~/Developer/site"}. The key: OpenSEO > Settings > API keys; it lives in Keychain (service dev-notch-openseo,
account key) and reaches `security` on stdin.
"""
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import notchdb  # noqa: E402  the cards made per audit, in dev-notch.db

HOME = Path.home()
STATE = HOME / "Library/Application Support/dev-notch"
REC = "openseo"  # dev-notch.db records: {audit, short, url, at, types, fix, branch}, one per card made
MCP = "https://app.openseo.so/mcp"
SEVERITY = ("critical", "warning", "info")
CARD_URLS = 40  # pages listed per issue type on a card; the rest are counted, and the audit link has them all
ISSUE_PAGES = 5  # get_audit_issues pages of 1000 rows read at most


def cfg():
    try:
        return json.loads((STATE / "config.json").read_text()).get("openseo") or {}
    except (OSError, ValueError):
        return {}


def fail(msg):
    print(json.dumps({"error": msg}))
    sys.exit(1)


def tls_context():
    """CA roots for urllib: the default ones, macOS's bundle, and the roots installed in the System keychain (a TLS-inspecting
    gateway's root lives only there; Homebrew's Python never sees it). As in sentry-issues.py."""
    ctx = ssl.create_default_context()
    if os.path.exists("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    try:
        pem = subprocess.run(["security", "find-certificate", "-a", "-p", "/Library/Keychains/System.keychain"],
                             capture_output=True, text=True, timeout=10).stdout
        if "BEGIN CERTIFICATE" in pem:
            ctx.load_verify_locations(cadata=pem)
    except (OSError, subprocess.SubprocessError, ssl.SSLError):
        pass
    return ctx


TLS = tls_context()


def key():
    return subprocess.run(["security", "find-generic-password", "-s", "dev-notch-openseo", "-a", "key", "-w"], capture_output=True, text=True).stdout.strip()


def keep(value):
    # stdin, not argv: security asks twice ("password data", "retype")
    r = subprocess.run(["security", "add-generic-password", "-U", "-s", "dev-notch-openseo", "-a", "key", "-w"], input=f"{value}\n{value}\n", capture_output=True, text=True)
    if r.returncode != 0:
        fail(f"couldn't save to Keychain: {r.stderr.strip()[-200:]}")


def sse_message(body, want):
    """The JSON-RPC answer with id `want` from a text/event-stream body (Streamable HTTP may answer either way)."""
    for line in body.splitlines():
        if line.startswith("data:"):
            try:
                m = json.loads(line[5:].strip())
            except ValueError:
                continue
            if isinstance(m, dict) and m.get("id") == want:
                return m
    return None


class Mcp:
    """A small MCP client: initialize once, then tools/call. Each run of the script is one session."""

    def __init__(self, tok):
        self.tok, self.sid, self.n = tok, None, 0
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "dev-notch", "version": "1"}})
        self.rpc("notifications/initialized", notify=True)

    def rpc(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})}
        if not notify:
            self.n += 1
            msg["id"] = self.n
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Authorization": f"Bearer {self.tok}",
                   "User-Agent": "dev-notch", "MCP-Protocol-Version": "2025-06-18", **({"Mcp-Session-Id": self.sid} if self.sid else {})}
        req = urllib.request.Request(MCP, data=json.dumps(msg).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60, context=TLS) as r:
                self.sid = r.headers.get("Mcp-Session-Id") or self.sid
                body, kind = r.read().decode(errors="replace"), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                fail("bad-key")
            raise
        if notify:
            return None
        m = sse_message(body, msg["id"]) if "event-stream" in kind else (json.loads(body) if body.strip() else None)
        if not m:
            fail(f"OpenSEO sent no answer to {method}")
        if m.get("error"):
            fail(f"OpenSEO: {m['error'].get('message', m['error'])}"[:240])
        return m.get("result") or {}

    def tool(self, name, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": {k: v for k, v in args.items() if v is not None}})
        text = "".join(c.get("text", "") for c in r.get("content") or [] if c.get("type") == "text")
        if r.get("isError"):
            fail(f"OpenSEO: {text.strip()}"[:240] or f"OpenSEO's {name} failed")
        if isinstance(r.get("structuredContent"), dict):
            return r["structuredContent"]
        try:
            return json.loads(text)
        except ValueError:
            fail(f"OpenSEO's {name} answered in a way Dev Notch can't read: {text.strip()[:160]}")


def client():
    tok = key()
    if not tok:
        fail("no-key")
    return Mcp(tok)


def project():
    p = cfg().get("project")
    if not p:
        fail("no-project")
    return p


def load_cards():
    """audit id -> the cards made from it."""
    out = {}
    for r in notchdb.get_records(REC, 500):
        out.setdefault(r.get("audit"), []).append({k: v for k, v in r.items() if k not in ("_k", "audit")})
    return out


def group(rows):
    """Issue rows (one per page) -> one entry per issue type, most severe first, each with its pages."""
    by = {}
    for r in rows:
        g = by.setdefault(r.get("issueType") or "other", {"type": r.get("issueType") or "other", "title": r.get("title") or r.get("issueType") or "Issue",
                                                       "severity": r.get("severity") or "info", "how": r.get("howToFix") or "", "pages": []})
        g["pages"].append({"url": r.get("url") or "", "details": r.get("details")})
    rank = {s: n for n, s in enumerate(SEVERITY)}
    return sorted(by.values(), key=lambda g: (rank.get(g["severity"], 9), -len(g["pages"]), g["title"]))


def detail_text(d):
    """An issue row's details as a short phrase: {"length": 61, "max": 60, "title": "…"} -> 'length 61, max 60, title "…"'."""
    if not isinstance(d, dict) or not d:
        return ""
    return ", ".join(f'{k} "{v}"' if isinstance(v, str) else f"{k} {v}" for k, v in d.items() if v not in (None, "", [], {}))[:160]


def audit(aid=None):
    m, p = client(), project()
    audits = m.tool("list_site_audits", projectId=p).get("audits") or []
    aid = aid or next((a["id"] for a in audits), None)
    out = {"project": p, "audits": audits, "cards": load_cards(), "audit": None, "groups": []}
    if not aid:
        return out
    s = m.tool("get_audit_status", projectId=p, auditId=aid)
    out["audit"], out["link"] = s.get("status") or {}, (s.get("meta") or {}).get("url")
    if out["audit"].get("status") == "completed":
        rows, page = [], 1
        while page <= ISSUE_PAGES:
            r = m.tool("get_audit_issues", projectId=p, auditId=aid, limit=1000, page=page)
            rows += r.get("issues") or []
            if len(rows) >= (r.get("total") or 0) or not r.get("issues"):
                break
            page += 1
        out["groups"], out["total"] = group(rows), r.get("total", len(rows))
    return out


def run(url=None):
    c = cfg()
    url = url or c.get("url")
    if not url:
        fail("no-url")
    r = client().tool("run_site_audit", projectId=project(), url=url, maxPages=int(c.get("max_pages") or 50), excludePaths=c.get("exclude") or None)
    aid = r.get("auditId") or (r.get("audit") or {}).get("id") or (r.get("status") or {}).get("id") or r.get("id")
    return {"id": aid, "note": r.get("note") or r.get("message") or ""}


def card_spec(a, groups, link, c):
    """The Trello card for an audit's picked issue types: one checklist per type, a line per page."""
    start = a.get("startUrl") or c.get("url") or "the site"
    n = sum(len(g["pages"]) for g in groups)
    desc = [f"OpenSEO site audit of {start}, {a.get('pagesCrawled', '?')} pages crawled {(a.get('completedAt') or '')[:10]}.", f"Audit: {link}" if link else "", ""]
    for g in groups:
        more = len(g["pages"]) - CARD_URLS
        desc += [f"**{g['title']}** ({g['severity']}, {len(g['pages'])} page{'s' * (len(g['pages']) != 1)}{f'; {more} more in the audit' if more > 0 else ''})", g["how"], ""]
    checklists = [{"name": f"{g['title']} ({g['severity']})",
                   "items": [p["url"] + (f" · {detail_text(p['details'])}" if detail_text(p["details"]) else "") for p in g["pages"][:CARD_URLS]]} for g in groups]
    path = start.split("://", 1)[-1]
    return {"name": f"SEO: {n} issue{'s' * (n != 1)} on {path}", "desc": "\n".join(desc).strip(), "list": c.get("list") or "Sprint",
            "labels": c.get("labels") or ["SEO"], "url": link, "url_name": "OpenSEO audit", "checklists": checklists}


def card_flow(*args, stdin=None, timeout=180):
    r = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("card-flow.py")), *args], input=stdin, capture_output=True, text=True, timeout=timeout)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"error": (r.stderr or r.stdout).strip()[-200:] or "card-flow.py gave no answer"}


def fix_repo():
    repo = Path(os.path.expanduser(cfg().get("repo") or ""))
    if not cfg().get("repo") or not (repo / ".git").exists():
        fail("no-repo")
    return repo


def card(aid, types, fix=False):
    if not types:
        fail("pick at least one issue")
    repo = fix_repo() if fix else None  # before the card, so a missing repo doesn't leave a card nobody works on
    o = audit(aid)
    a = o["audit"] or fail("no such audit")
    if a.get("status") != "completed":
        fail("the audit hasn't finished")
    groups = [g for g in o["groups"] if g["type"] in types]
    if not groups:
        fail("those issues aren't in this audit")
    spec = card_spec(a, groups, o.get("link"), cfg())
    made = card_flow("--new-card", stdin=json.dumps(spec))
    if made.get("error"):
        fail(made["error"])
    rec = {"audit": aid, "short": made["short"], "url": made["url"], "at": int(time.time()), "types": [g["type"] for g in groups]}
    if repo:  # the card is made either way; a failed hand-off is reported with it, and Claude > Tasks can start it by hand
        # card-flow's poll starts the task session of an automated card with none (not --task here: a poll running meanwhile would start a second)
        st = card_flow("--start", made["short"], "--repo", str(repo), "--title", spec["name"], "--automate", "--runner", "background", timeout=300)
        rec.update(fix=True, branch=st.get("branch"))
        made.update(branch=st.get("branch"), fix_error=st.get("error"))
    notchdb.put_records(REC, [rec], set())
    return made


def test():
    rows = [{"severity": "info", "issueType": "title-too-long", "title": "Title too long", "url": "https://x/a", "details": {"length": 61, "max": 60, "title": "T"}, "howToFix": "Shorten it."},
            {"severity": "critical", "issueType": "broken-page", "title": "Broken page", "url": "https://x/b", "details": None, "howToFix": "Fix it."},
            {"severity": "info", "issueType": "title-too-long", "title": "Title too long", "url": "https://x/c", "details": None, "howToFix": "Shorten it."}]
    g = group(rows)
    assert [x["type"] for x in g] == ["broken-page", "title-too-long"] and len(g[1]["pages"]) == 2, g
    assert detail_text({"length": 61, "max": 60, "title": "T", "x": None}) == 'length 61, max 60, title "T"' and detail_text(None) == ""
    s = card_spec({"startUrl": "https://x/", "pagesCrawled": 9, "completedAt": "2026-12-11T08:55:08Z"}, g, "https://app/a", {})
    assert s["name"] == "SEO: 3 issues on x/" and s["list"] == "Sprint" and s["labels"] == ["SEO"] and s["url_name"] == "OpenSEO audit", s
    assert s["checklists"][1] == {"name": "Title too long (info)", "items": ['https://x/a · length 61, max 60, title "T"', "https://x/c"]}, s["checklists"]
    assert "**Broken page** (critical, 1 page)" in s["desc"] and "Audit: https://app/a" in s["desc"], s["desc"]
    big = group([{**rows[1], "url": f"https://x/{i}"} for i in range(CARD_URLS + 3)])
    sb = card_spec({}, big, None, {"list": "Backlog", "labels": ["Web"]})
    assert len(sb["checklists"][0]["items"]) == CARD_URLS and "3 more in the audit" in sb["desc"] and sb["list"] == "Backlog" and sb["labels"] == ["Web"], sb
    assert sse_message('event: message\ndata: {"jsonrpc":"2.0","id":2,"result":{"a":1}}\n\n', 2) == {"jsonrpc": "2.0", "id": 2, "result": {"a": 1}}
    assert sse_message("data: {}\n", 2) is None
    test_fix()
    print("ok")


def test_fix():
    """--card --fix: the card, then card-flow --start with Automate on in config "repo"; recorded with fix."""
    import contextlib
    import io
    import tempfile
    g = globals()
    keep_g = {k: g[k] for k in ("audit", "card_flow", "cfg")}
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "site/.git").mkdir(parents=True)
        calls = []
        g["cfg"] = lambda: {"repo": f"{d}/site"}
        g["audit"] = lambda aid: {"audit": {"status": "completed", "startUrl": "https://x/"}, "link": None,
                                  "groups": group([{"severity": "critical", "issueType": "broken-page", "title": "Broken page", "url": "https://x/b"}])}
        g["card_flow"] = lambda *a, **k: calls.append(a) or ({"short": "AbCd1234", "url": "u"} if a[0] == "--new-card" else {"ok": True, "branch": "#AbCd1234-fix-seo"})
        try:
            r = card("a1", ["broken-page"], fix=True)
            assert [c[0] for c in calls] == ["--new-card", "--start"], calls
            assert calls[1] == ("--start", "AbCd1234", "--repo", f"{d}/site", "--title", "SEO: 1 issue on x/", "--automate", "--runner", "background"), calls[1]
            assert r["branch"] == "#AbCd1234-fix-seo" and not r["fix_error"], r
            assert load_cards()["a1"][0]["fix"] is True
            calls.clear()
            card("a1", ["broken-page"])
            assert [c[0] for c in calls] == ["--new-card"], calls
            g["cfg"] = lambda: {}
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    card("a1", ["broken-page"], fix=True)
                raise AssertionError("no repo should fail")
            except SystemExit:
                pass
            assert len(calls) == 1 and len(load_cards()["a1"]) == 2, calls  # no card without a repo
        finally:
            g.update(keep_g)


if __name__ == "__main__":
    a = sys.argv
    try:
        if "--test" in a:
            test()
        elif "--key" in a:
            k = sys.stdin.read().strip()
            if not k:
                fail("empty key")
            projects = Mcp(k).tool("list_projects").get("projects") or []  # checks the key before keeping it
            keep(k)
            print(json.dumps({"ok": True, "projects": projects}, ensure_ascii=False))
        elif "--logout" in a:
            subprocess.run(["security", "delete-generic-password", "-s", "dev-notch-openseo", "-a", "key"], capture_output=True)
            print(json.dumps({"ok": True}))
        elif "--projects" in a:
            print(json.dumps(client().tool("list_projects"), ensure_ascii=False))
        elif "--run" in a:
            i = a.index("--run")
            print(json.dumps(run(a[i + 1] if len(a) > i + 1 and not a[i + 1].startswith("--") else None)))
        elif "--card" in a:
            print(json.dumps(card(a[a.index("--card") + 1], json.loads(sys.stdin.read() or "{}").get("types") or [], "--fix" in a)))
        elif "--audit" in a:
            i = a.index("--audit")
            print(json.dumps(audit(a[i + 1] if len(a) > i + 1 else None), ensure_ascii=False))
        else:
            print(__doc__)
    except urllib.error.HTTPError as e:
        print(json.dumps({"error": f"OpenSEO said {e.code}: {e.read().decode(errors='replace')[:200]}"}))
        sys.exit(1)
    except urllib.error.URLError as e:
        print(json.dumps({"error": f"couldn't reach OpenSEO: {e.reason}"}))
        sys.exit(1)
