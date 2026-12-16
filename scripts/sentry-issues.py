#!/usr/bin/env -S python3 -I
"""Sentry issues for Dev Notch's Sentry tab. Reading is free: the Sentry API with an auth token kept in Keychain.

  --issues            the project's unresolved issues (last 14 days), each with a free score and auto priority,
                      merged with Claude's ranking when there is one, as JSON
  --rank [--daily]    asks Claude (claude -p) to set P1–P4 with a reason. With Sentry for Claude connected it may look into
                      the unclear ones with Sentry's read tools (RANK_TOOLS), capped at RANK_BUDGET dollars; else it ranks
                      from the table alone, a few cents. --daily skips when the last ranking is under 20 hours old (the sentry-rank job)
  --autofix           for each issue whose priority is in config "autofix_p" (e.g. ["P1", "P2"]) and wasn't fixed before (at most
                      AUTOFIX_MAX a run), queues an unattended sentry-fix session through card-flow.py --enqueue. It makes the
                      Trello card and the branch with Automate on; card-flow's card-task session then opens the PR. Run by card-flow's poll
  --fix ID [--runner R]  queues a sentry-fix session for one issue now, by hand: background (unattended, the default),
                      app (a chat that asks before the card) or terminal. Recorded like an auto-fix, so the poll skips it
  --mcp               the state of Sentry's MCP server in Claude Code (what Claude sessions use, unattended ones too):
                      {"state": "connected" | "needs-auth" | "missing" | "error"}; free, no Claude call
  --mcp-add           adds it at user scope (claude mcp add); signing in is then /mcp in a Claude Code session
  --login-start       Sign in with Sentry (OAuth device flow): prints {user_code, url, device_code, interval, expires_in}
  --login-wait        reads that JSON on stdin and waits until you approve in the browser; keeps the tokens in Keychain
  --token             reads a token on stdin instead, checks it against the organization, and keeps it in Keychain
  --logout            forgets the tokens
  --test              self-check

config.json "sentry": {"host": "https://de.sentry.io", "org": "...", "project": "...", "repo": "~/Developer/my-app"}.
Signing in needs "client_id" there too: a public OAuth app made once in Sentry > Settings > Developer Settings (no secret).
Tokens live in Keychain (service dev-notch-sentry, accounts token and refresh) and reach `security` on stdin. An access
token lasts 30 days; on a 401 the refresh token gets a new one.
"""
import calendar
import json
import math
import os
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import notchdb  # noqa: E402  logs, notifications and Claude usage, in dev-notch.db

HOME = Path.home()
STATE = HOME / "Library/Application Support/dev-notch"
RANKS = STATE / "sentry-rank.json"
AUTOFIX = STATE / "sentry-autofix.json"  # issue id -> {at, short, queue, by}: each issue gets one fix session, auto or by hand
# Rank with Claude may look into issues with these Sentry read tools (only this server is loaded), within this budget
RANK_TOOLS = ("get_issue_details", "get_event_stacktrace", "get_issue_tag_values", "get_issue_breadcrumbs", "search_issue_events")
RANK_BUDGET = "0.60"  # dollars a ranking may spend; the table-only ranking costs a few cents
AUTOFIX_MAX = 2  # new sessions a run: each one builds and tests a fix later, so a flood of P1s waits for the next run
CARD_FLOW = HOME / ".local/bin/card-flow.py"  # card-flow's own link (install_skill): no space in it, unlike the app's path
CLAUDE = next((p for p in [shutil.which("claude"), str(HOME / ".local/bin/claude"), "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]
               if p and os.access(p, os.X_OK)), "claude")


def cfg():
    try:
        c = json.loads((STATE / "config.json").read_text()).get("sentry") or {}
    except (OSError, ValueError):
        c = {}
    return c


def fail(msg):
    print(json.dumps({"error": msg}))
    sys.exit(1)


def tls_context():
    """CA roots for urllib: the default ones, macOS's bundle, and the roots installed in the System keychain. A TLS-inspecting
    gateway (Cloudflare WARP here) re-signs slack.com, api.trello.com and GitHub with its own root, which lives only in the
    keychain: Homebrew's OpenSSL-based Python never sees it and fails with "self-signed certificate in certificate chain"."""
    ctx = ssl.create_default_context()
    if os.path.exists("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    try:
        pem = subprocess.run(["security", "find-certificate", "-a", "-p", "/Library/Keychains/System.keychain"],
                             capture_output=True, text=True, timeout=10).stdout
        if "BEGIN CERTIFICATE" in pem:
            ctx.load_verify_locations(cadata=pem)
    except (OSError, subprocess.SubprocessError, ssl.SSLError):
        pass  # no keychain roots: the bundle alone still works off the gateway
    return ctx


TLS = tls_context()
OAUTH = "https://sentry.io/oauth"  # sign-in is on sentry.io for every region; the API is on the region host


def token(account="token"):
    return subprocess.run(["security", "find-generic-password", "-s", "dev-notch-sentry", "-a", account, "-w"], capture_output=True, text=True).stdout.strip()


def keep(account, value):
    # stdin, not argv: security asks twice ("password data", "retype")
    r = subprocess.run(["security", "add-generic-password", "-U", "-s", "dev-notch-sentry", "-a", account, "-w"], input=f"{value}\n{value}\n", capture_output=True, text=True)
    if r.returncode != 0:
        fail(f"couldn't save to Keychain: {r.stderr.strip()[-200:]}")


def post(url, **form):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(), headers={"User-Agent": "dev-notch"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=TLS) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:  # the device flow answers "authorization_pending" and the like as 400s
        try:
            return json.loads(e.read())
        except ValueError:
            return {"error": f"HTTP {e.code}"}


def refresh():
    """A new access token from the refresh token; False when there is none or Sentry refuses (sign in again)."""
    rt, cid = token("refresh"), cfg().get("client_id")
    if not rt or not cid:
        return False
    t = post(f"{OAUTH}/token/", client_id=cid, grant_type="refresh_token", refresh_token=rt)
    if not t.get("access_token"):
        return False
    keep("token", t["access_token"])
    if t.get("refresh_token"):
        keep("refresh", t["refresh_token"])
    return True


def api(path, tok=None, **params):
    c = cfg()
    if not c.get("org") or not c.get("project"):
        fail("no-config")
    tok = tok or token()
    if not tok:
        fail("no-token")
    url = f"{(c.get('host') or 'https://sentry.io').rstrip('/')}/api/0/{path}" + (f"?{urllib.parse.urlencode(params, doseq=True)}" if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}", "User-Agent": "dev-notch"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=TLS) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 401 and tok == token() and refresh():  # expired: one retry with the refreshed token
            return api(path, token(), **params)
        if e.code == 401:
            fail("signed-out")
        raise




def login_start():
    cid = cfg().get("client_id")
    if not cid:
        fail("no-client-id")
    d = post(f"{OAUTH}/device/code/", client_id=cid, scope="org:read project:read event:read")
    if not d.get("device_code"):
        fail(f"Sentry refused the sign-in: {d.get('error_description') or d.get('error') or d}")
    url = d.get("verification_uri_complete") or d.get("verification_uri")
    if not str(url).startswith("https://"):
        fail("unexpected sign-in address")
    return {"user_code": d.get("user_code"), "url": url, "device_code": d["device_code"], "interval": int(d.get("interval") or 5), "expires_in": int(d.get("expires_in") or 600)}


def login_wait(d):
    cid, interval, end = cfg().get("client_id"), d.get("interval", 5), time.time() + d.get("expires_in", 600)
    while time.time() < end:
        time.sleep(interval)
        t = post(f"{OAUTH}/token/", client_id=cid, device_code=d["device_code"], grant_type="urn:ietf:params:oauth:grant-type:device_code")
        if t.get("access_token"):
            keep("token", t["access_token"])
            if t.get("refresh_token"):
                keep("refresh", t["refresh_token"])
            return {"ok": True, "user": (t.get("user") or {}).get("name") or (t.get("user") or {}).get("email")}
        err = t.get("error")
        if err == "slow_down":
            interval += 5
        elif err != "authorization_pending":
            fail({"access_denied": "the sign-in was declined", "expired_token": "the sign-in code expired: try again"}.get(err, f"Sentry said {err}"))
    fail("the sign-in code expired: try again")


def ts(s):  # Sentry times are UTC
    return calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")) if s else 0


def score(users, events, last_seen, first_seen, unhandled, now):
    """Who it hits, how often, and whether it is still happening: users count most, an issue gone quiet for a week fades."""
    hours = max(0, (now - last_seen) / 3600)
    recency = 1 if hours < 24 else 0.6 if hours < 72 else 0.3 if hours < 168 else 0.1
    new = 1.2 if now - first_seen < 3 * 86400 else 1  # started in the last 3 days: likely a recent deploy
    s = (3 * math.log2(1 + users) + math.log2(1 + events)) * recency * new * (1.2 if unhandled else 1)
    return round(s, 1)


def auto_ps(c):
    """The priorities Auto-fix takes: "autofix_p", else the older autofix (P1) / autofix_p2 (P2) switches."""
    return set(c["autofix_p"]) if isinstance(c.get("autofix_p"), list) else {p for p, k in (("P1", "autofix"), ("P2", "autofix_p2")) if c.get(k)}


def fixes():
    try:
        return json.loads(AUTOFIX.read_text())
    except (OSError, ValueError):
        return {}


def auto_priority(s):
    return "P1" if s >= 25 else "P2" if s >= 14 else "P3" if s >= 6 else "P4"


def issues():
    c, now = cfg(), time.time()
    # shortcut: the newest 100 unresolved issues only; follow the Link header if the list ever needs more
    raw = api(f"projects/{c['org']}/{c['project']}/issues/", query="is:unresolved", statsPeriod="14d", sort="date", limit=100)
    try:
        ranks = json.loads(RANKS.read_text())
    except (OSError, ValueError):
        ranks = {}
    out, fx = [], fixes()
    for i in raw:
        users, events, last, first = int(i.get("userCount") or 0), int(i.get("count") or 0), ts(i.get("lastSeen")), ts(i.get("firstSeen"))
        sc = score(users, events, last, first, i.get("isUnhandled"), now)
        r = (ranks.get("issues") or {}).get(i["id"]) or {}
        out.append({"id": i["id"], "short": i.get("shortId"), "title": i.get("title"), "culprit": i.get("culprit") or "", "url": i.get("permalink"),
                    "level": i.get("level"), "unhandled": bool(i.get("isUnhandled")), "users": users, "events": events,
                    "last": int(last), "first": int(first), "score": sc, "auto": auto_priority(sc), "p": r.get("p"), "why": r.get("why"),
                    "fix": fx.get(i["id"]), "assignee": (i.get("assignedTo") or {}).get("name")})
    out.sort(key=lambda x: -x["score"])
    return {"issues": out, "ranked_at": ranks.get("at"), "org": c.get("org"), "project": c.get("project")}


def rank(daily=False, use_tools=True):
    try:
        prev = json.loads(RANKS.read_text())
    except (OSError, ValueError):
        prev = {}
    if daily and time.time() - prev.get("at", 0) < 20 * 3600:
        return {"skipped": "ranked under 20 hours ago"}
    data = issues()["issues"][:60]
    if not data:
        return {"ranked": 0}
    now = time.time()
    rows = [{"id": i["id"], "short": i["short"], "title": i["title"][:200], "where": i["culprit"][:120], "level": i["level"], "unhandled": i["unhandled"], "users": i["users"],
             "events": i["events"], "last_seen_hours_ago": round((now - i["last"]) / 3600, 1), "first_seen_days_ago": round((now - i["first"]) / 86400, 1)} for i in data]
    schema = {"type": "object", "properties": {"issues": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "p": {"type": "string", "enum": ["P1", "P2", "P3", "P4"]}, "why": {"type": "string"}}, "required": ["id", "p", "why"]}}}, "required": ["issues"]}
    prompt = ("These are a web app's unresolved Sentry errors. Give each a priority:\n"
              "P1 fix now: many users, still happening (seen in the last day), breaks a page or a key flow (forms, payments, applications).\n"
              "P2 this sprint: real user impact but fewer users, or not seen for a few days.\n"
              "P3 later: few users, rare, or cosmetic.\nP4 ignore: bots, browser extensions, third-party scripts, network noise, or gone quiet for a week.\n"
              "Weigh users affected most, then how recently and how often it happens, then how long it has been going on. "
              "Give each id once, with a reason under 15 words.\n")
    tools = use_tools and mcp()["state"] == "connected"
    if tools:
        c = cfg()
        prompt += (f"You have Sentry's read tools for organization {c.get('org')}, project {c.get('project')}. Use them only where the table "
                   "can't decide between two priorities: what the error is, whether it breaks a key flow, or whether it's bot, extension or "
                   "third-party noise. Look at no more than 8 issues, the ones with the most users first. Never change anything in Sentry.\n")
    prompt += json.dumps(rows, ensure_ascii=False)
    cmd = [CLAUDE, "-p", "--model", "sonnet", "--effort", "medium", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
           "--settings", json.dumps({"disableAllHooks": True}), "--output-format", "json", "--json-schema", json.dumps(schema)]
    if tools:
        cmd += ["--mcp-config", json.dumps({"mcpServers": {"sentry": {"type": "http", "url": MCP_URL}}}), "--max-budget-usd", RANK_BUDGET,
                "--allowedTools", *(f"mcp__sentry__{t}" for t in RANK_TOOLS)]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=600)
    notchdb.usage("sentry-rank", "rank with tools" if tools else "rank", r.stdout)
    try:
        out = json.loads(r.stdout)
        got = out.get("structured_output") or json.loads(out.get("result") or "{}")
    except ValueError:
        out, got = {}, {}
    if not got.get("issues"):
        if tools:  # over budget or the tools failed: rank from the table alone, a few cents more
            return rank(daily, use_tools=False)
        fail(f"claude failed: {(r.stderr or r.stdout).strip()[-200:]}")
    known = {i["id"] for i in data}
    res = {"at": int(time.time()), "issues": {x["id"]: {"p": x["p"], "why": x["why"]} for x in got.get("issues", []) if x.get("id") in known}}
    STATE.mkdir(parents=True, exist_ok=True)
    RANKS.write_text(json.dumps(res, ensure_ascii=False))
    return {"ranked": len(res["issues"]), "tools": tools, "cost": out.get("total_cost_usd")}


def event_brief(e):
    """The latest event as a few lines for a session with no Sentry tools: the error, the app's own frames, where it happened."""
    lines = []
    for ent in e.get("entries") or []:
        if ent.get("type") != "exception":
            continue
        for x in (ent.get("data") or {}).get("values") or []:
            lines.append(f"{x.get('type') or 'Error'}: {(x.get('value') or '')[:300]}")
            frames = ((x.get("stacktrace") or {}).get("frames") or [])
            frames = [f for f in frames if f.get("inApp")] or frames
            for f in frames[-8:][::-1]:  # innermost first
                lines.append(f"  at {f.get('function') or '?'} ({f.get('filename') or f.get('absPath') or '?'}:{f.get('lineNo') or '?'})")
    tags = {t.get("key"): t.get("value") for t in e.get("tags") or []}
    lines += [f"{k}: {tags[k]}" for k in ("url", "transaction", "browser", "os", "device", "release") if tags.get(k)]
    return "\n".join(lines)[:4000] or "(no stack trace in the latest event)"


def autofix_prompt(c, i, event, unattended=True):
    extra = [c.get("list") and f' Trello list: {c["list"]}.', c.get("labels") and f' Labels: {", ".join(c["labels"])}.',
             c.get("untestable") and f' Untestable label: {c["untestable"]}.', c.get("lang") and f' Checklist language: {c["lang"]}.']
    return (f'Use the sentry-fix skill for Sentry issue {i["short"]} ({i["url"]}): "{i["title"]}".{" Unattended run." if unattended else ""} '
            f'Repo: {os.path.expanduser(c["repo"])}. card-flow: {CARD_FLOW if CARD_FLOW.exists() else Path(__file__).resolve().parent / "card-flow.py"}.{"".join(x for x in extra if x)}\n\n'
            f'{i["users"]} users, {i["events"]} events, first seen {time.strftime("%Y-%m-%d", time.gmtime(i["first"]))}, '
            f'last seen {time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(i["last"]))}.\nLatest event:\n{event}')


def queue_fix(c, i, runner="background", by="auto"):
    """Queue one sentry-fix session for issue i through card-flow.py --enqueue, and record it so it isn't fixed twice."""
    repo = Path(os.path.expanduser(c.get("repo") or ""))
    if not (repo / ".git").exists():
        fail("pick the repo in Settings > Sentry")
    event = event_brief(api(f"organizations/{c['org']}/issues/{i['id']}/events/latest/"))
    p = i["p"] or i["auto"]
    job = {"kind": "sentry", "label": f"Sentry {i['short']} ({'auto ' + p if by == 'auto' else p}): {i['title']}"[:120], "wt": str(repo), "runner": runner,
           "ask": autofix_prompt(c, i, event, runner == "background")}
    r = subprocess.run([str(Path(__file__).resolve().parent / "card-flow.py"), "--enqueue"], input=json.dumps(job), capture_output=True, text=True, timeout=120)
    try:
        o = json.loads(r.stdout)
    except ValueError:
        o = {}
    if not o.get("id"):  # not recorded: the next run tries again
        fail(f"couldn't queue {i['short']}: {o.get('error') or (r.stderr or r.stdout).strip()[-200:]}")
    keep_fix(i, {"queue": o["id"], "by": by, "runner": runner})
    return o


def keep_fix(i, rec):
    done = fixes()
    done[i["id"]] = {"at": int(time.time()), "short": i["short"], **rec}
    STATE.mkdir(parents=True, exist_ok=True)
    AUTOFIX.write_text(json.dumps(done))


def card_for(i):
    """Another developer's Mac may have made the card already (several developers, Dec 2026): an open Trello card naming the issue's
    short id, which the sentry-fix skill puts on the card. None when there's none; raises when Trello can't be asked."""
    r = subprocess.run([str(Path(__file__).resolve().parent / "card-flow.py"), "--find-card", i["short"]], capture_output=True, text=True, timeout=60)
    cards = json.loads(r.stdout or "{}").get("cards")
    if cards is None:
        raise RuntimeError((r.stderr or r.stdout).strip()[-200:] or "no answer")
    return cards[0] if cards else None


def autofix_takes(i, wanted, done, mine):
    """Auto-fix takes an issue at a wanted priority, not fixed before, and unassigned or assigned to me: someone else owns the rest."""
    return (i["p"] or i["auto"]) in wanted and i["id"] not in done and (not i.get("assignee") or i["id"] in mine)


def autofix():
    c = cfg()
    wanted = auto_ps(c)
    if not wanted:
        return {"skipped": "autofix is off", "queued": []}
    done = fixes()
    # shortcut: my newest 100 assigned issues only; past that one of mine is skipped, never someone else's taken
    mine = {i["id"] for i in api(f"projects/{c['org']}/{c['project']}/issues/", query="is:unresolved assigned:me", statsPeriod="14d", limit=100)}
    todo = sorted((i for i in issues()["issues"] if autofix_takes(i, wanted, done, mine)), key=lambda i: i["p"] or i["auto"])  # P1 first
    queued, elsewhere = [], []
    for i in todo:
        if len(queued) >= AUTOFIX_MAX:
            break
        try:
            card = card_for(i)
        except Exception as e:  # Trello unreachable: try again next run rather than risk a second card
            return {"queued": queued, "error": f"couldn't check Trello for {i['short']}: {e}"}
        if card:
            keep_fix(i, {"by": "card", "card": card})
            elsewhere.append(i["short"])
            continue
        queue_fix(c, i)
        queued.append(i["short"])
    return {"queued": queued, **({"has_card": elsewhere} if elsewhere else {})}


def fix_one(iid, runner):
    if runner not in ("background", "app", "terminal", "devnotch"):
        fail(f"unknown runner {runner}")
    i = next((x for x in issues()["issues"] if x["id"] == iid), None)
    if not i:
        fail("that issue isn't among the unresolved ones")
    o = queue_fix(cfg(), i, runner, "hand")
    return {"ok": True, "short": i["short"], **o}


MCP_URL = "https://mcp.sentry.dev/mcp"


def mcp_state(out, code):
    if "Connected" in out:
        return "connected"
    if "auth" in out.lower():
        return "needs-auth"
    return "missing" if code or "No MCP server" in out else "error"


def mcp():
    if not shutil.which(CLAUDE):
        return {"state": "error"}  # the page says: is Claude Code installed?
    r = subprocess.run([CLAUDE, "mcp", "get", "sentry"], capture_output=True, text=True, timeout=60, cwd=HOME)
    return {"state": mcp_state(r.stdout + r.stderr, r.returncode)}


def mcp_add():
    if mcp()["state"] != "missing":
        return {"ok": True}
    r = subprocess.run([CLAUDE, "mcp", "add", "--transport", "http", "--scope", "user", "sentry", MCP_URL], capture_output=True, text=True, timeout=60, cwd=HOME)
    return {"ok": r.returncode == 0, **({} if r.returncode == 0 else {"error": (r.stderr or r.stdout).strip()[-200:]})}


def keep_token(tok):  # a pasted auth token: checked first, no refresh token
    c = cfg()
    try:  # check it before keeping it
        api(f"organizations/{c.get('org')}/", tok)
    except urllib.error.HTTPError as e:
        fail(f"Sentry said {e.code}: check the token and its scopes (org:read, project:read, event:read)")
    keep("token", tok)
    subprocess.run(["security", "delete-generic-password", "-s", "dev-notch-sentry", "-a", "refresh"], capture_output=True)
    return {"ok": True}


def test():
    now = 1_800_000_000
    hot = score(400, 3000, now - 600, now - 86400 * 10, True, now)
    quiet = score(400, 3000, now - 86400 * 9, now - 86400 * 30, True, now)
    few = score(1, 1, now - 600, now - 86400 * 10, False, now)
    assert hot > few > 0 and hot > quiet, (hot, few, quiet)
    assert auto_priority(hot) == "P1" and auto_priority(few) == "P4" and auto_priority(quiet) in ("P3", "P4"), (hot, few, quiet)
    assert ts("1970-01-02T00:00:00.123Z") == 86400
    ev = {"entries": [{"type": "exception", "data": {"values": [{"type": "TypeError", "value": "x is undefined", "stacktrace": {"frames": [
        {"function": "vendor", "filename": "node_modules/a.js", "lineNo": 1, "inApp": False},
        {"function": "Card", "filename": "app/Card.tsx", "lineNo": 42, "inApp": True}]}}]}}],
        "tags": [{"key": "browser", "value": "Safari 17"}, {"key": "url", "value": "https://x/kredi"}]}
    b = event_brief(ev)
    assert b.startswith("TypeError: x is undefined\n  at Card (app/Card.tsx:42)") and "vendor" not in b and "browser: Safari 17" in b, b
    assert event_brief({}) == "(no stack trace in the latest event)"
    pr = autofix_prompt({"repo": "/r"}, {"short": "WEB-1", "url": "https://s/1", "title": "T", "users": 3, "events": 9, "first": 0, "last": 0}, b)
    assert "Unattended run." in pr and "Labels:" not in pr and pr.endswith(b), pr
    assert "Unattended" not in autofix_prompt({"repo": "/r"}, {"short": "W", "url": "u", "title": "T", "users": 1, "events": 1, "first": 0, "last": 0}, b, False)
    assert auto_ps({"autofix": True, "autofix_p2": True}) == {"P1", "P2"} and auto_ps({"autofix": True, "autofix_p": ["P3"]}) == {"P3"} and auto_ps({}) == set()
    assert "Labels: Sentry, Backend." in autofix_prompt({"repo": "/r", "labels": ["Sentry", "Backend"]}, {**{"short": "W", "url": "u", "title": "T", "users": 1, "events": 1, "first": 0, "last": 0}}, b)
    assert mcp_state("  Status: ✔ Connected", 0) == "connected" and mcp_state("  Status: ! Needs authentication", 0) == "needs-auth"
    free, mine, theirs = ({"id": n, "p": "P1", "auto": "P1", "assignee": a} for n, a in (("1", None), ("2", "Me"), ("3", "Dana")))
    assert autofix_takes(free, {"P1"}, {}, {"2"}) and autofix_takes(mine, {"P1"}, {}, {"2"}) and not autofix_takes(theirs, {"P1"}, {}, {"2"})
    assert not autofix_takes(free, {"P1"}, {"1": {}}, set()) and not autofix_takes(free, {"P2"}, {}, set())
    assert mcp_state('No MCP server found with name: "sentry"', 1) == "missing"
    # auto-fix leaves an issue that already has a card (another Mac's), and stops when Trello can't be asked
    import tempfile
    g, kept, queued = globals(), {}, []
    old = {k: g[k] for k in ("cfg", "api", "issues", "fixes", "keep_fix", "queue_fix", "card_for")}
    iss = [{"id": str(n), "short": f"S-{n}", "p": "P1", "auto": "P1"} for n in range(3)]
    g.update(cfg=lambda: {"org": "o", "project": "p", "autofix_p": ["P1"]}, api=lambda *a, **k: [], issues=lambda: {"issues": iss}, fixes=lambda: {},
             keep_fix=lambda i, rec: kept.update({i["short"]: rec}), queue_fix=lambda c, i: queued.append(i["short"]),
             card_for=lambda i: "abcdEFGH" if i["short"] == "S-0" else None)
    try:
        assert auto_ps(g["cfg"]()) == {"P1"}
        assert autofix() == {"queued": ["S-1", "S-2"], "has_card": ["S-0"]} and kept == {"S-0": {"by": "card", "card": "abcdEFGH"}}, (kept, queued)
        g["card_for"] = lambda i: (_ for _ in ()).throw(RuntimeError("down"))
        assert autofix()["error"].startswith("couldn't check Trello")
    finally:
        g.update(old)
    print("ok")


if __name__ == "__main__":
    if (job := os.environ.get("XPC_SERVICE_NAME", "")).count(".") and not job.startswith("application."):  # run by launchd: a heartbeat for Jobs' Last run (logs change only when there's news)
        (beats := Path.home() / "Library/Application Support/dev-notch/beats").mkdir(parents=True, exist_ok=True); (beats / job).touch()
    notchdb.capture()  # under launchd its output goes to job_log
    try:
        if "--test" in sys.argv:
            test()
        elif "--token" in sys.argv:
            t = sys.stdin.read().strip()
            print(json.dumps(keep_token(t) if t else {"error": "empty token"}))
        elif "--login-start" in sys.argv:
            print(json.dumps(login_start()))
        elif "--login-wait" in sys.argv:
            print(json.dumps(login_wait(json.loads(sys.stdin.read()))))
        elif "--mcp-add" in sys.argv:
            print(json.dumps(mcp_add()))
        elif "--mcp" in sys.argv:
            print(json.dumps(mcp()))
        elif "--logout" in sys.argv:
            for acct in ("token", "refresh"):
                subprocess.run(["security", "delete-generic-password", "-s", "dev-notch-sentry", "-a", acct], capture_output=True)
            print(json.dumps({"ok": True}))
        elif "--fix" in sys.argv:
            a = sys.argv
            print(json.dumps(fix_one(a[a.index("--fix") + 1], a[a.index("--runner") + 1] if "--runner" in a else "background")))
        elif "--autofix" in sys.argv:
            print(json.dumps(autofix()))
        elif "--rank" in sys.argv:
            if "--daily" in sys.argv:
                notchdb.wait_online("sentry.io")
            print(json.dumps(rank("--daily" in sys.argv)))
        elif "--issues" in sys.argv:
            print(json.dumps(issues(), ensure_ascii=False))
        else:
            print(__doc__)
    except urllib.error.HTTPError as e:
        print(json.dumps({"error": f"Sentry said {e.code}: {e.read().decode(errors='replace')[:200]}"}))
        sys.exit(1)
    except urllib.error.URLError as e:
        print(json.dumps({"error": f"couldn't reach Sentry: {e.reason}"}))
        sys.exit(1)
