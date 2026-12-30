"""Opens (or updates) a restock-radar pull request with a new end-to-end test fixture.

The CronJob's init container has already made the fixture from the newest
nightly backup (`restock-radar fixture make`), scrubbed of the subscribers'
data. This commits it to the fixture-refresh branch, on top of main, and keeps
one pull request open for it, which GitHub merges once its required checks pass
(auto-merge). Only GitHub's API: no git, no clone.

When a table has lost more than half its rows, the pull request is left for a
person to merge: the tests may not notice that data is missing.

If the fixture is the same as main's, there is nothing to propose: an open
pull request from an earlier week is closed, and nothing else happens.

The commit is made with GraphQL's createCommitOnBranch, which GitHub signs (the
repo requires verified commits), authored as the token's owner.

Env: GITHUB_TOKEN (a fine-grained token on the repo, Contents and Pull
requests read and write), FIXTURE (the file), REPO, BRANCH, BASE, PATH_IN_REPO,
DRY_RUN ("true": read and report, change nothing).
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
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
# A table smaller than this can lose half its rows without it meaning anything.
MIN_ROWS = 20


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


def graphql(query, variables):
    """Runs a GitHub GraphQL query or mutation and returns its data."""
    res = api("POST", "/graphql", {"query": query, "variables": variables})
    if res.get("errors"):
        raise SystemExit(f"GraphQL: {json.dumps(res['errors'])[:500]}")
    return res["data"]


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


def emptied(old, new):
    """The tables of any size that have lost more than half their rows."""
    return sorted(t for t, n in old.items() if n >= MIN_ROWS and new.get(t, 0) < n / 2)


def set_auto_merge(pull, wanted):
    """Has GitHub merge the pull request when its required checks pass, or stops it from doing so."""
    if bool(pull.get("auto_merge")) == wanted:
        return
    if wanted:
        graphql(
            """mutation($id: ID!) {
              enablePullRequestAutoMerge(input: {pullRequestId: $id, mergeMethod: SQUASH}) { clientMutationId }
            }""",
            {"id": pull["node_id"]},
        )
    else:
        graphql(
            """mutation($id: ID!) {
              disablePullRequestAutoMerge(input: {pullRequestId: $id}) { clientMutationId }
            }""",
            {"id": pull["node_id"]},
        )
    print(f"auto-merge is {'on' if wanted else 'off'} for #{pull['number']}")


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
    new_counts = row_counts(text)
    changes = changes_table(old_counts, new_counts)
    lost = emptied(old_counts, new_counts)
    if lost:
        merging = f"**Not merging itself:** {', '.join(f'`{t}`' for t in lost)} lost more than half {'its' if len(lost) == 1 else 'their'} rows. If that's right, merge it by hand once the checks pass."
    else:
        merging = "It merges itself once the required checks pass, and is then every pull request's fixture."
    title = f"Refresh the end-to-end test fixture from {backup}"
    body = f"""Made by the homelab's weekly `restock-radar-fixture` CronJob from `{backup}`, the newest nightly backup, with `restock-radar fixture make`: the `us` and `uk` regions, no subscriber data, editors' names replaced. See e2e/README.md.

{merging} If the `e2e` check fails, the new data has a shape the code or a test doesn't handle: worth fixing either way.

{changes}

If this is still open next week, that run adds a commit with the newer fixture, or closes this if `{BASE}` already has the same fixture."""

    if DRY_RUN:
        print(f"DRY_RUN: would commit {PATH_IN_REPO} to {BRANCH} and {'update #' + str(pull['number']) if pull else 'open a pull request'}:")
        print(title)
        print(body)
        print(f"DRY_RUN: would turn auto-merge {'off' if lost else 'on'}")
        return

    # The commit has to be signed: main's ruleset blocks merging a pull request
    # with unverified commits. GitHub signs commits that GraphQL's
    # createCommitOnBranch makes, but not ones made with the REST git API. It
    # commits on top of the branch's head. With a pull request open, that's its
    # last commit (CI tests the pull request merged into main, so the branch
    # needn't follow main). Without one, the branch starts again from main: an
    # open pull request whose branch matched main would be closed by GitHub.
    ref = api("GET", f"/repos/{REPO}/git/ref/heads/{BRANCH}", ok404=True)
    if pull and ref:
        head_sha = ref["object"]["sha"]
        on_branch = api("GET", f"/repos/{REPO}/contents/{PATH_IN_REPO}?ref={head_sha}", ok404=True)
        if on_branch and on_branch["sha"] == git_blob_sha(data):
            api("PATCH", f"/repos/{REPO}/pulls/{pull['number']}", {"title": title, "body": body})
            print(f"{pull['html_url']} already has this fixture; updated its description")
            set_auto_merge(pull, not lost)
            return
    else:
        head_sha = base_sha
        if ref:
            api("PATCH", f"/repos/{REPO}/git/refs/heads/{BRANCH}", {"sha": base_sha, "force": True})
        else:
            api("POST", f"/repos/{REPO}/git/refs", {"ref": f"refs/heads/{BRANCH}", "sha": base_sha})
    result = graphql(
        """mutation($input: CreateCommitOnBranchInput!) {
          createCommitOnBranch(input: $input) { commit { oid signature { isValid } } }
        }""",
        {
            "input": {
                "branch": {"repositoryNameWithOwner": REPO, "branchName": BRANCH},
                "expectedHeadOid": head_sha,
                "message": {"headline": title},
                "fileChanges": {"additions": [{"path": PATH_IN_REPO, "contents": base64.b64encode(data).decode()}]},
            }
        },
    )
    commit = result["createCommitOnBranch"]["commit"]
    commit_sha = commit["oid"]
    if not (commit.get("signature") or {}).get("isValid"):
        print(f"warning: GitHub didn't sign {commit_sha[:12]}; the pull request can't be merged", file=sys.stderr)
    print(f"{BRANCH} is now {commit_sha[:12]}, on {head_sha[:12]} ({BASE} is {base_sha[:12]})")

    if pull:
        api("PATCH", f"/repos/{REPO}/pulls/{pull['number']}", {"title": title, "body": body})
        print(f"updated {pull['html_url']}")
    else:
        created = api("POST", f"/repos/{REPO}/pulls", {"title": title, "head": BRANCH, "base": BASE, "body": body})
        print(f"opened {created['html_url']}")
        pull = created
    # Last, so that if GitHub refuses, the pull request is there to merge by hand and the Job's failure says so.
    set_auto_merge(pull, not lost)


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0):
            print(e.code, file=sys.stderr)
            sys.exit(1)
