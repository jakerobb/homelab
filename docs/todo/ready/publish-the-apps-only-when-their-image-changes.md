# Publish the apps only when their image changes

Every push to `main` in the four Go app repos builds and pushes a new image, even when the push changes nothing that goes
into it. Their `docker-publish.yml` runs on any push (`restock-radar`'s ignores only `e2e/**`), but each `Dockerfile`
copies in only `src/` (plus `ui/` in restock-radar and `sample-programs/` in modbus-eth-controller). A change to
`docs/`, `README.md`, `.github/`, `.claude/` or `renovate.json` still gets a new timestamp tag. This repo's Renovate then
opens a PR for it, the `AUTO-MERGE` rule for `docker.io/jakerobb/*` in [`renovate.json`](../../../renovate.json) auto-merges
it, and Argo CD rolls the pod onto the same binary.

Of 148 recent image builds, 45 came from pushes that changed nothing in the image:

| Repo                    | Builds looked at          | Nothing in the image changed |
|-------------------------|---------------------------|-----------------------------:|
| `restock-radar`         | 100, since 2026-12-18     |                           23 |
| `modbus-eth-controller` | 22, since 2026-12-01      |                           10 |
| `nut-relay`             | 15, since 2026-12-01      |                            8 |
| `truenas-exporter`      | 11, since 2026-12-01      |                            4 |

For example, truenas-exporter's last four builds were from a `renovate.json` change, a todo item and two CI changes, and
three of them landed here as [#1457](https://github.com/jakerobb/homelab/pull/1457), [#1468](https://github.com/jakerobb/homelab/pull/1468) and
[#1509](https://github.com/jakerobb/homelab/pull/1509). The shared CI changes on 2026-12-27 and 2026-12-30 each did the
same in all four repos at once.

`car-calculators` and `network-designer` do the same with their beta: their `publish.yml` runs on every push, so a
todo item publishes a new version to R2. `jakerobb-dev` already skips that with `paths-ignore: ["docs/**"]`.

## Fix

In each Go repo's `docker-publish.yml`, run on push only for the paths that can change the image, for example:

```yaml
on:
  push:
    branches: [main]
    paths:
      - src/**
      - Dockerfile
      - .dockerignore
      - .github/workflows/docker-publish.yml
```

Add `ui/**` in restock-radar and `sample-programs/**` in modbus-eth-controller. List the paths to include, not the ones
to ignore, so a new folder outside the image doesn't publish by default. Keep `workflow_dispatch` for a rebuild by
hand. `docker-publish.yml` isn't a required PR check, so skipping it doesn't block merges. Its test job is skipped too,
but `ci.yml` runs the same tests on the PR.

In car-calculators and network-designer, add the same `paths-ignore: ["docs/**"]` that jakerobb-dev has.

## Check

Merge a docs-only change in one of the Go repos: the Actions tab shows no Docker Publish run for it, and no Renovate PR
for that image turns up here. A change under `src/` still publishes.
