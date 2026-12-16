#!/usr/bin/env -S python3 -I
"""Google Calendar for Dev Notch's Calendar tab, over Google's API (Enes's ask, Dec 2026): for Macs where the organization blocks adding
a Google account to macOS (System Settings > Internet Accounts). Read-only and free; without a sign-in the tab reads macOS Calendar.

  google-calendar.py --events [DAYS]   {events} from the start of today (7 days), in the shape the app's macOS Calendar read gives;
                                       also writes dev-notch/calendar.json for calendar-brief.py
  google-calendar.py --login           sign in: Google's page in the browser, the code back on 127.0.0.1 (a desktop client, PKCE)
  google-calendar.py --secret          the OAuth client's secret on stdin, kept in Keychain
  google-calendar.py --logout          revokes the sign-in at Google and removes it from Keychain
  google-calendar.py --test

config.json "calendar": {"client_id": "….apps.googleusercontent.com", "email": "…"}; the page writes both, and email means signed in.
Keychain service dev-notch-google, accounts client_secret and refresh. Only the refresh token is kept: each run gets its own access token.
"""
import base64
import hashlib
import html
import json
import os
import re
import secrets
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

STATE = Path.home() / "Library/Application Support/dev-notch"
SERVICE = "dev-notch-google"
SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"
ANSWER = {"needsAction": 1, "accepted": 2, "declined": 3, "tentative": 4}  # as EKParticipantStatus, which the page and the brief read


def tls_context():
    """CA roots for urllib: the default ones, macOS's bundle, and the System keychain's, where a TLS-inspecting gateway
    (Cloudflare WARP) keeps its root; Homebrew's Python never looks there."""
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


def client_id():
    try:
        return (json.loads((STATE / "config.json").read_text()).get("calendar") or {}).get("client_id") or ""
    except (OSError, ValueError):
        return ""


def secret(account):
    return subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", account, "-w"], capture_output=True, text=True).stdout.strip()


def keep(account, value):
    # stdin, not argv: security asks twice ("password data", "retype")
    r = subprocess.run(["security", "add-generic-password", "-U", "-s", SERVICE, "-a", account, "-w"], input=f"{value}\n{value}\n", capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"couldn't save to Keychain: {r.stderr.strip()[-200:]}")
    if secret(account) != value:  # security's prompt may cut a long value short
        raise RuntimeError("Keychain didn't keep the whole value")


def call(url, form=None, tok=""):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode() if form else None,
                                 headers={"User-Agent": "dev-notch", **({"Authorization": f"Bearer {tok}"} if tok else {})})
    try:
        with urllib.request.urlopen(req, timeout=20, context=TLS) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read())
        except ValueError:
            d = {}
        err = d.get("error")
        if e.code == 401 or err == "invalid_grant":
            raise RuntimeError("signed-out")
        raise RuntimeError(err.get("message", "") if isinstance(err, dict) else d.get("error_description") or err or f"Google answered HTTP {e.code}")
    except OSError as e:
        raise RuntimeError(f"couldn't reach Google: {getattr(e, 'reason', e)}")


def access():
    cid, sec, ref = client_id(), secret("client_secret"), secret("refresh")
    if not (cid and sec and ref):
        raise RuntimeError("signed-out")
    return call(TOKEN_URL, {"client_id": cid, "client_secret": sec, "refresh_token": ref, "grant_type": "refresh_token"})["access_token"]


# ---- events ----

def shown(c):
    """Your own calendar, and the group, holiday and imported ones ticked in Google Calendar. A colleague's calendar you overlay has their
    email as its id: their meetings aren't yours, so it stays out."""
    return bool(c.get("primary") or (c.get("selected") and re.search(r"@(group|group\.v|import)\.calendar\.google\.com$", c.get("id", ""))))


def stamp(t):
    """Epoch seconds of an event's start or end; all-day dates are local midnights."""
    return datetime.fromisoformat((t.get("dateTime") or t["date"]).replace("Z", "+00:00")).timestamp()


def plain(s):
    """A description's HTML as text, keeping link addresses (the Join button may come from one)."""
    s = re.sub(r'<a\s[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', lambda m: m[2] if m[1] in m[2] else f"{m[2]} {m[1]}", s or "", flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<(br|/p|/li)\b[^>]*>", "\n", s))).strip()


def event(e, cal, me):
    start, org = stamp(e["start"]), e.get("organizer") or {}
    video = next((p.get("uri", "") for p in (e.get("conferenceData") or {}).get("entryPoints") or [] if p.get("entryPointType") == "video"), "")
    return {"id": f"{e['id']}@{int(start)}", "title": e.get("summary", ""), "start": start, "end": stamp(e["end"]), "allDay": "date" in e["start"],
            "cal": cal.get("summaryOverride") or cal.get("summary", ""), "color": cal.get("backgroundColor", ""), "loc": e.get("location", ""),
            "notes": plain(e.get("description"))[:800], "url": e.get("hangoutLink") or video,
            "people": [{"name": p.get("displayName") or p.get("email", ""), "status": ANSWER.get(p.get("responseStatus"), 0), "me": p.get("email") == me}
                       for p in e.get("attendees") or [] if not p.get("resource")],
            "org": org.get("displayName") or org.get("email", ""), "mine": org.get("email") == me,
            "free": e.get("transparency") == "transparent", "canceled": e.get("status") == "cancelled"}


def merge(lists, me):
    """[(calendar, its events)] as one list, once per event: the same meeting can be on two calendars, and your own copy (first) has your answer."""
    out, seen = [], set()
    for cal, items in sorted(lists, key=lambda x: not x[0].get("primary")):
        for e in items:
            k = (e.get("iCalUID") or e["id"], json.dumps(e["start"], sort_keys=True))
            if e.get("eventType") != "workingLocation" and k not in seen:
                seen.add(k)
                out.append(event(e, cal, me))
    return out


def events(days):
    tok = access()
    cals = [c for c in call(f"{API}/users/me/calendarList?maxResults=250", tok=tok).get("items", []) if shown(c)]
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    # shortcut: one page of 2500 events a calendar, add pageToken if the tab ever shows more than a few weeks
    q = urllib.parse.urlencode({"singleEvents": "true", "maxResults": 2500, "timeMin": start.astimezone().isoformat(),
                                "timeMax": (start + timedelta(days=days)).astimezone().isoformat()})
    with ThreadPoolExecutor(6) as ex:
        lists = list(ex.map(lambda c: (c, call(f"{API}/calendars/{urllib.parse.quote(c['id'], safe='')}/events?{q}", tok=tok).get("items", [])), cals))
    out = merge(lists, next((c["id"] for c in cals if c.get("primary")), ""))
    tmp = STATE / "calendar.json.tmp"
    tmp.write_text(json.dumps(out, ensure_ascii=False))
    tmp.replace(STATE / "calendar.json")
    return {"events": out}


# ---- sign-in ----

def login():
    import http.server
    cid, sec = client_id(), secret("client_secret")
    if not cid or not sec:
        raise RuntimeError("add the Client ID and secret first")
    state, verifier, got = secrets.token_urlsafe(16), secrets.token_urlsafe(48), {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
            ok = secrets.compare_digest(q.get("state", "").encode(), state.encode()) and ("code" in q or "error" in q)
            if ok:
                got.update(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Google has answered. You can close this tab and go back to Dev Notch." if ok else b"That wasn't Dev Notch's sign-in. Try Sign in again.")

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)  # Google lets a desktop client come back on any port of 127.0.0.1
    srv.timeout = 5
    back = f"http://127.0.0.1:{srv.server_port}"
    subprocess.run(["open", "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": back, "response_type": "code", "scope": SCOPE, "state": state, "access_type": "offline", "prompt": "consent",
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(), "code_challenge_method": "S256"})])
    end = time.time() + 300
    while not got and time.time() < end:
        srv.handle_request()
    srv.server_close()
    if not got:
        raise RuntimeError("no answer from Google in 5 minutes. If its page said access is blocked, your Workspace admin has to allow this app")
    if "error" in got:
        raise RuntimeError(f"Google said {got['error']}")
    t = call(TOKEN_URL, {"client_id": cid, "client_secret": sec, "code": got["code"], "code_verifier": verifier, "redirect_uri": back, "grant_type": "authorization_code"})
    if SCOPE not in t.get("scope", "").split() or not t.get("refresh_token"):
        raise RuntimeError("Google didn't give access to your calendar: allow it on the sign-in page")
    me = call(f"{API}/calendars/primary", tok=t["access_token"])["id"]  # also proves the Calendar API is on in the client's project
    keep("refresh", t["refresh_token"])
    return {"ok": True, "email": me}


def logout():
    ref = secret("refresh")
    if ref:
        try:
            call("https://oauth2.googleapis.com/revoke", {"token": ref})
        except RuntimeError:
            pass  # already revoked, or offline: it still leaves this Mac
    subprocess.run(["security", "delete-generic-password", "-s", SERVICE, "-a", "refresh"], capture_output=True)
    return {"ok": True}


def test():
    me = "me@x.co"
    mine = {"id": me, "primary": True, "summary": me, "summaryOverride": "Work", "backgroundColor": "#9fe1e7"}
    team = {"id": "abc@group.calendar.google.com", "selected": True, "summary": "Team", "backgroundColor": "#f83a22"}
    assert [shown(c) for c in (mine, team, {**team, "selected": False}, {"id": "sam@x.co", "selected": True},
                               {"id": "en.tr#holiday@group.v.calendar.google.com", "selected": True})] == [True, True, False, False, True]
    at = {"start": {"dateTime": "2026-12-15T10:00:00+03:00"}, "end": {"dateTime": "2026-12-15T07:30:00Z"}}
    meet = {"id": "m1", "iCalUID": "m1@google.com", "summary": "Standup", **at, "hangoutLink": "https://meet.google.com/abc-defg-hij", "organizer": {"email": "sam@x.co"},
            "attendees": [{"email": me, "responseStatus": "needsAction"}, {"email": "sam@x.co", "displayName": "Sam", "responseStatus": "accepted"}, {"email": "room@x.co", "resource": True}]}
    day = {"id": "d1", "summary": "Holiday", "start": {"date": "2026-12-15"}, "end": {"date": "2026-12-16"}, "transparency": "transparent"}
    out = merge([(team, [meet, day]), (mine, [meet, {"id": "w", "eventType": "workingLocation", **day}])], me)
    assert [(e["title"], e["cal"]) for e in out] == [("Standup", "Work"), ("Holiday", "Team")], out
    m, d = out
    assert m["end"] - m["start"] == 1800 and m["id"] == f"m1@{int(m['start'])}" and not m["mine"] and m["org"] == "sam@x.co" and "meet.google" in m["url"]
    assert m["people"] == [{"name": me, "status": 1, "me": True}, {"name": "Sam", "status": 2, "me": False}], m["people"]
    assert d["allDay"] and d["free"] and d["end"] - d["start"] == 86400 and datetime.fromtimestamp(d["start"]).hour == 0
    assert plain('Hi&amp;<br><a href="https://x.zoom.us/j/1">Join</a> <b>now</b>') == "Hi&\nJoin https://x.zoom.us/j/1 now"
    print("ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        if "--test" in a:
            test()
        elif "--events" in a:
            print(json.dumps(events(int(a[1]) if len(a) > 1 else 7)))
        elif "--login" in a:
            print(json.dumps(login()))
        elif "--secret" in a:
            keep("client_secret", sys.stdin.read().strip())
            print(json.dumps({"ok": True}))
        elif "--logout" in a:
            print(json.dumps(logout()))
        else:
            print(__doc__)
    except (RuntimeError, OSError, ValueError, KeyError) as e:
        print(json.dumps({"error": str(e)[:300]}))
        sys.exit(1)
