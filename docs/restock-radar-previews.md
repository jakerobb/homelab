# Restock Radar PR previews

Each open [restock-radar](https://github.com/jakerobb/restock-radar) pull
request labelled `preview` runs on the cluster as an offline copy of the app,
at `pr<N>-restock-radar.jakerobb.org` (the web UI and API) and
`pr<N>-restock-radar-dev.jakerobb.org` (the public site), both behind
Authelia. restock-radar's
[`docs/pr-previews.md`](https://github.com/jakerobb/restock-radar/blob/main/docs/pr-previews.md)
describes it from the app's side: its `preview.yml` workflow builds each
push's image and labels and comments on the PR.

## Pieces

| | |
|---|---|
| [`argocd/apps/restock-radar-preview/applicationset.yaml`](../argocd/apps/restock-radar-preview/applicationset.yaml) | Pull Request generator: one Application per labelled PR, polling GitHub every minute. Deleting a PR's Application (it closed, or lost the label) removes its preview. |
| [`manifests/restock-radar-preview/app/`](../manifests/restock-radar-preview/app/) | One preview, which the ApplicationSet prefixes with `pr<N>-` and gives the PR's image and hostnames. |
| [`manifests/restock-radar-preview/shared/`](../manifests/restock-radar-preview/shared/) | The `restock-radar-preview` namespace, its network policy, and the backups volume; the `restock-radar-preview` Application. |
| [`manifests/external-secrets-config/restock-radar-preview.yaml`](../manifests/external-secrets-config/restock-radar-preview.yaml) | The ApplicationSet's GitHub token. |

All previews share the one namespace, so it needs one Authelia
ReferenceGrant entry, one network policy and one backups PVC. Authelia's
access control has one `domain_regex` rule for all their hostnames
(`argocd/apps/authelia/application.yaml`); without it, its default policy
denies them with a 403.

## Safety

- **No egress.** The namespace's network policy allows the pods no outbound
  connections, not even DNS, so a preview can't poll the UniFi store, publish
  to R2, or send web push or ntfy, whatever the PR's code does. The app's
  `offline: true` keeps it from trying.
- **No secrets.** Previews get none of restock-radar's (R2, push, VAPID).
- **Read-only backups.** The backups share is mounted read-only through a
  static PV of its own (Retain). Each pod copies the newest backup into an
  emptyDir.
- **Behind Authelia**, like production: a preview has the whole database.

## End-to-end tests

restock-radar's CI runs its Playwright suite against each labelled PR's
preview (restock-radar's `e2e/README.md`), from its in-cluster runners, since
the previews' hostnames resolve to the Gateway's LAN address. Two pieces here
let it in:

- **Network:** the runner pods get one more policy,
  [`manifests/arc-runners-restock-radar/networkpolicy.yaml`](../manifests/arc-runners-restock-radar/networkpolicy.yaml),
  allowing the Gateway. The previews' own policy still takes connections
  from the Gateway only, so the runners can't skip Authelia.
- **Authelia:** a `preview-e2e` user, whose password CI sends as HTTP Basic
  auth. That only ever counts as one factor, and one rule allows it:
  preview hostnames, from pod addresses. Every other rule wants two factors,
  so the password opens previews and nothing else, and only from inside the
  cluster. Its password is a restock-radar repo secret, which GitHub doesn't
  give to workflows from forks.

The runner image has Chromium's system libraries; the browser downloads into
the scale set's cache volume.

## Setup (once)

1. Create a fine-grained GitHub PAT on `jakerobb/restock-radar` only, with
   "Pull requests: Read-only", and store it in 1Password as
   `restock-radar-preview-github`, field `token`.
2. After restock-radar's first preview build, make the GHCR package
   `restock-radar-preview` public (its Package settings), so the cluster can
   pull it without credentials.
3. For the end-to-end tests, make the `preview-e2e` Authelia user. Generate a
   password and its hash in one go:

   ```bash
   ssh rpi5-1.lan kubectl -n authelia exec authelia-0 -- authelia crypto hash generate argon2 --random
   ```

   Add the user to the `users_database.yml` in the `authelia-users-database`
   item's notes (homelab-k8s vault), with the printed digest and no groups:

   ```yaml
     preview-e2e:
       disabled: false
       displayname: 'restock-radar e2e tests'
       password: '<digest>'
       email: 'preview-e2e@jakerobb.org'
   ```

   Then force the Secret's sync and restart Authelia, as in
   [Access](access.md). Store the printed password as restock-radar's
   `PREVIEW_E2E_PASSWORD` Actions secret:

   ```bash
   gh secret set PREVIEW_E2E_PASSWORD -R jakerobb/restock-radar
   ```

## Maintenance

- The backups PV names the NFS share democratic-csi made for
  `restock-radar-backups`. If that PVC is ever recreated, update the path in
  `shared/prod-db-volume.yaml` (from the new PV's `spec.csi.volumeAttributes`).
- The preview config's `regions` follow `manifests/restock-radar/config.yaml`'s
  by hand.
- Preview images stay in GHCR after their PR closes. Public packages cost
  nothing to store; delete old versions from the package page if it gets long.

## Troubleshooting

- **No preview:** check the PR has the `preview` label and that
  `kubectl -n argocd get applicationset restock-radar-preview -o yaml` shows no
  error in its status (a bad or expired token shows there).
- **ImagePullBackOff:** the image for the PR's head commit isn't in GHCR yet
  (the workflow is still running, or failed), or the package isn't public.
- **Pod stuck in Init:** `kubectl -n restock-radar-preview logs <pod> -c copy-db`
  (no backup found, or the share didn't mount) or `-c snapshot`.
