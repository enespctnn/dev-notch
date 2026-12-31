#!/usr/bin/env -S python3 -I
"""Dev Notch's logs in one SQLite file, dev-notch/dev-notch.db (Dec 2026, Enes's ask): Claude usage, notifications, job logs and the
Slack assistant's and to-do automations' activity. The scripts import it (`import notchdb`); the panel runs it.

  notchdb.py --add SRC WHAT [REF [PATH]]  one Claude call: `claude -p --output-format json`'s output on stdin, or the JSON last line of PATH
  notchdb.py --summary [DAYS]             usage totals per source and day: today and the DAYS-1 days before (local time)
  notchdb.py --list [N] [SRC]             the newest N Claude calls
  notchdb.py --notes [N]                  the newest N notifications, newest first
  notchdb.py --notify                     {src, text, go?} on stdin: one notification, logged only (the panel's "job finished" lines)
  notchdb.py --notes-drop                 deletes the ids (JSON list) on stdin: dismissed in the panel
  notchdb.py --notes-trim MONDAY          seen ids (JSON list) on stdin: drops those older than MONDAY (unix s); keeps 500 past 1000
  notchdb.py --jobs                       {job: {at, text}}: each job's last log line
  notchdb.py --log JOB [N]                a job's newest N log lines, oldest first, as text
  notchdb.py --cards                      card-flow's cards, {short: card} (the panel's bell)
  notchdb.py --records KIND [N]           the newest N activity rows of KIND (assistant, todo-rules), oldest first
  notchdb.py --terms                      the Terminal tab's history, newest first (7 days)
  notchdb.py --term-open                  {key, at, title, cmd, cwd, from} on stdin: a terminal opened
  notchdb.py --term-close KEY CODE MS     its output on stdin: it ended (CODE -1: Dev Notch quit) at MS; masked output goes to term/out/
  notchdb.py --term-lost MS               terminals opened before MS that never closed went with a crash: marks them stopped
  notchdb.py --term-out KEY               a terminal's saved output
  notchdb.py --term-find TEXT             keys of the terminals whose saved output has TEXT
  notchdb.py --term-drop KEY              deletes one
  notchdb.py --import                     moves the old files in once: notifications.jsonl, the job logs, muhobot.json's and todo-state.json's log
  notchdb.py --test

SQLite because macOS's Python has it, it's one file, and WAL takes the jobs' small concurrent writes.
Under launchd (or with DEV_NOTCH_JOB set), capture() sends a script's stdout and stderr here, line by line, under its job's name, so prints,
log lines and tracebacks all land in job_log; the launchd .log file only gets what couldn't be written here.

Data classes (Enes's pick, Dec 2026: GitHub identity, no server; design/db-review.md). Give every new table one:
  local only  never leaves this Mac: claude_usage, notifications, job_log, runs, records, cards, queue, todos, terms and term/out (and Keychain, assistant memory)
  personal    yours, tied to your GitHub login (automerge.py --whoami): settings, rules, layout; still files, not synced
  team        only ids, states and owners, kept where the team already sees them (Trello members, the 🤖 working label, PR assignees)
"""
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

STATE = Path.home() / "Library/Application Support/dev-notch"
def wait_online(host="github.com", tries=40, pause=30):
    """launchd starts a daily job while the Mac sleeps, in short wakes without a network: everything it asks then fails. Counts
    tries, not time, because the clock runs on while the Mac sleeps."""
    for n in range(tries):
        try:
            socket.create_connection((host, 443), 5).close()
            return True
        except OSError:
            if n < tries - 1:
                time.sleep(pause)
    return False


LANG = None  # set by tests


def lang():
    """The language your team's cards and Slack messages are in: the Language section of trello-card.md there (your team settings,
    which the skills read too), e.g. "## Language\\nTurkish". English without one."""
    if LANG:
        return LANG
    try:
        m = re.search(r"^## Language\s+(\w+)", (STATE / "trello-card.md").read_text(), re.M)
    except OSError:
        m = None
    return m.group(1).capitalize() if m else "English"


def words(en, tr):
    """A line Dev Notch itself posts on Slack. shortcut: English and Turkish only; another language gets English."""
    return tr if lang() in ("Turkish", "Türkçe") else en
USAGE_COLS = ("at", "src", "what", "ref", "model", "sid", "input", "output", "cache_read", "cache_write", "cost", "ms", "turns", "ok", "lines", "commits")
STAMP = "notes.stamp"  # touched on each notification: the panel stats it instead of opening the database every 5 s
STAMP_RE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d(?::\d\d)?) ")
# What the database keeps (Enes's ask, Dec 2026: ids and references, never whole conversations or secrets)
SECRET = re.compile(r"(xox[abprs]-[\w-]+|gh[pousr]_\w+|sk-ant-[\w-]+|Bearer\s+[\w.-]+|(?:token|key|secret|password)=[^&\s\"']+)", re.I)
JOB_DAYS = 30  # job_log lines older than this go
TEXT_ROWS = 100  # activity rows past the newest 100 keep only their ids and outcome: no message, answer or title text
PRIVATE = {"assistant": ("text", "answer", "name", "error"), "cleared": ("what",), "todo-rules": ("title", "error")}


def path():
    if not os.environ.get("DEV_NOTCH_DB") and "--test" in sys.argv:  # a script's self-test never writes to the real database
        import tempfile
        os.environ["DEV_NOTCH_DB"] = str(Path(tempfile.mkdtemp()) / "test.db")
    return Path(os.environ.get("DEV_NOTCH_DB") or STATE / "dev-notch.db")


def db(at=None):
    """at: another database file (card-flow passes its own state folder's, so its tests stay in their temp folder)."""
    p = Path(at) if at else path()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=10)
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""
      CREATE TABLE IF NOT EXISTS claude_usage (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, src TEXT NOT NULL, what TEXT, ref TEXT, model TEXT,
        sid TEXT, input INTEGER, output INTEGER, cache_read INTEGER, cache_write INTEGER, cost REAL, ms INTEGER, turns INTEGER, ok INTEGER, lines INTEGER, commits INTEGER);
      CREATE INDEX IF NOT EXISTS claude_usage_at ON claude_usage(at);
      CREATE TABLE IF NOT EXISTS notifications (id TEXT PRIMARY KEY, at INTEGER NOT NULL, src TEXT, text TEXT, go TEXT, link TEXT);
      CREATE INDEX IF NOT EXISTS notifications_at ON notifications(at);
      CREATE TABLE IF NOT EXISTS job_log (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, job TEXT NOT NULL, text TEXT NOT NULL);
      CREATE INDEX IF NOT EXISTS job_log_job ON job_log(job, id);
      CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, job TEXT NOT NULL, at INTEGER NOT NULL, end INTEGER, ms INTEGER, code INTEGER,
        n INTEGER NOT NULL DEFAULT 1, note TEXT);
      CREATE INDEX IF NOT EXISTS runs_job ON runs(job, id);
      CREATE TABLE IF NOT EXISTS records (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, at INTEGER, data TEXT NOT NULL);
      CREATE INDEX IF NOT EXISTS records_kind ON records(kind, id);
      CREATE TABLE IF NOT EXISTS cards (short TEXT PRIMARY KEY, data TEXT NOT NULL, at INTEGER);
      CREATE TABLE IF NOT EXISTS queue (id TEXT PRIMARY KEY, done INTEGER NOT NULL, pos INTEGER NOT NULL, data TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS todos (id TEXT PRIMARY KEY, data TEXT NOT NULL, at INTEGER);
      CREATE TABLE IF NOT EXISTS terms (key TEXT PRIMARY KEY, at INTEGER NOT NULL, end INTEGER, title TEXT, cmd TEXT, cwd TEXT, branch TEXT,
        src TEXT, code INTEGER, sid TEXT, out INTEGER NOT NULL DEFAULT 0);
      CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);""")
    have = {x[1] for x in c.execute("PRAGMA table_info(claude_usage)")}
    for col in {"lines", "commits"} - have:  # databases from before Dec 16, 2026
        try:
            c.execute(f"ALTER TABLE claude_usage ADD COLUMN {col} INTEGER")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e):  # another job added it first
                raise
    return c


# --- Claude usage ---------------------------------------------------------------------------------------------------------------

def usage_row(src, what, out, ref="", size=None):
    """One claude -p JSON result -> a row. Text output (no JSON) still counts as a call, with no tokens. size: (lines, commits) it was about."""
    try:
        d = json.loads(out) if isinstance(out, str) else out
        d = d if isinstance(d, dict) else {}
    except ValueError:
        d = {}
    u = d.get("usage") or {}
    return {"at": int(time.time()), "src": src, "what": what, "ref": ref or None,
            "model": ",".join(sorted(d.get("modelUsage") or {})) or None, "sid": d.get("session_id"),
            "input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0),
            "cache_read": u.get("cache_read_input_tokens", 0), "cache_write": u.get("cache_creation_input_tokens", 0),
            "cost": d.get("total_cost_usd", 0), "ms": d.get("duration_ms"), "turns": d.get("num_turns"),
            "ok": 0 if d.get("is_error") or not d else 1, **dict(zip(("lines", "commits"), size or (None, None)))}


def add(src, what, out, ref="", size=None):
    r = usage_row(src, what, out, ref, size)
    with db() as c:
        c.execute(f"INSERT INTO claude_usage ({','.join(USAGE_COLS)}) VALUES ({','.join('?' * len(USAGE_COLS))})", [r[k] for k in USAGE_COLS])
    return r


def usage(src, what, out="", ref="", log_file=None, size=None):
    """What the scripts call after each Claude call; never fails the caller. log_file: a session log whose last JSON line is the result."""
    try:
        if log_file:
            p = Path(log_file)
            out = next((x for x in reversed(p.read_text(errors="replace").splitlines()) if x.startswith("{")), "") if p.is_file() else ""
        add(src, what, out or "", ref, size)
    except Exception as e:  # the log is never worth a failed job
        print(f"usage log failed: {e}", file=sys.__stderr__)


SMALL = "ANTHROPIC_DEFAULT_HAIKU_MODEL"


def small_model():
    """The newest Sonnet your calls ran on. Claude Code hands small work (every page WebFetch reads) to Haiku whatever --model says;
    SMALL replaces it, but takes only a full id: with the alias `sonnet` WebFetch failed (Dec 30, 2026)."""
    ids = set()
    if path().exists():
        with db() as c:
            ids = {m for (x,) in c.execute("SELECT DISTINCT model FROM claude_usage WHERE model LIKE '%claude-sonnet-%'") for m in re.findall(r"claude-sonnet-\d+(?:-\d+)*", x)}
    return max(ids | {"claude-sonnet-5-6"}, key=lambda m: [int(n) for n in re.findall(r"\d+", m)])


def never_haiku():
    """Every script that starts Claude imports this module, so its sessions inherit SMALL (yours wins if you set one)."""
    try:
        os.environ.setdefault(SMALL, small_model())
    except Exception as e:  # never worth a failed job
        print(f"small model not set: {e}", file=sys.__stderr__)


def summary(days=30):
    t = time.localtime()
    midnight = int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)))
    since = midnight - (max(days, 1) - 1) * 86400
    tok = "input+output+cache_read+cache_write"
    q = (f"SELECT src, COUNT(*), SUM({tok}), SUM(output), ROUND(SUM(cost), 4), GROUP_CONCAT(DISTINCT model) "
         "FROM claude_usage WHERE at >= ? GROUP BY src ORDER BY SUM(cost) DESC")
    keys = ("src", "calls", "tokens", "output", "cost", "models")
    with db() as c:
        by_src = [dict(zip(keys, x)) for x in c.execute(q, (since,))]
        today = [dict(zip(keys, x)) for x in c.execute(q, (midnight,))]
        by_day = [dict(zip(("day", "src", "tokens", "cost"), x)) for x in c.execute(
            f"SELECT date(at, 'unixepoch', 'localtime'), src, SUM({tok}), ROUND(SUM(cost), 4) FROM claude_usage WHERE at >= ? GROUP BY 1, 2 ORDER BY 1", (since,))]
    return {"days": days, "since": since, "sources": by_src, "today": today, "daily": by_day,
            "cost": round(sum(x["cost"] or 0 for x in by_src), 4), "tokens": sum(x["tokens"] or 0 for x in by_src),
            "calls": sum(x["calls"] for x in by_src)}


def recent(n=200, src=None):
    with db() as c:
        c.row_factory = sqlite3.Row
        q = "SELECT * FROM claude_usage" + (" WHERE src = ?" if src else "") + " ORDER BY at DESC, id DESC LIMIT ?"
        return [dict(x) for x in c.execute(q, (src, n) if src else (n,))]


# --- notifications --------------------------------------------------------------------------------------------------------------

def note_add(src, text, go=None, link=None, at=None, nid=None):
    with db() as c:
        c.execute("INSERT OR IGNORE INTO notifications (id, at, src, text, go, link) VALUES (?, ?, ?, ?, ?, ?)",
                  (nid or uuid.uuid4().hex[:12], at or int(time.time()), src, str(text)[:300], go, link))
    (path().parent / STAMP).touch()


def notes(n=500):
    with db() as c:
        c.row_factory = sqlite3.Row
        return [{k: v for k, v in dict(x).items() if v is not None} for x in c.execute("SELECT * FROM notifications ORDER BY at DESC, rowid DESC LIMIT ?", (n,))]


def notes_drop(ids):
    """Dismissed in the panel."""
    with db() as c:
        c.executemany("DELETE FROM notifications WHERE id = ?", [(str(i),) for i in ids])
    (path().parent / STAMP).touch()


def notes_trim(monday, seen):
    with db() as c:
        c.executemany("DELETE FROM notifications WHERE id = ? AND at < ?", [(i, monday) for i in seen])
        if c.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] > 1000:
            c.execute("DELETE FROM notifications WHERE id NOT IN (SELECT id FROM notifications ORDER BY at DESC LIMIT 500)")
    (path().parent / STAMP).touch()


# --- job logs -------------------------------------------------------------------------------------------------------------------

def job_name():
    """The job a run belongs to: launchd's label (XPC_SERVICE_NAME, prefix.name) or DEV_NOTCH_JOB; None when run by hand or the panel."""
    if os.environ.get("DEV_NOTCH_JOB"):
        return os.environ["DEV_NOTCH_JOB"]
    x = os.environ.get("XPC_SERVICE_NAME", "")
    return x.rsplit(".", 1)[-1] if x.count(".") and not x.startswith("application.") else None


def quiet(line):
    """A job's "nothing happened" summary, like {"answered": 0, "found": 0} every 15 s: not worth a row."""
    try:
        d = json.loads(line)
    except ValueError:
        return False
    return isinstance(d, dict) and not any(v for v in d.values())


def scrub(text):
    return SECRET.sub(lambda m: m.group(0).split("=")[0] + "=[hidden]" if "=" in m.group(0) else "[hidden]", str(text))


def log_line(job, text, at=None):
    text = scrub(text).rstrip()
    if not text.strip() or quiet(text):
        return
    m = STAMP_RE.match(text)
    if m and at is None:  # the scripts' own "2026-12-14 23:26:05 …" prefix becomes the row's time
        try:
            at = int(time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S" if m.group(1).count(":") == 2 else "%Y-%m-%d %H:%M")))
            text = text[m.end():]
        except ValueError:
            pass
    with db() as c:
        c.execute("INSERT INTO job_log (at, job, text) VALUES (?, ?, ?)", (at or int(time.time()), job, text[:4000]))
        _said[job] = text[:200]
        if not int(time.time()) % 50:  # now and then, not on every line
            c.execute("DELETE FROM job_log WHERE at < ?", (int(time.time()) - JOB_DAYS * 86400,))


def log(msg, job=None):
    """A script's log line: into job_log under its job (or the script's name), and on stderr when a person or the panel ran it."""
    job = job or job_name()
    try:
        log_line(job or Path(sys.argv[0]).stem, msg)
    except Exception as e:
        print(f"log not written: {e}", file=sys.__stderr__)
    if not job:
        print(time.strftime("%F %T"), msg, file=sys.__stderr__, flush=True)


# --- runs: each job run's start, length, exit code and last line (the Jobs timeline, Dec 2026) --------------------------------------
# A run is written when it starts, with no end; the next start marks one that never ended (stopped, or the Mac went off) as STOPPED.
# Quiet, successful runs of a frequent job add up into one row an hour (n runs, ms in total), so card-flow keeps about 24 rows a day.

STOPPED = -1
NO_RUNS = {"automerge", "muhobot", "todo-rules", "todo-digest"}  # jobs the Jobs tab doesn't list; muhobot alone starts 4 times a minute
_said = {}  # job -> its last line in this process


def run_start(job, at=None):
    with db() as c:
        c.execute("UPDATE runs SET code = ? WHERE job = ? AND code IS NULL", (STOPPED, job))
        return c.execute("INSERT INTO runs (job, at) VALUES (?, ?)", (job, at or int(time.time()))).lastrowid


def run_end(rid, code, note=None, end=None, ms=None):
    end = end or int(time.time())
    with db() as c:
        job, at = c.execute("SELECT job, at FROM runs WHERE id = ?", (rid,)).fetchone()
        ms = (end - at) * 1000 if ms is None else ms
        prev = c.execute("SELECT id, at, end, code, note FROM runs WHERE job = ? AND id < ? ORDER BY id DESC LIMIT 1", (job, rid)).fetchone()
        if prev and not code and not note and prev[3] == 0 and not prev[4] and at - prev[2] < 600 and prev[1] // 3600 == at // 3600:
            c.execute("UPDATE runs SET n = n + 1, ms = ms + ?, end = ? WHERE id = ?", (ms, end, prev[0]))
            c.execute("DELETE FROM runs WHERE id = ?", (rid,))
        else:
            c.execute("UPDATE runs SET end = ?, ms = ?, code = ?, note = ? WHERE id = ?", (end, ms, code, scrub(note)[:200] if note else None, rid))
        c.execute("DELETE FROM runs WHERE at < ?", (end - JOB_DAYS * 86400,))


def runs(days=8):
    """{job: [[at, ms, code, n, note, end], ...]}, oldest first; code None: still running (or never ended)."""
    out = {}
    with db() as c:
        for job, *x in c.execute("SELECT job, at, ms, code, n, note, end FROM runs WHERE at >= ? ORDER BY id", (int(time.time()) - days * 86400,)):
            out.setdefault(job, []).append(x)
    return out


def record(job):
    """Record this process as a run of job. Its children inherit DEV_NOTCH_RUN, so a helper it starts isn't a second run."""
    if job in NO_RUNS or os.environ.get("DEV_NOTCH_RUN"):
        return
    import atexit
    os.environ["DEV_NOTCH_RUN"] = job
    t0, pid, rid, res = time.monotonic(), os.getpid(), run_start(job), {"code": 0}
    real_exit, hook = sys.exit, sys.excepthook

    def leave(code=None):
        res["code"] = code if isinstance(code, int) else 1 if code else 0
        real_exit(code)

    def crash(*a):
        res["code"] = 1
        hook(*a)
    sys.exit, sys.excepthook = leave, crash

    def done():
        if os.getpid() == pid:
            try:
                run_end(rid, res["code"], _said.get(job), ms=int((time.monotonic() - t0) * 1000))  # monotonic stops while the Mac sleeps
            except Exception as e:  # the history is never worth a failed job
                print(f"run not recorded: {e}", file=sys.__stderr__)
    atexit.register(done)


def run_done(job, at, code, out=None):
    """A finished run of a scheduled script or prompt, from its own shell. out: claude's JSON result, whose answer is returned."""
    note, text = None, out
    if out is not None:
        try:
            d = json.loads(out)
            text, cost = d.get("result") or "", d.get("total_cost_usd")
            note = f"${cost:.2f}" if cost is not None else None
            code = code or int(bool(d.get("is_error")))
            usage("scheduled", job, out)
        except (ValueError, AttributeError):
            pass
    run_end(run_start(job, at), code, note)
    return text


class _Lines:
    """A stream that sends each finished line to job_log; what it can't write goes to the real stream (the launchd .log file)."""
    def __init__(self, job, real):
        self.job, self.real, self.buf = job, real, ""

    def write(self, s):
        self.buf += s
        *lines, self.buf = self.buf.split("\n")
        for x in lines:
            try:
                log_line(self.job, x)
            except Exception:
                self.real.write(x + "\n")
                self.real.flush()
        return len(s)

    def flush(self):
        pass

    def isatty(self):
        return False


def capture():
    """Run by a job: its stdout and stderr go to job_log. A no-op when run by hand or by the panel."""
    job = job_name()
    if job:
        try:
            record(job)  # first, so at exit it runs after the last line is written (atexit is last in, first out)
        except Exception as e:
            print(f"run not recorded: {e}", file=sys.__stderr__)
        sys.stdout, sys.stderr = _Lines(job, sys.__stdout__), _Lines(job, sys.__stderr__)
        import atexit
        atexit.register(lambda: [s.write("\n") for s in (sys.stdout, sys.stderr) if isinstance(s, _Lines) and s.buf])


def jobs():
    with db() as c:
        return {j: {"at": at, "text": t} for j, at, t in c.execute(
            "SELECT job, at, text FROM job_log WHERE id IN (SELECT MAX(id) FROM job_log GROUP BY job)")}


def job_log(job, n=40):
    with db() as c:
        rows = c.execute("SELECT at, text FROM job_log WHERE job = ? ORDER BY id DESC LIMIT ?", (job, n)).fetchall()
    return "\n".join(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(at))} {t}" for at, t in reversed(rows))


# --- activity records (the assistant's asks, to-do automation runs) ---------------------------------------------------------------
# Scripts load the newest rows into their state's "log" list and save it back: each row carries its row id as _k, so an edited row is
# updated, a new one inserted and one the script removed deleted. Older rows stay in the database.

def get_records(kind, n=100):
    with db() as c:
        rows = c.execute("SELECT id, data FROM records WHERE kind = ? ORDER BY id DESC LIMIT ?", (kind, n)).fetchall()
    return [{**json.loads(d), "_k": i} for i, d in reversed(rows)]


def put_records(kind, rows, loaded):
    """rows: the list as the script left it; loaded: the _k ids it was given."""
    keep = {r["_k"] for r in rows if r.get("_k")}
    with db() as c:
        c.executemany("DELETE FROM records WHERE id = ? AND kind = ?", [(k, kind) for k in loaded - keep])
        for r in rows:
            d = json.dumps({k: v for k, v in r.items() if k != "_k"}, ensure_ascii=False)
            if r.get("_k"):
                c.execute("UPDATE records SET data = ?, at = ? WHERE id = ?", (d, r.get("at"), r["_k"]))
            else:
                r["_k"] = c.execute("INSERT INTO records (kind, at, data) VALUES (?, ?, ?)", (kind, r.get("at"), d)).lastrowid
        cut = c.execute("SELECT id FROM records WHERE kind = ? ORDER BY id DESC LIMIT 1 OFFSET ?", (kind, TEXT_ROWS - 1)).fetchone()
        for i, d in c.execute("SELECT id, data FROM records WHERE kind = ? AND id < ?", (kind, cut[0])).fetchall() if cut and kind in PRIVATE else []:
            x = json.loads(d)  # past the newest TEXT_ROWS: ids and outcome only
            if any(k in x for k in PRIVATE[kind]):
                c.execute("UPDATE records SET data = ? WHERE id = ?", (json.dumps({k: v for k, v in x.items() if k not in PRIVATE[kind]}, ensure_ascii=False), i))


def load_state(file, kind, n=100):
    """A state JSON with its "log" list from the database (_logk: the row ids it was given, for save_state)."""
    try:
        st = json.loads(Path(file).read_text())
    except (OSError, ValueError):
        st = {}
    st["log"] = get_records(kind, n)
    st["_logk"] = [r["_k"] for r in st["log"]]
    return st


def save_state(st, kind):
    """Saves st["log"] to the database and returns the state without it, for the JSON file."""
    put_records(kind, st.get("log") or [], set(st.get("_logk") or []))
    return {k: v for k, v in st.items() if k not in ("log", "_logk")}


# --- processes: what a Claude session and everything it started use (card-flow's pausing, claude-sessions' CPU and Memory) -------

def procs():
    """pid -> (ppid, CPU %, memory in KB, command) of every process; zombies are left out."""
    out = {}
    for line in subprocess.run(["ps", "-axo", "pid=,ppid=,%cpu=,rss=,stat=,command="], capture_output=True, text=True, errors="replace", env={**os.environ, "LC_ALL": "C"}).stdout.splitlines():
        p = line.split(None, 5)
        if len(p) == 6 and not p[4].startswith("Z"):
            out[int(p[0])] = (int(p[1]), float(p[2]), int(p[3]), p[5])
    return out


def tree(pid, ps):
    """pid and everything under it, parents first. Claude gives each command its own process group, so groups don't find them."""
    kids, out = {}, [pid] if pid in ps else []
    for p, x in ps.items():
        kids.setdefault(x[0], []).append(p)
    for p in out:
        out += kids.get(p, [])
    return out


# --- card-flow's cards and launch queue (were cards.json and queue.json until Dec 2026) -------------------------------------------
# card-flow keeps its shape: load() gives {short: card}, qmut() a {items, done, note, slots, used} dict; saving writes only the rows
# that changed, in one transaction, so a crash can't leave an empty file behind. card-flow's own file locks still order the writers.

def cards_load(at=None):
    with db(at) as c:
        return {k: json.loads(d) for k, d in c.execute("SELECT short, data FROM cards")}


def cards_save(s, at=None):
    with db(at) as c:
        have = dict(c.execute("SELECT short, data FROM cards"))
        if len(have) > 1 and not s:  # cards.json was found emptied twice (Dec 2026): never again in one write
            raise RuntimeError(f"refusing to remove all {len(have)} cards at once")
        c.executemany("DELETE FROM cards WHERE short = ?", [(k,) for k in have.keys() - s.keys()])
        for k, v in s.items():
            d = json.dumps(v, ensure_ascii=False)
            if have.get(k) != d:
                c.execute("INSERT OR REPLACE INTO cards (short, data, at) VALUES (?, ?, ?)", (k, d, int(time.time())))


# --- a Slack to-do's description and checklist, which Slack has no fields for (Dec 2026) --------------------------------------------
# your own text, kept whole and until you change it: the one exception to "references, not content"

def todos_load():
    with db() as c:
        return {k: json.loads(d) for k, d in c.execute("SELECT id, data FROM todos")}


def todo_save(tid, change):
    """change(d) edits {desc, items: [{id, text, done}]} in place, inside one transaction, so two quick ticks both stay."""
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT data FROM todos WHERE id = ?", (tid,)).fetchone()
        d = json.loads(row[0]) if row else {"desc": "", "items": []}
        change(d)
        c.execute("INSERT OR REPLACE INTO todos (id, data, at) VALUES (?, ?, ?)", (tid, json.dumps(d, ensure_ascii=False), int(time.time())))
    return d


QUEUE_META = ("note", "slots", "used", "press", "hold")
ASK_KEEP = 400  # a finished job keeps its prompt only when it's the short skill line; resume prompts carry people's Slack answers


def queue_load(at=None):
    with db(at) as c:
        q = {"items": [], "done": []}
        for done, d in c.execute("SELECT done, data FROM queue ORDER BY done, pos"):
            q["done" if done else "items"].append(json.loads(d))
        for k, v in c.execute(f"SELECT k, v FROM meta WHERE k IN ({','.join('?' * len(QUEUE_META))})", [f"queue.{x}" for x in QUEUE_META]):
            q[k[6:]] = json.loads(v)
        return q


def queue_save(q, at=None):
    rows = []
    for done, lst in ((0, q.get("items") or []), (1, q.get("done") or [])):
        for i, it in enumerate(lst):
            if done and len(it.get("ask") or "") > ASK_KEEP:
                it = {k: v for k, v in it.items() if k != "ask"}
            rows.append((str(it["id"]), done, i, json.dumps(it, ensure_ascii=False)))
    with db(at) as c:
        have = dict((k, (dn, ps, d)) for k, dn, ps, d in c.execute("SELECT id, done, pos, data FROM queue"))
        c.executemany("DELETE FROM queue WHERE id = ?", [(k,) for k in have.keys() - {r[0] for r in rows}])
        c.executemany("INSERT OR REPLACE INTO queue (id, done, pos, data) VALUES (?, ?, ?, ?)", [r for r in rows if have.get(r[0]) != r[1:]])
        c.executemany("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", [(f"queue.{k}", json.dumps(q.get(k))) for k in QUEUE_META])


# --- one-time move of the old files ---------------------------------------------------------------------------------------------

LOG_FILES = {"card-flow": "card-flow", "muhobot": "muhobot", "tg-cleanup": "cleanup", "claude-review": "cleanup", "automerge": "automerge",
             "sentry-rank": "sentry-rank", "claude-skills": "skills-review", "todo-rules": "todo-rules", "todo-digest": "todo-digest"}


# --- the Terminal tab's history (Enes's pick 2 and "7 days, masked", Dec 2026, design/terminal-history-options.html) -------------

TERM_DAYS = 7
TERM_OUT = 1 << 20  # bytes of output kept per terminal, the newest
KEY_RE = re.compile(r"[\w-]+")
SID_RE = re.compile(r"(?:--resume|--session-id)[ =]'?([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})")
ANSI = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)?|[PX^_][^\x1b]*(?:\x1b\\)?|\[[0-?]*[ -/]*[@-~]|[()#][0-9A-Za-z]|[ -~])")
# what a terminal prints on top of SECRET's shapes. Masking can't know every secret, so the files are also yours alone (0600) and go after 7 days
TERM_SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)|\beyJ[\w-]+\.[\w-]+(?:\.[\w-]*)?|\bAKIA[0-9A-Z]{16}\b|"
                         r"\bgithub_pat_\w+|\bsk-[\w-]{16,}|\bvc[a-z]_\w{16,}")
TERM_PAIR = re.compile(r"""([\w-]*(?:token|secret|passw(?:or)?d|api[_-]?key|access[_-]?key|private[_-]?key)[\w-]*["']?\s*[:=]\s*)("[^"\n]*"|'[^'\n]*'|[^\s"',}]+)|(://[^\s:/@]*:)[^\s@/]+(?=@)|(\bAuthorization["']?\s*[:=]\s*["']?(?:Basic|Bearer|token)\s+)[^\s"']+""", re.I)


def term_scrub(text):
    text = TERM_SECRET.sub("[hidden]", str(text))
    text = TERM_PAIR.sub(lambda m: (m.group(1) or m.group(3) or m.group(4)) + "[hidden]", text)
    return scrub(text)


def term_text(raw):
    """A terminal's output as plain text: no colours or cursor moves, and a line redrawn with \\r (a progress bar) once, as it ended.
    Plain before masking: a colour code in the middle of a token would hide it from the patterns."""
    t = ANSI.sub("", raw.decode("utf-8", "replace")).replace("\r\n", "\n")
    out = []
    for line in t.split("\n"):
        line = next((x for x in reversed(line.split("\r")) if x.strip()), "")
        while "\b" in line:  # typed and deleted again
            line = re.sub(r"[^\b]\x08|^\x08+", "", line)
        out.append("".join(c for c in line if c >= " " or c == "\t").rstrip())
    return re.sub(r"\n{4,}", "\n\n\n", "\n".join(out)).strip()


def term_file(key):
    if not KEY_RE.fullmatch(key):
        raise ValueError(f"bad terminal key: {key}")
    return path().parent / "term" / "out" / f"{key}.log"


def term_open(t):
    try:
        b = subprocess.run(["git", "-C", t["cwd"], "branch", "--show-current"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        b = ""
    cmd, m = t.get("cmd") or "", SID_RE.search(t.get("cmd") or "")
    term_file(t["key"])
    with db() as c:
        c.execute("INSERT OR IGNORE INTO terms (key, at, title, cmd, cwd, branch, src, sid) VALUES (?,?,?,?,?,?,?,?)",
                  (t["key"], int(t["at"]), term_scrub(t.get("title") or ""), term_scrub(cmd), t["cwd"], b, t.get("from") or "", m and m.group(1)))
    old = int((time.time() - TERM_DAYS * 86400) * 1000)
    with db() as c:
        gone = [k for (k,) in c.execute("SELECT key FROM terms WHERE coalesce(end, at) < ? AND key != ?", (old, t["key"]))]
    for k in gone:
        term_drop(k)


def term_close(key, code, end, raw=b""):
    """Claude Code's own screen isn't kept: its session file has the conversation, and the redraws read as noise."""
    f = term_file(key)
    with db() as c:
        row = c.execute("SELECT cmd, sid FROM terms WHERE key = ?", (key,)).fetchone()
    if not row:
        return
    text = "" if row[1] or re.search(r"(?:^|[/'\s])claude'?(?:\s|$)", row[0] or "") else term_scrub(term_text(raw))
    if text:
        f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as fh:
            fh.write(text.encode()[-TERM_OUT:])
    with db() as c:
        c.execute("UPDATE terms SET end = ?, code = ?, out = ? WHERE key = ?", (int(end), int(code), len(text), key))


def term_lost(before):
    with db() as c:
        c.execute("UPDATE terms SET end = at, code = -1 WHERE end IS NULL AND at < ?", (int(before),))


def term_drop(key):
    term_file(key).unlink(missing_ok=True)
    with db() as c:
        c.execute("DELETE FROM terms WHERE key = ?", (key,))


def terms():
    cols = ("key", "at", "end", "title", "cmd", "cwd", "branch", "src", "code", "sid", "out")
    with db() as c:
        return [dict(zip(cols, r)) for r in c.execute(f"SELECT {', '.join(cols)} FROM terms WHERE coalesce(end, at) >= ? ORDER BY at DESC", (int((time.time() - TERM_DAYS * 86400) * 1000),))]


def term_find(text):
    text, out = text.lower(), []
    for f in (path().parent / "term" / "out").glob("*.log"):
        try:
            if text in f.read_text(errors="replace").lower():
                out.append(f.stem)
        except OSError:
            pass
    return out


def import_old():
    """Moves the old logs in once and renames each moved file to <name>.imported (nothing is deleted). Safe to run again."""
    done, logs = [], Path.home() / "Library/Logs"
    f = STATE / "notifications.jsonl"
    if f.is_file():
        for line in f.read_text(errors="replace").splitlines():
            try:
                n = json.loads(line)
                note_add(n.get("src"), n.get("text", ""), n.get("go"), n.get("link"), n.get("at"), n.get("id"))
            except (ValueError, AttributeError):
                pass
        f.rename(f.with_name(f.name + ".imported"))
        done.append(f.name)
    for name, job in LOG_FILES.items():
        f = logs / f"{name}.log"
        if not f.is_file() or not f.stat().st_size or f.with_name(f.name + ".imported").exists():  # launchd's new, empty files stay; never over an earlier import
            continue
        at = int(f.stat().st_mtime)
        lines = f.read_text(errors="replace").splitlines()
        stamps = [STAMP_RE.match(x) for x in lines]
        first = next((m for m in stamps if m), None)
        last_at = int(time.mktime(time.strptime(first.group(1)[:16], "%Y-%m-%d %H:%M"))) if first else at
        for x, m in zip(lines, stamps):  # unstamped lines (JSON, tracebacks) take the time of the line before
            if m:
                last_at = int(time.mktime(time.strptime(m.group(1)[:16], "%Y-%m-%d %H:%M")))
            log_line(job, x, None if m else last_at)
        f.rename(f.with_name(f.name + ".imported"))
        done.append(f.name)
    for name, load, save in (("cards.json", None, cards_save), ("queue.json", None, queue_save)):
        f = STATE / name
        if f.is_file():
            try:
                data = json.loads(f.read_text())
            except ValueError:
                continue
            if data:
                save(data)
            f.rename(f.with_name(f.name + ".imported"))
            done.append(name)
    for file, kind in ((STATE / "muhobot.json", "assistant"), (STATE / "todo-state.json", "todo-rules")):
        try:
            st = json.loads(file.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(st.get("log"), list) and st["log"]:
            put_records(kind, [{k: v for k, v in r.items() if k != "_k"} for r in st["log"]], set())
            tmp = file.with_suffix(".tmp")
            tmp.write_text(json.dumps({k: v for k, v in st.items() if k != "log"}, ensure_ascii=False, indent=1))
            tmp.replace(file)
            done.append(f"{file.name} log")
    return done


def test():
    import tempfile
    d = Path(tempfile.mkdtemp())
    os.environ["DEV_NOTCH_DB"] = str(d / "t.db")
    with sqlite3.connect(os.environ["DEV_NOTCH_DB"]) as c:  # an older database gets the new columns
        c.execute("CREATE TABLE claude_usage (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, src TEXT NOT NULL, what TEXT, ref TEXT, model TEXT, "
                  "sid TEXT, input INTEGER, output INTEGER, cache_read INTEGER, cache_write INTEGER, cost REAL, ms INTEGER, turns INTEGER, ok INTEGER)")
    out = {"type": "result", "is_error": False, "duration_ms": 1200, "num_turns": 1, "session_id": "s1", "total_cost_usd": 0.012,
           "usage": {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 300, "cache_creation_input_tokens": 5},
           "modelUsage": {"claude-sonnet-5-5": {}}}
    r = add("assistant", "answer", json.dumps(out), "https://slack/x")
    assert r["input"] == 10 and r["cost"] == 0.012 and r["model"] == "claude-sonnet-5-5" and r["ok"] == 1
    assert add("tasks", "card task", "plain text, no json")["ok"] == 0
    assert small_model() == "claude-sonnet-5-6"  # an older one in the log doesn't win
    add("x", "newer", {"modelUsage": {"claude-haiku-5-5": {}, "claude-sonnet-5-10": {}}})
    assert small_model() == "claude-sonnet-5-10"
    with db() as c:
        c.execute("DELETE FROM claude_usage WHERE src = 'x'")
    (d / "s.log").write_text("working…\n" + json.dumps(out) + "\n")
    usage("card-task", "#x task", log_file=d / "s.log")
    s = summary()
    assert s["calls"] == 3 and s["cost"] == 0.024 and len(s["today"]) == 3 and summary(1)["calls"] == 3
    assert [x["src"] for x in recent()][-1] == "assistant" and len(recent(src="assistant")) == 1
    assert add("sized", "x", json.dumps(out), size=(120, 3))["lines"] == 120 and recent(src="sized")[0]["commits"] == 3
    # notifications
    note_add("tasks", "#abc done", "cards:abc")
    n = notes()
    assert len(n) == 1 and n[0]["go"] == "cards:abc" and (d / STAMP).exists()
    note_add("tasks", "dismissed", nid="gone"); notes_drop(["gone", "nope"]); assert "gone" not in [x["id"] for x in notes()]
    notes_trim(int(time.time()) + 1, [n[0]["id"]])
    assert notes() == []
    # job logs: a captured job's prints and its own stamped lines; quiet summaries are skipped
    os.environ["DEV_NOTCH_JOB"] = "card-flow"
    w = _Lines(job_name(), sys.__stderr__)
    w.write('2026-12-14 23:26:05 #x7 moved\n{"answered": 0, "found": 0}\n{"answered": 1}\nhalf')
    w.write(" line\n")
    del os.environ["DEV_NOTCH_JOB"]
    lines = job_log("card-flow").splitlines()
    assert len(lines) == 3 and lines[0] == "2026-12-14 23:26:05 #x7 moved" and lines[1].endswith('{"answered": 1}') and lines[2].endswith("half line")
    assert jobs()["card-flow"]["text"] == "half line"
    # records: load, edit, add, remove, save
    put_records("assistant", [{"ts": "1", "state": "answered"}, {"ts": "2", "state": "task requested"}], set())
    st = load_state(d / "none.json", "assistant")
    st["log"][1]["state"] = "task started"
    st["log"] = [r for r in st["log"] if r["ts"] != "1"] + [{"ts": "3", "state": "answered"}]
    assert save_state(st, "assistant") == {}
    assert [(r["ts"], r["state"]) for r in get_records("assistant")] == [("2", "task started"), ("3", "answered")]
    put_records("assistant", [{"ts": str(i), "text": "hi", "answer": "a", "name": "Ali", "user": "U1"} for i in range(TEXT_ROWS + 1)], set())
    rows = get_records("assistant", 10 ** 6)
    assert len(rows) == 103 and "text" not in rows[2] and rows[2]["user"] == "U1" and rows[3]["text"] == "hi"  # the 2 above, then 101
    assert scrub("GET https://api.trello.com/1/x?key=abc&token=def failed xoxp-123-456") == "GET https://api.trello.com/1/x?key=[hidden]&token=[hidden] failed [hidden]"
    # runs: quiet ones add up per hour, news and failures stand alone, one that never ended is stopped, helpers don't count
    h = int(time.time()) // 3600 * 3600 - 7200
    for k, (code, note) in enumerate([(0, None), (0, None), (0, "PR opened token=abc"), (0, None), (2, None)]):
        run_end(run_start("cf", h + k * 120), code, note, end=h + k * 120 + 5)
    run_start("cf", h + 900)
    run_start("cf", h + 1800)
    assert [(x[2], x[3], x[4]) for x in runs()["cf"]] == [(0, 2, None), (0, 1, "PR opened token=[hidden]"), (0, 1, None), (2, 1, None), (STOPPED, 1, None), (None, 1, None)]
    assert runs()["cf"][0][1] == 10000
    assert run_done("claude-x", h, 0, '{"result": "All good", "total_cost_usd": 0.123}') == "All good" and runs()["claude-x"][0][4] == "$0.12"
    assert run_done("claude-x", h + 99, 1, "not json") == "not json" and runs()["claude-x"][1][2] == 1
    env = {k: v for k, v in os.environ.items() if k not in ("DEV_NOTCH_RUN", "XPC_SERVICE_NAME")}
    me = f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parent)!r}); import notchdb; notchdb.capture(); "
    for job, code in (("t-ok", "print('two done')"), ("t-exit", "sys.exit(3)"), ("t-crash", "1/0"), ("muhobot", "print('x')")):
        subprocess.run([sys.executable, "-c", me + code], env={**env, "DEV_NOTCH_JOB": job}, capture_output=True)
    subprocess.run([sys.executable, "-c", me], env={**env, "DEV_NOTCH_JOB": "t-child", "DEV_NOTCH_RUN": "t-ok"}, capture_output=True)
    got = runs()
    assert (got["t-ok"][0][2], got["t-ok"][0][4]) == (0, "two done") and got["t-exit"][0][2] == 3 and got["t-crash"][0][2] == 1, got
    assert "muhobot" not in got and "t-child" not in got
    # cards and queue: only changed rows, never all cards at once, finished jobs drop long prompts
    cards_save({"a": {"title": "A"}, "b": {"title": "B"}})
    s2 = cards_load()
    s2["a"]["status"] = "Done"
    del s2["b"]
    cards_save(s2)
    assert cards_load() == {"a": {"title": "A", "status": "Done"}}
    cards_save({"a": {}, "c": {}})
    try:
        cards_save({})
        raise AssertionError("emptied")
    except RuntimeError:
        pass
    queue_save({"items": [{"id": "q2", "ask": "x" * 900}], "done": [{"id": "q1", "ask": "y" * 900}, {"id": "q0", "ask": "short"}], "note": "waiting", "slots": 4, "used": 2})
    q = queue_load()
    assert [i["id"] for i in q["items"]] == ["q2"] and len(q["items"][0]["ask"]) == 900 and "ask" not in q["done"][0] and q["done"][1]["ask"] == "short"
    assert q["note"] == "waiting" and q["slots"] == 4
    q["done"].append(q["items"].pop())
    queue_save(q)
    assert queue_load()["items"] == [] and [i["id"] for i in queue_load()["done"]] == ["q1", "q0", "q2"]
    # the Terminal tab's history: plain masked output in a file only you can read, none for Claude's own screen, gone after 7 days
    now, sid = int(time.time() * 1000), "0a1b2c3d-0000-4000-8000-0123456789ab"
    term_open({"key": "1-1", "at": now, "title": "env", "cmd": "API_KEY=abc123 yarn test", "cwd": "/", "from": "dev"})
    raw = ("\x1b[32mok\x1b[0m\r\n 10%\r 100% done\r\nlx\bs\r\ntoken=\x1b[1mabc=def\x1b[0m\r\n{\"clientSecret\": \"q w\", \"n\": 1}\nDB_PASSWORD: hunter2\npostgres://me:pw1@h/db\n"
           "Authorization: Basic Zm9v\neyJhbGci.eyJzdWIi.c2ln\n-----BEGIN RSA PRIVATE KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----\n\x1b]0;title\x07end").encode()
    term_close("1-1", 1, now + 5, raw)
    got = term_file("1-1").read_text()
    assert got.startswith("ok\n 100% done\nls\n") and got.endswith("end") and '"n": 1' in got, got
    assert not any(x in got for x in ("abc", "def", "q w", "hunter2", "pw1", "Zm9v", "eyJ", "MIIE", "title", "\x1b")), got
    assert oct(term_file("1-1").stat().st_mode)[-3:] == "600" and term_find("100% DONE") == ["1-1"]
    term_open({"key": "1-2", "at": now + 1, "title": "claude", "cmd": f"/x/claude --model opus --resume {sid} \"hi\"", "cwd": "/nope", "from": "claude"})
    term_close("1-2", 0, now + 9, b"screen")
    term_open({"key": "1-3", "at": now + 2, "title": "zsh", "cmd": "", "cwd": "/", "from": "term"})
    term_lost(now + 1)
    t = terms()
    assert [(x["key"], x["code"], x["sid"]) for x in t] == [("1-3", None, None), ("1-2", 0, sid), ("1-1", 1, None)] and "abc123" not in t[2]["cmd"] and not t[1]["out"], t
    term_lost(now + 9)
    assert terms()[0]["code"] == -1
    with db() as c:
        c.execute("UPDATE terms SET at = 1, end = 2 WHERE key = '1-1'")
    term_open({"key": "1-4", "at": now + 9, "title": "zsh", "cmd": "", "cwd": "/"})
    assert not term_file("1-1").exists() and "1-1" not in [x["key"] for x in terms()]
    try:
        term_file("../x")
        raise AssertionError("path")
    except ValueError:
        pass
    print("ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    cmd = a[:1]
    if cmd == ["--add"] and len(a) >= 3:
        usage(a[1], a[2], "" if len(a) >= 5 else sys.stdin.read(), a[3] if len(a) > 3 else "", a[4] if len(a) >= 5 else None)
    elif cmd == ["--summary"]:
        print(json.dumps(summary(int(a[1]) if len(a) > 1 else 30)))
    elif cmd == ["--list"]:
        print(json.dumps(recent(int(a[1]) if len(a) > 1 else 200, a[2] if len(a) > 2 else None)))
    elif cmd == ["--notes"]:
        print(json.dumps(notes(int(a[1]) if len(a) > 1 else 500), ensure_ascii=False))
    elif cmd == ["--notify"]:
        n = json.loads(sys.stdin.read())
        note_add(n["src"], n["text"], n.get("go"))
    elif cmd == ["--notes-drop"]:
        notes_drop(json.loads(sys.stdin.read() or "[]"))
    elif cmd == ["--notes-trim"] and len(a) > 1:
        notes_trim(int(a[1]), json.loads(sys.stdin.read() or "[]"))
    elif cmd == ["--jobs"]:
        print(json.dumps({"logs": jobs(), "runs": runs()}, ensure_ascii=False))
    elif cmd == ["--run"] and len(a) > 3:  # --run JOB START CODE [--claude, the JSON result on stdin]
        t = run_done(a[1], int(a[2]), int(a[3]), sys.stdin.read() if a[4:] == ["--claude"] else None)
        if t:
            print(t)
    elif cmd == ["--log"] and len(a) > 1:
        print(job_log(a[1], int(a[2]) if len(a) > 2 else 40))
    elif cmd == ["--cards"]:
        print(json.dumps(cards_load(), ensure_ascii=False))
    elif cmd == ["--records"] and len(a) > 1:
        print(json.dumps(get_records(a[1], int(a[2]) if len(a) > 2 else 100), ensure_ascii=False))
    elif cmd == ["--terms"]:
        print(json.dumps(terms(), ensure_ascii=False))
    elif cmd == ["--term-open"]:
        term_open(json.loads(sys.stdin.read()))
    elif cmd == ["--term-close"] and len(a) > 3:
        term_close(a[1], int(a[2]), int(a[3]), sys.stdin.buffer.read())
    elif cmd == ["--term-lost"] and len(a) > 1:
        term_lost(int(a[1]))
    elif cmd == ["--term-out"] and len(a) > 1:
        f = term_file(a[1])
        print(f.read_text(errors="replace") if f.exists() else "")
    elif cmd == ["--term-find"] and len(a) > 1:
        print(json.dumps(term_find(a[1])))
    elif cmd == ["--term-drop"] and len(a) > 1:
        term_drop(a[1])
    elif cmd == ["--import"]:
        print(json.dumps(import_old()))
    elif cmd == ["--test"]:
        test()
    elif cmd == ["--small-model"]:
        print(small_model())
    else:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
else:
    never_haiku()
