# Restock Radar test fixture refresh

Once a week a CronJob makes
[restock-radar](https://github.com/jakerobb/restock-radar)'s end-to-end test
fixture (`e2e/fixture.sql`) from the newest nightly backup and proposes it as a
pull request from the `fixture-refresh` branch. That pull request's `e2e` check
says whether the code copes with the newest data. If the required checks pass it
[merges itself](#merging), and is then every pull request's fixture.
restock-radar's
[`e2e/README.md`](https://github.com/jakerobb/restock-radar/blob/main/e2e/README.md)
describes the fixture and the tests.

## Pieces

| | |
|---|---|
| [`argocd/apps/restock-radar-fixture/application.yaml`](../argocd/apps/restock-radar-fixture/application.yaml) | The Application. |
| [`manifests/restock-radar-fixture/cronjob.yaml`](../manifests/restock-radar-fixture/cronjob.yaml) | Mondays at 5am. An init container runs restock-radar's own image, `fixture make --out /work/fixture.sql /backups` (the newest backup); then [`refresh.py`](../manifests/restock-radar-fixture/refresh.py) commits it and opens or updates the pull request. |
| [`manifests/restock-radar-fixture/prod-db-volume.yaml`](../manifests/restock-radar-fixture/prod-db-volume.yaml) | Read-only access to the backups share: a static PV of its own, as the previews have. |
| [`manifests/restock-radar-fixture/networkpolicy.yaml`](../manifests/restock-radar-fixture/networkpolicy.yaml) | No ingress; egress to `api.github.com` only. |
| [`manifests/external-secrets-config/restock-radar-fixture.yaml`](../manifests/external-secrets-config/restock-radar-fixture.yaml) | The GitHub token. |

## Why here, and not a scheduled workflow

The backups hold the public subscribers' push addresses and keys, which
`fixture make` leaves out. Whatever does the scrubbing has to read the
unscrubbed backup, so it must not be something a pull request can control.
restock-radar is public, and its workflows run on the ARC runners in this
cluster. A runner with the backups mounted could be picked by any pull request
that names its label in a workflow, and a personal account has no runner
groups to stop that. Here, the scrubbing runs from the released image, and the
pod can reach nothing but GitHub's API.

Within the pod, the two steps are kept apart. The init container reads the
backup and has no token; the container with the token never mounts the
backups, only the scrubbed fixture.

The token is a fine-grained PAT, not an Actions token: GitHub runs no
workflows on a pull request an Actions token opened, and the `e2e` check is
the point.

## What a run does

- If the fixture is the same as `main`'s, it proposes nothing, and closes an
  earlier week's pull request if one is still open.
- Otherwise it commits the fixture to `fixture-refresh` and opens a pull
  request, or adds to the open one and updates its description. The
  description lists the tables whose row counts differ from `main`'s.

It uses GitHub's API only, so the pod needs no `git` and no clone. The
commit is made with GraphQL's `createCommitOnBranch`, which GitHub signs:
`main`'s ruleset blocks merging a pull request with unverified commits, and
commits made with the REST git API (blobs, trees, commits) aren't signed.
That mutation commits on top of the branch's head. With the pull request
still open, the new commit goes on top of last week's (CI tests the pull
request merged into `main`); with none open, the branch starts again from
`main`. Resetting the branch of an open pull request to `main` would make
GitHub close it. Commits are authored as the token's owner.
restock-radar's preview workflow skips the `fixture-refresh` branch.

## Merging

The job turns on GitHub's auto-merge for the pull request, so GitHub squashes and
merges it once `main`'s required checks pass, a few minutes after the job. If one
fails it stays open: the new data has a shape the code or a test doesn't handle.
Next week's run adds newer data to it.

It is left for you to merge when a table of 20 rows or more has lost over half of
them, since the tests may pass with data missing. The description says which
table.

Merging deploys nothing: restock-radar's `docker-publish.yml` ignores changes to
`e2e/`, which isn't in the image.

## Setup (once)

1. Create a fine-grained GitHub PAT on `jakerobb/restock-radar` only, with
   "Contents: Read and write" and "Pull requests: Read and write" (auto-merge
   needs both), and store it in 1Password's `homelab-k8s` vault as a Secure
   Note titled `restock-radar-fixture-github`, concealed field `token`.
2. restock-radar's settings must have "Allow auto-merge" on.
3. The image must have `fixture make --out` taking a backups directory. The
   CronJob's image is the same pin as `manifests/restock-radar/deployment.yaml`,
   which Renovate bumps together.

## Running it now

```bash
kubectl -n restock-radar-fixture create job --from=cronjob/restock-radar-fixture fixture-manual
kubectl -n restock-radar-fixture logs -f job/fixture-manual -c make
kubectl -n restock-radar-fixture logs -f job/fixture-manual -c refresh
kubectl -n restock-radar-fixture delete job fixture-manual
```

To see what it would propose without changing anything, set `DRY_RUN` to
`"true"` in the CronJob first (ArgoCD's self-heal puts it back on the next
sync, so pause auto-sync for the Application while you do).

## Alerts

A failed run fails its Job (`KubeJobFailed`). `CronJobNoRecentSuccessWeekly`
([`manifests/deploy-alerts/workload-rules.yaml`](../manifests/deploy-alerts/workload-rules.yaml))
fires when there's been no success for 8 days; the daily rule leaves this job
out.

## Troubleshooting

- **`make` fails with "no config found":** the image predates the `fixture`
  subcommand. Wait for Renovate's next restock-radar bump.
- **`make` fails with "tables not in fixtureTables":** restock-radar added a
  table without saying whether its rows may be published. Fix it there
  (`src/cmd/fixture.go`); the next release fixes the job.
- **`refresh` fails with HTTP 401 or 403:** the token expired or lacks a
  permission above. Replace it in 1Password; ESO picks it up within a day, or
  sooner with `kubectl -n restock-radar-fixture annotate externalsecret
  restock-radar-fixture-github force-sync=$(date +%s) --overwrite`.
- **`refresh` fails with "GraphQL:" after opening the pull request:** GitHub
  refused to turn on auto-merge. Merge the pull request by hand, and check the
  token's permissions and the repo's "Allow auto-merge" setting.
- **Can't reach GitHub:** `hubble observe -n restock-radar-fixture --verdict
  DROPPED`. GitHub's API must still be `api.github.com`.
- **The backups path:** if the `restock-radar-backups` PVC is ever recreated,
  update `prod-db-volume.yaml`'s NFS path here as well as the previews'.
