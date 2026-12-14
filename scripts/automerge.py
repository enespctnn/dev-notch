#!/usr/bin/env -S python3 -I
"""Merges open PRs that meet your rules, in any GitHub repo. Free: gh and Trello only, never Claude.

  (no flag)      the automerge job: for each rule that is on, merge every PR that meets all of its conditions
  --now          the job run, but every automation that is on checks now, whatever its schedule (Check now)
  --check        the same, but only reports each open PR and what it still waits for, as JSON (merges nothing)
  --deploy [ID]  triggers every rule's deploy hook, or just that rule's (the Auto-merge view's Deploy now)
  --test         self-check

Rules live in ~/Library/Application Support/dev-notch/automerge.json, edited in the automerge job's row:
  {"rules": [{"id", "on", "repo": "owner/name", "base": "main", "head": "glob or empty",
              "card": "Approved" | "",   # the PR's branch is #<card>-…, and that Trello card's Status is this
              "checks": bool,            # every check at the head commit passed (none pending)
              "reviewed": bool,          # GitHub's review decision is APPROVED (before any auto-approve)
              "authors": [..], "label": "",  # only PRs by these authors / with this label
              "approve": bool,           # approve the PR as you first, when it isn't yet (never your own PRs)
              "method": "merge" | "squash" | "rebase",
              "hook": "Keychain service",  # a deploy hook URL in Keychain, POSTed once after a run's merges
              "sched": {"every": seconds} | {"times": [{"d", "t"}]}}]}  # when it checks (default every 5 min)
The job wakes every minute; each automation checks only when its own schedule says so (last checks in automerge-state.json).
Drafts are never merged. Merged branches are left in place (tg-cleanup offers them later).
"""
import fnmatch
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import notchdb  # noqa: E402  logs, notifications and Claude usage, in dev-notch.db

HERE = Path(__file__).resolve().parent
STATE_DIR = Path(os.environ.get("CARD_FLOW_STATE") or Path.home() / "Library/Application Support/dev-notch")
RULES = STATE_DIR / "automerge.json"
LAST = STATE_DIR / "automerge-state.json"  # {rule id: when it last checked}
DEFAULT_SCHED = {"every": 300}
GH = os.environ.get("CARD_FLOW_GH") or "gh"
REPO = re.compile(r"^[\w.-]+/[\w.-]+$")
CARD = re.compile(r"^#?([A-Za-z0-9]{8})-")
OK_CHECKS = {"SUCCESS", "NEUTRAL", "SKIPPED"}


def log(msg):
    notchdb.log(msg)


def gh(*args):
    r = subprocess.run([GH, *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    return r.stdout


def load_rules():
    try:
        rules = json.loads(RULES.read_text()).get("rules") or []
    except (OSError, ValueError):
        rules = seed()
    return [r for r in rules if REPO.match(r.get("repo", "")) and r.get("base")]


def seed():
    """First run: the old porta-automerge as a rule (switched off: turn it on once porta-automerge is removed)."""
    try:
        porta = json.loads((STATE_DIR / "config.json").read_text()).get("porta") or {}
    except (OSError, ValueError):
        porta = {}
    rules = [{"id": "porta", "on": False, "repo": porta["repo"], "base": "main", "approve": True, "method": "merge", "hook": "porta-vercel-deploy-hook"}] if REPO.match(porta.get("repo", "")) else []
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    RULES.write_text(json.dumps({"rules": rules}, indent=1))
    return rules


def card_flow():
    spec = importlib.util.spec_from_file_location("card_flow", HERE / "card-flow.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Cards:
    """A card's Status by shortLink, read from Trello at most once a run (any board you can see)."""
    def __init__(self):
        self.cf, self.opts, self.seen = None, {}, {}

    def status(self, short):
        if short not in self.seen:
            try:
                self.cf = self.cf or card_flow()
                c = self.cf.trello(f"cards/{short}", fields="idBoard,closed", customFieldItems="true")
                if c["idBoard"] not in self.opts:
                    self.opts[c["idBoard"]] = self.cf.status_options(c["idBoard"])
                self.seen[short] = self.cf.status_of(c, self.opts[c["idBoard"]])
            except (Exception, SystemExit) as e:  # card-flow exits on a missing sign-in
                log(f"card #{short}: couldn't read its Status ({e})")
                self.seen[short] = None
        return self.seen[short]


def checks_state(rollup):
    """'ok', 'pending' or 'failed' for a PR's statusCheckRollup (no checks counts as ok)."""
    pending = False
    for c in rollup or []:
        st = (c.get("conclusion") or c.get("state") or "").upper()
        if c.get("status") and c["status"].upper() != "COMPLETED":
            pending = True
        elif st in ("PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS", ""):
            pending = True
        elif st not in OK_CHECKS:
            return "failed"
    return "pending" if pending else "ok"


def waits(rule, pr, me, card_status):
    """What this PR still waits for under the rule: [] means merge it."""
    w = []
    if pr.get("isDraft"):
        w.append("draft")
    author = (pr.get("author") or {}).get("login", "")
    if rule.get("head") and not fnmatch.fnmatchcase(pr.get("headRefName", ""), rule["head"]):
        w.append(f"branch isn't {rule['head']}")
    if rule.get("authors") and author not in rule["authors"]:
        w.append(f"author {author}")
    if rule.get("label") and rule["label"] not in [l.get("name") for l in pr.get("labels") or []]:
        w.append(f"no {rule['label']} label")
    if rule.get("card"):
        m = CARD.match(pr.get("headRefName", ""))
        st = card_status(m.group(1)) if m else None
        if st != rule["card"]:
            w.append(f"card {st or 'unread'}" if m else "no card in branch")
    if rule.get("checks"):
        cs = checks_state(pr.get("statusCheckRollup"))
        if cs != "ok":
            w.append(f"checks {cs}")
    approved = pr.get("reviewDecision") == "APPROVED"
    if rule.get("reviewed") and not approved:
        w.append("review")
    elif not approved and pr.get("reviewDecision") == "REVIEW_REQUIRED" and (not rule.get("approve") or author == me):
        w.append("approval" if author != me else "a teammate's approval")
    return w


def is_due(rule, last, now, due):
    return due(rule.get("sched") or DEFAULT_SCHED, last.get(rule.get("id"), 0), now)


def run(act=True, force=False):
    rules = [r for r in load_rules() if act is False or r.get("on")]
    try:
        last = json.loads(LAST.read_text())
    except (OSError, ValueError):
        last = {}
    now = time.time()
    if act and not force:
        rules = [r for r in rules if is_due(r, last, now, card_flow().due)]
    if not rules:
        return []
    me = gh("api", "user", "--jq", ".login").strip()
    cards, out, hooks = Cards(), [], set()
    for rule in rules:
        res = {"id": rule.get("id"), "repo": rule["repo"], "base": rule["base"], "prs": []}
        out.append(res)
        try:
            prs = json.loads(gh("pr", "list", "--repo", rule["repo"], "--base", rule["base"], "--state", "open", "--limit", "50",
                                "--json", "number,title,url,author,isDraft,headRefName,labels,reviewDecision,statusCheckRollup"))
        except RuntimeError as e:
            res["error"] = str(e)
            log(f"{rule['repo']}: gh pr list failed: {e}")
            continue
        for pr in prs:
            w = waits(rule, pr, me, cards.status)
            res["prs"].append({"n": pr["number"], "title": pr["title"], "url": pr["url"], "author": (pr.get("author") or {}).get("login", ""), "branch": pr.get("headRefName", ""), "waits": w})
            if w or not act:
                continue
            tag = f"{rule['repo']}#{pr['number']}"
            try:
                if pr.get("reviewDecision") != "APPROVED" and rule.get("approve") and pr["author"]["login"] != me:
                    gh("pr", "review", str(pr["number"]), "--repo", rule["repo"], "--approve", "--body", "Auto-approved by Dev Notch automerge.")
                    log(f"{tag} approved")
                gh("pr", "merge", str(pr["number"]), "--repo", rule["repo"], f"--{rule.get('method') if rule.get('method') in ('merge', 'squash', 'rebase') else 'merge'}")
                log(f"{tag} merged into {rule['base']} (author {pr['author']['login']})")
                if rule.get("hook"):
                    hooks.add(rule["hook"])
            except RuntimeError as e:
                log(f"{tag} not merged, retrying next run: {e}")
    if act:
        last.update({r.get("id"): int(now) for r in rules})
        LAST.write_text(json.dumps(last))
    for h in hooks:  # one deploy per run covers every PR merged in it
        deploy(h, "after merges")
    return out


def deploy(service, why):
    r = subprocess.run(["security", "find-generic-password", "-s", service, "-w"], capture_output=True, text=True)
    url = r.stdout.strip()
    if not url.startswith("https://"):
        return log(f"deploy failed: no {service} in Keychain")
    c = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--max-time", "30", "-X", "POST", "-o", "/dev/null", "-K", "-"], input=f'url = "{url}"\n', capture_output=True, text=True)
    log(f"deploy triggered ({service}, {why})" if c.returncode == 0 else f"deploy failed ({service}): {c.stderr.strip()[-200:]}")


def test():
    me, st = "me", {"abcdEFGH": "Approved", "zzzzZZZZ": "Testing"}.get
    pr = {"number": 1, "author": {"login": "hazal"}, "isDraft": False, "headRefName": "#abcdEFGH-loan-pages", "labels": [], "reviewDecision": "REVIEW_REQUIRED",
          "statusCheckRollup": [{"status": "COMPLETED", "conclusion": "SUCCESS"}, {"state": "SUCCESS"}]}
    assert waits({"approve": True}, pr, me, st) == []
    assert waits({}, pr, me, st) == ["approval"]
    assert waits({"approve": True}, {**pr, "author": {"login": "me"}}, me, st) == ["a teammate's approval"]
    assert waits({"approve": True, "reviewed": True}, pr, me, st) == ["review"]
    assert waits({"approve": True, "card": "Approved", "checks": True}, pr, me, st) == []
    assert waits({"approve": True, "card": "Approved"}, {**pr, "headRefName": "#zzzzZZZZ-x"}, me, st) == ["card Testing"]
    assert waits({"approve": True, "card": "Approved"}, {**pr, "headRefName": "feature/x"}, me, st) == ["no card in branch"]
    assert waits({"approve": True, "head": "#*"}, {**pr, "headRefName": "feature/x"}, me, st) == ["branch isn't #*"]
    assert waits({"approve": True, "authors": ["ali"], "label": "automerge"}, pr, me, st) == ["author hazal", "no automerge label"]
    assert waits({"approve": True}, {**pr, "isDraft": True}, me, st) == ["draft"]
    assert checks_state([{"status": "IN_PROGRESS"}]) == "pending" and checks_state([{"conclusion": "FAILURE", "status": "COMPLETED"}]) == "failed"
    assert checks_state([{"state": "PENDING"}]) == "pending" and checks_state([]) == "ok"
    assert waits({"approve": True}, {**pr, "reviewDecision": ""}, me, st) == []  # no review required by the repo
    due = card_flow().due
    assert is_due({"id": "a"}, {}, 1000, due) and not is_due({"id": "a"}, {"a": 900}, 1000, due) and is_due({"id": "a"}, {"a": 600}, 1000, due)
    assert not is_due({"id": "a", "sched": {"every": 3600}}, {"a": 0}, 1000, due)
    print("ok")


if __name__ == "__main__":
    if (job := os.environ.get("XPC_SERVICE_NAME", "")).count(".") and not job.startswith("application."):  # run by launchd: a heartbeat for Jobs' Last run (logs change only when there's news)
        (beats := Path.home() / "Library/Application Support/dev-notch/beats").mkdir(parents=True, exist_ok=True); (beats / job).touch()
    notchdb.capture()  # under launchd its output goes to job_log
    if "--test" in sys.argv:
        test()
    elif "--deploy" in sys.argv:
        only = sys.argv[sys.argv.index("--deploy") + 1:]  # --deploy RULE_ID deploys that rule's hook only
        for h in {r["hook"] for r in load_rules() if r.get("hook") and (not only or r.get("id") == only[0])}:
            deploy(h, "manual")
    elif "--check" in sys.argv:
        try:
            print(json.dumps(run(act=False), ensure_ascii=False))
        except RuntimeError as e:
            print(json.dumps({"error": str(e)}))
    else:
        try:
            run(force="--now" in sys.argv)
        except RuntimeError as e:
            log(f"run failed: {e}")
            sys.exit(1)
