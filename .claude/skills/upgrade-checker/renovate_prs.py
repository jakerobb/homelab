#!/usr/bin/env python3
"""List, merge and hold Renovate PRs for the upgrade-checker skill.

The skill decides whether an update is wise. This script decides whether it is
*allowed*: the rules that must not depend on judgment, or on anything a release
note says, live here and are re-checked at the moment of merging. The policy and
the reasons are in argocd/README.md's Renovate section.

    renovate_prs.py list                          # open PRs, as JSON
    renovate_prs.py merge REPO NUMBER SHA [--fixes WHAT]
                                                  # squash-merge the reviewed commit;
                                                  # --fixes: it should repair WHAT, which is
                                                  # broken now, so don't wait for a weekday
    renovate_prs.py hold REPO NUMBER BODY_FILE    # `hold` label plus one comment, and a failing
                                                  # status if Renovate would merge it by itself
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
import urllib.parse
import urllib.request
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

# Generated files: their content follows from the manifest next to them.
LOCK_FILES = ("package-lock.json", "go.mod", "go.sum", ".terraform.lock.hcl")

# The `minimumReleaseAge` in every repo's renovate.json.
MIN_AGE = timedelta(days=3)

# homelab only. These need a way back saved first, which guarded_upgrade.py does (and it
# syncs Cilium and ArgoCD, which don't sync by themselves).
GUARDED = {
    "cilium": re.compile(r"^(argocd/apps|talos)/cilium/"),
    "argocd": re.compile(r"^argocd/(apps/argocd|install)/"),
    "matter-server": re.compile(r"^(argocd/apps|manifests)/matter-server/"),
}
# homelab only. Weekdays, one a day between these and the guarded ones. An attended update
# (the house, DNS, alert delivery) may skip that to repair something broken. Storage never
# may: a bad storage update can turn an outage into data loss. Nor may a guarded one: its
# checks only mean something if everything was healthy before.
ATTENDED = re.compile(
    r"^(argocd/apps|manifests|docker-compose)/"
    r"(homeassistant|zwave-js-ui|zigbee2mqtt|mosquitto|unbound|external-dns|ntfy|ntfy-alertmanager)/"
)
STORAGE = re.compile(
    r"^(argocd/apps|manifests)/(democratic-csi|democratic-csi-nfs|local-path-provisioner|external-snapshotter)/"
)
OWN_IMAGE = re.compile(rf"^Update docker\.io/{OWNER}/")  # our own deploys, not upgrades
ONE_A_DAY = ("guarded", "storage", "attended")  # strictest first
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
    kind = next((k for k in ONE_A_DAY if k in kinds), "normal")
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


def npm_versions(lock_text):
    """The (name, version) pairs a package-lock.json installs. Links and packages bundled inside another have no
    release of their own."""
    return {(p.get("name") or path.rsplit("node_modules/", 1)[-1], p["version"])
            for path, p in json.loads(lock_text)["packages"].items()
            if "node_modules/" in path and "version" in p and not p.get("link") and not p.get("inBundle")}


def published(package):
    """When this (name, version) was released on npm, or None if npm doesn't say."""
    name, version = package
    url = "https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                when = json.load(response).get("time", {}).get(version)
            return when and datetime.fromisoformat(when.replace("Z", "+00:00"))
        except (OSError, ValueError):
            time.sleep(2 * attempt)
    return None


def too_new(old_lock, new_lock, now=None):
    """The npm versions new_lock adds that are under MIN_AGE old, or whose age can't be found out."""
    cutoff = (now or datetime.now(timezone.utc)) - MIN_AGE
    added = sorted(npm_versions(new_lock) - npm_versions(old_lock))
    return [f"{name}@{version}" for (name, version), when in zip(added, each(published, added))
            if when is None or when > cutoff]


def version_key(version):
    """Sorts versions in semver order."""
    core, _, pre = version.split("+")[0].partition("-")
    return ([int(x) for x in core.split(".")], not pre,
            [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split(".")])


def highest(packages):
    """{name: {major: highest version}}"""
    names = {}
    for name, version in packages:
        if re.match(r"\d+\.\d+\.\d+", version):
            majors = names.setdefault(name, {})
            major = version.split(".")[0]
            majors[major] = max(majors.get(major, version), version, key=version_key)
    return names


def downgrades(old_lock, new_lock):
    """The packages new_lock moves to an older version. The same rules as check-release-age.mjs: compare the
    highest version of each major; a major that disappears only counts if an older major replaces it."""
    found, now = [], highest(npm_versions(new_lock))
    for name, was in sorted(highest(npm_versions(old_lock)).items()):
        if name not in now:
            continue
        pairs = [(version, now[name][major]) for major, version in was.items() if major in now[name]]
        old_top, new_top = (max(x.values(), key=version_key) for x in (was, now[name]))
        if new_top.split(".")[0] not in was:
            pairs.append((old_top, new_top))
        found += [f"{name} {a} -> {b}" for a, b in pairs if version_key(b) < version_key(a)]
    return found


def lock_file_problems(repo, pr):
    """Renovate gives npm the release-age cutoff, but drops it when a version we already have is
    newer than that, and when it doesn't, a rebuild can go back to older versions. So look at what
    actually ended up in the lock files. Security fixes don't wait."""
    if pr["headRefName"].endswith("-vulnerability"):
        return []
    def lock(path, ref):
        return gh("api", "-H", "Accept: application/vnd.github.raw+json",
                  f"repos/{OWNER}/{repo}/contents/{path}?ref={ref}").stdout
    pages = gh_json("api", "--paginate", "--slurp", f"repos/{OWNER}/{repo}/pulls/{pr['number']}/files?per_page=100")
    problems = []
    for f in (f for page in pages for f in page):
        path = f["filename"]
        if path.rsplit("/", 1)[-1] == "package-lock.json" and f["status"] == "modified":
            old_lock, new_lock = lock(path, "main"), lock(path, pr["headRefOid"])
            down = downgrades(old_lock, new_lock)
            if down:
                problems.append(f"{path} has npm versions going down: {', '.join(down)}")
            new = too_new(old_lock, new_lock)
            if new:
                problems.append(f"{path} has npm versions under {MIN_AGE.days} days old: {', '.join(new)}")
    return problems


def is_renovates(pr):
    # Renovate uses the owner's token, so the author alone proves nothing, and a
    # fork can name its branch anything. A branch in the repo itself can't be faked.
    return (pr["author"]["login"] == OWNER and not pr["isCrossRepository"]
            and pr["headRefName"].startswith("renovate/") and pr["baseRefName"] == "main")


def evaluate(repo, pr):
    blockers, kind, key, guarded = read_diff(repo, pr["number"])
    blockers += lock_file_problems(repo, pr)
    labels = {x["name"] for x in pr["labels"]}
    if not is_renovates(pr):
        blockers.append("not a Renovate branch of this repo")
    if pr["state"] != "OPEN" or pr["isDraft"]:
        blockers.append("not open")
    if len(pr["commits"]) != 1:
        blockers.append("has commits besides Renovate's own")
    if pr["mergeable"] != "MERGEABLE":
        blockers.append(f"mergeable: {pr['mergeable']}")
    checks = {c.get("name") or c.get("context"): c.get("conclusion") or c.get("state") or c.get("status")
              for c in pr["statusCheckRollup"]}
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


def timing_refusal(kind, fixes, now=None):
    """Why an update of this class can't merge right now, or None."""
    if kind not in ONE_A_DAY or (fixes and kind == "attended"):
        return None
    now = now or datetime.now().astimezone()
    if now.weekday() > 4:
        return f"{kind} updates merge on weekdays only"
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    for p in merged_since("homelab", midnight):
        if read_diff("homelab", p["number"])[1] in ONE_A_DAY:
            return f"a guarded, attended or storage update already merged today (#{p['number']})"
    return None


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


def cmd_merge(repo, number, sha, flag=None, fixes=None):
    if (flag, bool(fixes)) not in ((None, False), ("--fixes", True)):
        sys.exit(__doc__)
    if repo not in repos():
        sys.exit(f"REFUSED: {repo} is not a repo Renovate scans")
    result = evaluate(repo, load(repo, number))
    blockers = result["blockers"]
    if result["sha"] != sha:
        blockers.append("the PR has changed since it was reviewed")
    if not blockers:
        blockers += filter(None, [timing_refusal(result["class"], fixes), *map(not_prepared, result["guarded"])])
    if blockers:
        sys.exit(f"REFUSED {repo}#{number}: " + "; ".join(blockers))
    gh("pr", "merge", str(number), "-R", f"{OWNER}/{repo}", "--squash", "--match-head-commit", sha)
    state = load(repo, number)["state"]
    if state != "MERGED":
        sys.exit(f"{repo}#{number} is {state} after the merge call")
    print(f"merged {repo}#{number}: {result['title']}" + (f" (to fix: {fixes})" if fixes else ""))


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
    commands = {"list": cmd_list, "merge": cmd_merge, "hold": cmd_hold, "merged": cmd_merged, "check": cmd_check}
    if len(sys.argv) < 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    try:
        commands[sys.argv[1]](*sys.argv[2:])
    except TypeError as e:
        sys.exit(f"{e}\n{__doc__}")
