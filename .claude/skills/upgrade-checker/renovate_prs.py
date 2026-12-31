#!/usr/bin/env python3
"""List, merge, hold and revert Renovate PRs for the upgrade-checker skill.

The skill decides whether an update is wise. This script decides whether it is
*allowed*: the rules that must not depend on judgment, or on anything a release
note says, live here and are re-checked at the moment of merging. The policy and
the reasons are in argocd/README.md's Renovate section.

    renovate_prs.py list                          # open PRs, as JSON
    renovate_prs.py merge REPO NUMBER SHA         # squash-merge the reviewed commit
    renovate_prs.py hold REPO NUMBER BODY_FILE    # `hold` label plus one comment, and a failing
                                                  # status if Renovate would merge it by itself
    renovate_prs.py revert REPO NUMBER BODY_FILE  # undo a merge from the last 2 days: open the revert,
                                                  # wait for its checks, merge it, and refuse that
                                                  # version from now on
    renovate_prs.py merged [HOURS]                # merged in the last HOURS (25)
    renovate_prs.py check REPO NUMBER             # diff and class only, any PR state

REPO is the name without the owner. The repos come from the CronJob's args.
Needs only `gh`, logged in as the owner, and Python 3.9 (macOS's own).
"""

import hashlib
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

OWNER = "jakerobb"
CRONJOB = Path(__file__).resolve().parents[3] / "manifests/renovate/cronjob.yaml"
GUARD = str(Path(__file__).resolve().with_name("guarded_upgrade.py"))
HOLD_LABEL = "hold"
MARKER = "<!-- renovate-hold: {} -->"
# Renovate ignores the label when it merges a PR itself, but not a failing status.
HOLD_STATUS = "upgrade-checker/hold"
REVERTED_LABEL = "reverted"
REVERT_WITHIN = timedelta(days=2)
CHECKS_TIME = 8 * 60  # how long `revert` waits for the revert's checks

# Generated files: their content follows from the manifest next to them.
LOCK_FILES = ("package-lock.json", "go.mod", "go.sum", ".terraform.lock.hcl")

# homelab only. These need a way back saved first, which guarded_upgrade.py does (and it
# syncs Cilium and ArgoCD, which don't sync by themselves).
GUARDED = {
    "cilium": re.compile(r"^(argocd/apps|talos)/cilium/"),
    "argocd": re.compile(r"^argocd/(apps/argocd|install)/"),
    "matter-server": re.compile(r"^(argocd/apps|manifests)/matter-server/"),
}
# homelab only. The house, DNS and alert delivery, and storage: the skill merges these one at a time
# and tests after each.
ATTENDED = re.compile(
    r"^(argocd/apps|manifests|docker-compose)/"
    r"(homeassistant|zwave-js-ui|zigbee2mqtt|mosquitto|unbound|external-dns|ntfy|ntfy-alertmanager)/"
)
STORAGE = re.compile(
    r"^(argocd/apps|manifests)/(democratic-csi|democratic-csi-nfs|local-path-provisioner|external-snapshotter)/"
)
OWN_IMAGE = re.compile(rf"^Update docker\.io/{OWNER}/")  # our own deploys, not upgrades
CLASSES = ("guarded", "storage", "attended")  # a PR that touches several counts as the first
COMPOSE_FILE = "docker-compose/docker-compose.yml"


def gh(*args, check=True):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"gh {' '.join(args[:4])} failed: {r.stderr.strip()}")
    return r


def gh_json(*args):
    return json.loads(gh(*args).stdout)


def each(fn, items):
    """Run fn over items a few at a time (nearly all the time is spent waiting on GitHub)."""
    with ThreadPoolExecutor(6) as pool:
        return list(pool.map(fn, items))


def repos():
    found = re.findall(rf"^\s*- {OWNER}/([\w.-]+)\s*$", CRONJOB.read_text(), re.M)
    if not found:
        sys.exit(f"no repositories found in {CRONJOB}")
    return found


def normalise(line):
    """Blank out versions and digests, so an old and a new line compare equal."""
    line = re.sub(r"@?sha256:[0-9a-f]{64}", "", line)
    line = re.sub(r"\b[0-9a-f]{40}\b", "H", line)
    line = re.sub(r"\bv?\d+(?:[.\-+_][0-9A-Za-z]+)*", "V", line)
    return line.strip()


def minor(line):
    found = re.search(r"targetRevision:\s*v?(\d+\.\d+)\.", line)
    return found and found[1]


def read_diff(repo, number):
    """Return (problems, class, key, guarded apps). The key names what is being updated to: it
    survives a rebase, and changes when Renovate moves the PR to another version."""
    pages = gh_json("api", "--paginate", "--slurp", f"repos/{OWNER}/{repo}/pulls/{number}/files?per_page=100")
    files = [f for page in pages for f in page]
    problems, added_all, kinds, guarded = [], [], set(), set()
    for f in files:
        name = f["filename"]
        lock = name.rsplit("/", 1)[-1] in LOCK_FILES
        patch = f.get("patch", "")
        added = [x[1:] for x in patch.splitlines() if x.startswith("+")]
        removed = [x[1:] for x in patch.splitlines() if x.startswith("-")]
        added_all += [f["sha"]] if lock else added
        if f["status"] != "modified":
            problems.append(f"{name} is {f['status']}, not modified")
        elif not lock and not patch:
            problems.append(f"{name}: no diff to check")
        elif not lock and sorted(map(normalise, added)) != sorted(map(normalise, removed)):
            problems.append(f"{name} changes more than versions")
        if repo == "homelab":
            app = next((a for a, files in GUARDED.items() if files.match(name)), None)
            if app:
                kinds.add("guarded")
                guarded.add(app)
                if app == "cilium" and set(filter(None, map(minor, added))) != set(filter(None, map(minor, removed))):
                    problems.append("a new Cilium minor version: Jake picks the time")
            elif STORAGE.match(name):
                kinds.add("storage")
            elif ATTENDED.match(name) or (name == COMPOSE_FILE and any("unbound" in x for x in added)):
                kinds.add("attended")
    if not files:
        problems.append("empty diff")
    if len(guarded) > 1:
        problems.append("updates more than one guarded app")
    kind = next((k for k in CLASSES if k in kinds), "normal")
    key = hashlib.sha256("\n".join(sorted(added_all)).encode()).hexdigest()[:16]
    return problems, kind, key, sorted(guarded)


FIELDS = ("number,title,url,state,isDraft,author,baseRefName,headRefName,headRefOid,isCrossRepository,"
          "labels,commits,comments,mergeable,statusCheckRollup,createdAt")


def load(repo, number):
    for _ in range(6):  # GitHub works out `mergeable` lazily
        pr = gh_json("pr", "view", str(number), "-R", f"{OWNER}/{repo}", "--json", FIELDS)
        if pr["mergeable"] != "UNKNOWN" or pr["state"] != "OPEN":
            break
        time.sleep(5)
    return pr


def is_renovates(pr):
    # Renovate uses the owner's token, so the author alone proves nothing, and a
    # fork can name its branch anything. A branch in the repo itself can't be faked.
    return (pr["author"]["login"] == OWNER and not pr["isCrossRepository"]
            and pr["headRefName"].startswith("renovate/") and pr["baseRefName"] == "main")


def reverted_keys(repo):
    """What earlier updates in this repo were reverted from. Renovate proposes them again."""
    prs = gh_json("pr", "list", "-R", f"{OWNER}/{repo}", "--state", "merged", "--label", REVERTED_LABEL,
                  "--limit", "100", "--json", "number,comments")
    pattern = re.compile(re.escape(MARKER).replace(re.escape("{}"), "([0-9a-f]+)"))
    return {key: p["number"] for p in prs for c in p["comments"] if c["author"]["login"] == OWNER
            for key in pattern.findall(c["body"])}


def evaluate(repo, pr):
    blockers, kind, key, guarded = read_diff(repo, pr["number"])
    undone = reverted_keys(repo).get(key)
    if undone:
        blockers.append(f"this version was merged before and reverted (#{undone})")
    labels = {x["name"] for x in pr["labels"]}
    if not is_renovates(pr):
        blockers.append("not a Renovate branch of this repo")
    if pr["state"] != "OPEN" or pr["isDraft"]:
        blockers.append("not open")
    if len(pr["commits"]) != 1:
        blockers.append("has commits besides Renovate's own")
    if pr["mergeable"] != "MERGEABLE":
        blockers.append(f"mergeable: {pr['mergeable']}")
    checks = states(pr)
    bad = [f"{n}: {s}" for n, s in checks.items() if s not in ("SUCCESS", "NEUTRAL", "SKIPPED")]
    if bad or not checks:
        blockers.append("checks not green: " + (", ".join(bad) or "none reported"))
    automerge = "automerge" in labels
    if automerge and OWN_IMAGE.match(pr["title"]):
        blockers.append("our own image, which Renovate merges itself")
    held = any(c["author"]["login"] == OWNER and MARKER.format(key) in c["body"] for c in pr["comments"])
    if held:
        blockers.append("held at this version")
        if automerge and HOLD_STATUS not in checks:  # a rebase loses it
            blockers.append("but Renovate can still merge it: run `hold` again")
    return {"repo": repo, "number": pr["number"], "title": pr["title"], "url": pr["url"], "sha": pr["headRefOid"],
            "opened": pr["createdAt"], "class": kind, "guarded": guarded, "automerge": automerge,
            "held": held, "key": key, "blockers": blockers}


def merged_since(repo, since):
    prs = gh_json("pr", "list", "-R", f"{OWNER}/{repo}", "--state", "merged", "--limit", "200", "--search",
                  f"head:renovate/ merged:>={since.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}",
                  "--json", "number,title,url,mergedAt,headRefName,isCrossRepository")
    return [p for p in prs if p["headRefName"].startswith("renovate/") and not p["isCrossRepository"]]


def not_prepared(app):
    """Why this guarded app can't be upgraded right now, or None."""
    r = subprocess.run([sys.executable, GUARD, "ready", app], capture_output=True, text=True)
    return f"{app}: {(r.stderr or r.stdout).strip() or 'no way back saved'}" if r.returncode else None


def open_prs(repo):
    prs = gh_json("pr", "list", "-R", f"{OWNER}/{repo}", "--state", "open", "--limit", "100", "--json",
                  "number,headRefName,isCrossRepository")
    return [(repo, p["number"]) for p in prs
            if p["headRefName"].startswith("renovate/") and not p["isCrossRepository"]]


def cmd_list():
    found = [pr for prs in each(open_prs, repos()) for pr in prs]
    print(json.dumps(each(lambda pr: evaluate(pr[0], load(*pr)), found), indent=2))


def cmd_merge(repo, number, sha):
    if repo not in repos():
        sys.exit(f"REFUSED: {repo} is not a repo Renovate scans")
    result = evaluate(repo, load(repo, number))
    blockers = result["blockers"]
    if result["sha"] != sha:
        blockers.append("the PR has changed since it was reviewed")
    if not blockers:
        blockers += filter(None, map(not_prepared, result["guarded"]))
    if blockers:
        sys.exit(f"REFUSED {repo}#{number}: " + "; ".join(blockers))
    gh("pr", "merge", str(number), "-R", f"{OWNER}/{repo}", "--squash", "--match-head-commit", sha)
    state = load(repo, number)["state"]
    if state != "MERGED":
        sys.exit(f"{repo}#{number} is {state} after the merge call")
    print(f"merged {repo}#{number}: {result['title']}")


def cmd_hold(repo, number, body_file):
    pr = load(repo, number)
    if repo not in repos() or not is_renovates(pr) or pr["state"] != "OPEN":
        sys.exit(f"REFUSED: {repo}#{number} is not an open Renovate PR")
    result = evaluate(repo, pr)
    slug = f"{OWNER}/{repo}"
    if result["automerge"]:
        gh("api", f"repos/{slug}/statuses/{result['sha']}", "-f", "state=failure", "-f", f"context={HOLD_STATUS}",
           "-f", "description=Held by the upgrade checker; see its comment")
    if result["held"]:
        print(f"{repo}#{number} already has a comment for this version")
        return
    gh("label", "create", HOLD_LABEL, "-R", slug, "--color", "d93f0b",
       "--description", "Reviewed by the upgrade checker and left for a human", check=False)
    gh("pr", "edit", str(number), "-R", slug, "--add-label", HOLD_LABEL)
    gh("pr", "comment", str(number), "-R", slug, "--body",
       Path(body_file).read_text().rstrip() + "\n\n" + MARKER.format(result["key"]))
    print(f"held {repo}#{number}: {result['title']}")


def changes(repo, number):
    """{file: (added lines, removed lines)}"""
    pages = gh_json("api", "--paginate", "--slurp", f"repos/{OWNER}/{repo}/pulls/{number}/files?per_page=100")
    return {f["filename"]: tuple(sorted(x[1:] for x in f.get("patch", "").splitlines() if x.startswith(sign))
                                 for sign in "+-") for page in pages for f in page}


def states(pr):
    return {c.get("name") or c.get("context"): c.get("conclusion") or c.get("state") or c.get("status")
            for c in pr["statusCheckRollup"]}


def green(pr, expected):
    """True if every check passed, `expected` ones included; False if one failed; None if some haven't finished."""
    found = states(pr)
    if any(s in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED") for s in found.values()):
        return False
    done = {name for name, s in found.items() if s in ("SUCCESS", "NEUTRAL", "SKIPPED")}
    return True if done and done >= {*found, *expected} else None


def cmd_revert(repo, number, body_file):
    slug, body = f"{OWNER}/{repo}", Path(body_file).read_text().rstrip()
    if repo not in repos():
        sys.exit(f"REFUSED: {repo} is not a repo Renovate scans")
    number = int(number)
    recent = {p["number"]: p for p in merged_since(repo, datetime.now(timezone.utc) - REVERT_WITHIN)}
    if number not in recent:
        sys.exit(f"REFUSED: {repo}#{number} is not a Renovate PR merged in the last {REVERT_WITHIN.days} days")
    title = f"Revert \"{recent[number]['title']}\""

    # First, so that the version is refused even if the rest of this fails.
    if number not in reverted_keys(repo).values():
        gh("label", "create", REVERTED_LABEL, "-R", slug, "--color", "b60205",
           "--description", "Merged, then undone by the upgrade checker", check=False)
        gh("pr", "comment", str(number), "-R", slug, "--body",
           body + "\n\n" + MARKER.format(read_diff(repo, number)[2]))
        gh("pr", "edit", str(number), "-R", slug, "--add-label", REVERTED_LABEL)

    out = gh("pr", "revert", str(number), "-R", slug, "--title", title, "--body", f"Reverts #{number}.\n\n{body}").stdout
    found = re.search(rf"github\.com/{re.escape(slug)}/pull/(\d+)", out)
    if not found:
        sys.exit(f"no revert PR in gh's answer: {out.strip()}")
    revert = int(found[1])
    was, now = changes(repo, number), changes(repo, revert)
    if now != {name: (removed, added) for name, (added, removed) in was.items()}:
        sys.exit(f"{repo}#{revert} is open but NOT merged: it isn't the exact opposite of #{number}")
    # The same checks the update had, bar the ones Renovate sets, so that one that hasn't started yet is waited for.
    expected = {name for name in states(load(repo, number)) if not name.startswith("renovate/")}
    end = time.time() + CHECKS_TIME
    while True:
        pr = load(repo, revert)
        passed = green(pr, expected)
        if passed or passed is False or time.time() > end:
            break
        time.sleep(15)
    if not passed or len(pr["commits"]) != 1 or pr["mergeable"] != "MERGEABLE":
        sys.exit(f"{pr['url']} is open but NOT merged: checks {'failed' if passed is False else 'not finished' if not passed else 'passed'},"
                 f" {len(pr['commits'])} commit(s), mergeable: {pr['mergeable']}")
    gh("pr", "merge", str(revert), "-R", slug, "--squash", "--match-head-commit", pr["headRefOid"])
    if load(repo, revert)["state"] != "MERGED":
        sys.exit(f"{pr['url']} isn't merged after the merge call")
    print(f"reverted {repo}#{number} with {pr['url']}")


def cmd_merged(hours="25"):
    since = datetime.now(timezone.utc) - timedelta(hours=float(hours))
    names = repos()
    out = [{"repo": r, **{k: p[k] for k in ("number", "title", "url", "mergedAt")}}
           for r, prs in zip(names, each(lambda r: merged_since(r, since), names))
           for p in prs if not OWN_IMAGE.match(p["title"])]
    print(json.dumps(out, indent=2))


def cmd_check(repo, number):
    problems, kind, key, guarded = read_diff(repo, number)
    print(json.dumps({"repo": repo, "number": number, "class": kind, "guarded": guarded, "key": key,
                      "problems": problems}))


if __name__ == "__main__":
    commands = {"list": cmd_list, "merge": cmd_merge, "hold": cmd_hold, "revert": cmd_revert,
                "merged": cmd_merged, "check": cmd_check}
    if len(sys.argv) < 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    try:
        commands[sys.argv[1]](*sys.argv[2:])
    except TypeError as e:
        sys.exit(f"{e}\n{__doc__}")
