"""Opens (or updates) a restock-radar pull request with a new end-to-end test fixture.

The CronJob's init container has already made the fixture from the newest
nightly backup (`restock-radar fixture make`), scrubbed of the subscribers'
data. This commits it to the fixture-refresh branch, on top of main, and keeps
one pull request open for it. Only the GitHub REST API: no git, no clone.

If the fixture is the same as main's, there is nothing to propose: an open
pull request from an earlier week is closed, and nothing else happens.

Env: GITHUB_TOKEN (a fine-grained token on the repo, Contents and Pull
requests read and write), FIXTURE (the file), REPO, BRANCH, BASE, PATH_IN_REPO,
AUTHOR_NAME, AUTHOR_EMAIL, DRY_RUN ("true": read and report, change nothing).
"""

import base64
import collections
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request

API = "https://api.github.com"
REPO = os.environ.get("REPO", "jakerobb/restock-radar")
BRANCH = os.environ.get("BRANCH", "fixture-refresh")
BASE = os.environ.get("BASE", "main")
PATH_IN_REPO = os.environ.get("PATH_IN_REPO", "e2e/fixture.sql")
FIXTURE = os.environ.get("FIXTURE", "/work/fixture.sql")
AUTHOR = {
    "name": os.environ.get("AUTHOR_NAME", "Jake Robb"),
    "email": os.environ.get("AUTHOR_EMAIL", "jakerobb@users.noreply.github.com"),
}
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
TOKEN = os.environ.get("GITHUB_TOKEN", "")


def api(method, path, body=None, ok404=False):
    """Calls the GitHub API and returns the decoded JSON (None for a 404 when ok404)."""
    req = urllib.request.Request(
        API + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {TOKEN}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "restock-radar-fixture-refresh",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            data = res.read()
    except urllib.error.HTTPError as e:
        if ok404 and e.code == 404:
            return None
        detail = e.read().decode(errors="replace")[:500]
        raise SystemExit(f"{method} {path}: HTTP {e.code}: {detail}") from None
    return json.loads(data) if data else None


def git_blob_sha(data):
    """The id git gives a file with these contents, to compare with main's without downloading it."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def row_counts(sql):
    """Rows per table in a fixture: it has one INSERT a line."""
    counts = collections.Counter()
    for m in re.finditer(r'^INSERT INTO "?([A-Za-z0-9_]+)"? VALUES', sql, re.MULTILINE):
        counts[m.group(1)] += 1
    return counts


def source_backup(sql):
    """The backup the fixture was made from, as its first line names it."""
    m = re.search(r"made by `restock-radar fixture make` from (\S+?)\.?$", sql.split("\n", 1)[0])
    return m.group(1) if m else "the newest backup"


def changes_table(old, new):
    """A Markdown table of the tables whose row counts differ."""
    rows = []
    for table in sorted(set(old) | set(new)):
        a, b = old.get(table, 0), new.get(table, 0)
        if a != b:
            rows.append(f"| `{table}` | {a:,} | {b:,} | {b - a:+,} |")
    if not rows:
        return "Every table has as many rows as before; only values changed."
    return "\n".join(["| Table | Rows in main | Rows now | Change |", "|---|---:|---:|---:|", *rows])


def open_pull():
    owner = REPO.split("/")[0]
    pulls = api("GET", f"/repos/{REPO}/pulls?state=open&base={BASE}&head={owner}:{BRANCH}")
    return pulls[0] if pulls else None


def main():
    if not TOKEN and not DRY_RUN:
        raise SystemExit("GITHUB_TOKEN is not set")
    with open(FIXTURE, "rb") as f:
        data = f.read()
    text = data.decode()
    backup = source_backup(text)
    print(f"fixture made from {backup}: {len(data):,} bytes")

    base_sha = api("GET", f"/repos/{REPO}/git/ref/heads/{BASE}")["object"]["sha"]
    base_tree = api("GET", f"/repos/{REPO}/git/commits/{base_sha}")["tree"]["sha"]
    current = api("GET", f"/repos/{REPO}/contents/{PATH_IN_REPO}?ref={base_sha}", ok404=True)
    current_sha = current["sha"] if current else None

    pull = open_pull()
    if current_sha == git_blob_sha(data):
        print(f"{PATH_IN_REPO} on {BASE} is already this fixture; nothing to propose")
        if pull and not DRY_RUN:
            api(
                "POST",
                f"/repos/{REPO}/issues/{pull['number']}/comments",
                {"body": f"Closing: {BASE} already has the fixture made from `{backup}`."},
            )
            api("PATCH", f"/repos/{REPO}/pulls/{pull['number']}", {"state": "closed"})
            print(f"closed #{pull['number']}")
        return

    old_counts = collections.Counter()
    if current_sha:
        blob = api("GET", f"/repos/{REPO}/git/blobs/{current_sha}")
        old_counts = row_counts(base64.b64decode(blob["content"]).decode())
    changes = changes_table(old_counts, row_counts(text))
    title = f"Refresh the end-to-end test fixture from {backup}"
    body = f"""Made by the homelab's weekly `restock-radar-fixture` CronJob from `{backup}`, the newest nightly backup, with `restock-radar fixture make`: the `us` and `uk` regions, no subscriber data, editors' names replaced. See e2e/README.md.

If the `e2e` check passes, merging this makes it every pull request's fixture. If it fails, the new data has a shape the code or a test doesn't handle: worth fixing either way.

{changes}

Next week's run replaces this commit if it's still open, and closes the pull request if `{BASE}` already has the same fixture."""

    if DRY_RUN:
        print(f"DRY_RUN: would commit {PATH_IN_REPO} to {BRANCH} and {'update #' + str(pull['number']) if pull else 'open a pull request'}:")
        print(title)
        print(body)
        return

    blob_sha = api(
        "POST",
        f"/repos/{REPO}/git/blobs",
        {"content": base64.b64encode(data).decode(), "encoding": "base64"},
    )["sha"]
    tree_sha = api(
        "POST",
        f"/repos/{REPO}/git/trees",
        {"base_tree": base_tree, "tree": [{"path": PATH_IN_REPO, "mode": "100644", "type": "blob", "sha": blob_sha}]},
    )["sha"]
    commit_sha = api(
        "POST",
        f"/repos/{REPO}/git/commits",
        {"message": title, "tree": tree_sha, "parents": [base_sha], "author": AUTHOR},
    )["sha"]

    if api("GET", f"/repos/{REPO}/git/ref/heads/{BRANCH}", ok404=True):
        api("PATCH", f"/repos/{REPO}/git/refs/heads/{BRANCH}", {"sha": commit_sha, "force": True})
    else:
        api("POST", f"/repos/{REPO}/git/refs", {"ref": f"refs/heads/{BRANCH}", "sha": commit_sha})
    print(f"{BRANCH} is now {commit_sha[:12]}, on {BASE} {base_sha[:12]}")

    if pull:
        api("PATCH", f"/repos/{REPO}/pulls/{pull['number']}", {"title": title, "body": body})
        print(f"updated {pull['html_url']}")
    else:
        created = api("POST", f"/repos/{REPO}/pulls", {"title": title, "head": BRANCH, "base": BASE, "body": body})
        print(f"opened {created['html_url']}")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0):
            print(e.code, file=sys.stderr)
            sys.exit(1)
