# homelab

## Cluster access

The Talos jump box (`rpi5-1.lan`, `.2` on the Server VLAN) holds `talosctl`,
`kubectl`/`helm` access to the cluster, and cluster secrets. SSH in as
`jakerobb@rpi5-1.lan` — key auth is already set up, no need to ask before
connecting. This is also where `terraform plan`/`apply` and similar
cluster-admin actions get run from. Cilium's ongoing lifecycle is managed
via ArgoCD, not manual `helm upgrade` — see [`talos/README.md`](talos/README.md).

The 2018 MacBook Pro hosting the `talos-worker-mbp` UTM VM is reachable as
`jakerobb@192.168.102.9` (key auth set up; no need to ask before connecting).
Use it for host-level checks — disk space, UTM state, Telegraf — see
[`docs/utm-talos-worker.md`](docs/utm-talos-worker.md) and
[`docs/mac-host-metrics.md`](docs/mac-host-metrics.md).

Claude has scoped SSH access to the TrueNAS/HexOS VM as `ssh truenas-ops`
(user `claude-ops`; passwordless sudo only for `zfs list`, `zfs snapshot` and
`e2fsck`; no `zfs destroy`). It's for NAS-side checks on Kubernetes volumes;
see [`docs/truenas-ops-access.md`](docs/truenas-ops-access.md).

## Making changes

Before making any change:
1. Make sure the local repo is clean and up to date. 
   * Feel free to pull in latest. If there are uncommitted changes (staged or otherwise), check with me before you proceed.
   * Avoid using worktrees. I would rather you wait for a clean working directory.
2. Create a suitably named branch. My preferred workflow is: switch to main, pull latest, branch from there.

## Docs

Every Markdown file in the repo is published at docs.jakerobb.org (see
[`docs-site/README.md`](docs-site/README.md)). When adding a new `.md` file,
add it to `nav:` in `docs-site/mkdocs.yml`, or the PR's lint check fails.
The exception is todo items under `docs/todo/<dir>/`: the docs hook builds
their nav entries from the files, so add the item to its directory's
`README.md` list instead.
Write links as GitHub-style relative paths; they work on both.
