#!/usr/bin/env python3
"""Sends a reminder when something has been on beta for a day without being promoted.

It covers jakerobb.dev and the two apps it loads (car-calculators and
network-designer). Each has its own repo, where a push to main goes to beta
(publish.yml) and a workflow run by hand puts it on jakerobb.dev (promote.yml).

Per run (daily), for each one:
- Read version.json on beta and live. If they're from the same commit, there's
  nothing to promote.
- For the apps, compare remote.js too. It names every other file by its hash, so
  if it's the same on both, so is the app, and there's nothing to promote.
- Ask GitHub for the Publish runs since the live version. Each is a change that's
  waiting, from when it was published or from the last promotion, whichever is
  later. So a new change doesn't restart the clock for older ones, and a
  promotion (or a rollback) does.
- Notify if a change has waited WAIT_HOURS. Renovate's updates to the site wait
  RENOVATE_WAIT_DAYS, because there's no telling if they change anything on it.

It keeps no state, so it repeats each day until you promote. Stdlib only. See
manifests/promote-reminder/README.md.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

WAIT = timedelta(hours=float(os.environ.get("WAIT_HOURS", "24")))
RENOVATE_WAIT = timedelta(days=float(os.environ.get("RENOVATE_WAIT_DAYS", "7")))
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
NTFY_URL = os.environ["NTFY_URL"]
# The beta site's Service, because Authelia is in front of its public hostname.
SITE_BETA_URL = os.environ["SITE_BETA_URL"]

OWNER = "jakerobb"
SITE = "jakerobb-dev"
APPS_URL = "https://apps.jakerobb.dev"
# The site comes last, since its message depends on what's waiting in the apps.
TARGETS = {
    "car-calculators": (f"{APPS_URL}/car-calculators/beta", f"{APPS_URL}/car-calculators/live"),
    "network-designer": (f"{APPS_URL}/network-designer/beta", f"{APPS_URL}/network-designer/live"),
    SITE: (SITE_BETA_URL, "https://jakerobb.dev"),
}

NOW = datetime.now(timezone.utc)


def fetch(url):
    """Returns (body, headers). Tries three times, unless the answer is a 4xx."""
    request = urllib.request.Request(url, headers={"User-Agent": "promote-reminder"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read(), response.headers
        except OSError as e:  # includes HTTPError, URLError and timeouts
            if attempt == 2 or (isinstance(e, urllib.error.HTTPError) and e.code < 500):
                raise RuntimeError(f"{url}: {e}") from e
            time.sleep(5 * (attempt + 1))


def github(repo, path):
    return json.loads(fetch(f"https://api.github.com/repos/{OWNER}/{repo}/{path}")[0])


def is_renovate(repo, commit):
    """Whether a commit on main came from one of Renovate's PRs. They have my name on them, so go by the branch."""
    return any(pr["head"]["ref"].startswith("renovate/") for pr in github(repo, f"commits/{commit}/pulls"))


def parse_version(version):
    return datetime.strptime(version, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)


def waiting_runs(runs, beta, live):
    """The Publish runs after the one that built the live version, up to the one on beta, oldest first."""
    runs = sorted(runs, key=lambda run: run["run_number"])
    for run in runs:
        run["published"] = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))

    def build_of(channel):
        # A commit can be published twice. A version is stamped during its run, so it's the last to start before that.
        stamped = parse_version(channel["version"])
        found = [r for r in runs if r["head_sha"] == channel["commit"] and r["published"] <= stamped]
        return found[-1]["run_number"] if found else None

    live_run, beta_run = build_of(live), build_of(beta)
    waiting = []
    for run in runs:
        # If the live version is too old to be listed, go by time.
        after_live = run["run_number"] > live_run if live_run else run["published"] > parse_version(live["version"])
        # The beta site can be behind its repo, until Renovate's PR for it in homelab is merged.
        on_beta = beta_run is None or run["run_number"] <= beta_run
        if after_live and on_beta and run["head_sha"] != live["commit"]:
            waiting.append(run)
    return waiting


def is_due(repo, waiting, promoted):
    """Whether any of the changes has waited long enough."""
    def waited(run):
        return NOW - max(run["published"], promoted)

    old = [run for run in waiting if waited(run) >= WAIT]
    if not old:
        return False
    if waited(old[0]) >= RENOVATE_WAIT or any(not is_renovate(repo, run["head_sha"]) for run in old):
        return True
    # Only Renovate's updates have waited a day. That's enough for an app, whose remote.js shows that they changed it,
    # unless there's a newer change of mine: that may be what changed it, and it hasn't waited a day yet.
    newer = waiting[len(old):]
    return repo != SITE and all(is_renovate(repo, run["head_sha"]) for run in newer)


def check(repo):
    """Returns (beta version, waiting runs, whether to notify), or None if there's nothing to promote."""
    beta_url, live_url = TARGETS[repo]
    beta = json.loads(fetch(f"{beta_url}/version.json")[0])
    body, headers = fetch(f"{live_url}/version.json")
    live = json.loads(body)
    # version.json is written by each promotion, so its date is when that was.
    promoted = parsedate_to_datetime(headers["Last-Modified"])
    print(f"{repo}: beta {beta['version']} ({beta['commit'][:7]}), live {live['version']} ({live['commit'][:7]}), "
          f"promoted {promoted:%Y-%m-%d %H:%M} UTC")

    if beta["commit"] == live["commit"]:
        print("  same commit")
        return None
    if repo != SITE and fetch(f"{beta_url}/remote.js")[0] == fetch(f"{live_url}/remote.js")[0]:
        print("  different commits, but the same app")
        return None

    runs = github(repo, "actions/workflows/publish.yml/runs?branch=main&status=success&per_page=100")["workflow_runs"]
    waiting = waiting_runs(runs, beta, live)
    if not waiting:  # for example, after a new version was promoted and then beta was put back to an old one
        print("  nothing newer than the live version")
        return None
    due = is_due(repo, waiting, promoted)
    for run in waiting:
        print(f"  waiting: {run['display_title']} (published {run['published']:%Y-%m-%d %H:%M} UTC)")
    print("  due" if due else "  not due yet")
    return beta["version"], waiting, due


def message(repo, version, waiting, apps_waiting):
    lines = [f"Waiting since {waiting[0]['published'].astimezone():%A, %B %-d}:"]
    # The newest are the ones left out, but ntfy turns a message over 4 KB into an attachment.
    lines += [f"- {run['display_title'][:150]}" for run in waiting[:10]]
    if len(waiting) > 10:
        lines.append(f"- and {len(waiting) - 10} more")
    lines += ["", f"Version to promote: {version}"]
    if repo == SITE and apps_waiting:
        lines += ["", f"Also waiting: {' and '.join(apps_waiting)}. If the site's changes need it, promote it first."]
    return "\n".join(lines)


def notify(repo, body):
    if DRY_RUN:
        print(f"  [dry run] would notify: {repo} is waiting on beta\n{body}")
        return
    request = urllib.request.Request(
        NTFY_URL,
        data=body.encode(),
        method="POST",
        headers={
            "Title": f"{repo} is waiting on beta",
            "Tags": "hourglass",
            "Click": f"https://github.com/{OWNER}/{repo}/actions/workflows/promote.yml",
        },
    )
    urllib.request.urlopen(request, timeout=15).close()


def main():
    failed = False
    apps_waiting = []
    for repo in TARGETS:
        # One that can't be checked shouldn't stop the others.
        try:
            result = check(repo)
            if result is None:
                continue
            version, waiting, due = result
            if repo != SITE:
                apps_waiting.append(repo)
            if due:
                notify(repo, message(repo, version, waiting, apps_waiting))
        except Exception as e:
            print(f"{repo}: {type(e).__name__}: {e}", file=sys.stderr)
            failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
